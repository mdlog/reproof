---
title: Run a validator
description: Run a second validator on testnet subnet 709 with its own canaries and intake, and check that its weights agree with the first.
---

Subnet 709 has one validator today, the subnet owner's. A second one does three things:

- **It checks the first.** Yuma consensus clips a validator's weights where they depart from the stake-weighted majority. With one validator, that validator alone decides incentive.
- **It brings its own canaries.** Every validator keeps a private set of cases that miners never see in the repository. A miner that only memorizes the public corpus scores poorly against a validator whose canaries it has never met.
- **It serves its own intake.** A bounty program can run a validator and send its reports there, as in [Send reports](/docs/guides/send-reports/). [`docs/GATEWAY.md`](https://github.com/mdlog/reproof/blob/main/docs/GATEWAY.md) covers opening that intake to others over HTTPS.

## Requirements

| What | Details |
|---|---|
| Linux with Docker | The validator re-runs every miner's PoC in the sandbox images: no network, a read-only root, CPU and memory limits |
| CPU and memory | Each sandbox run is capped at 2 CPUs and 2 GB of memory, and the validator runs PoCs one at a time, so plan for that plus the validator process. A round sends 6 tasks to 4 miners each; sandbox time on the live validator is about 1 second per PoC. No minimum machine has been benchmarked |
| Network | No open port. A validator only connects out, to miners |
| Test TAO | For the registration burn (τ0.0005 on 14 December 2026) and for stake |

> [!CAUTION]
> Always run with `--runtime docker`, the default. `--runtime local` runs miners' untrusted code directly on your machine.

## Install with one command

On Ubuntu or Debian, this installs everything, builds both sandbox images and checks them on a known case:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-validator.sh)
```

It creates a wallet if you have none, writes a `systemd` unit and prints the commands to register, stake and start. It does not spend TAO or start the validator.

> [!WARNING]
> Run one validator per hotkey. Two that share a hotkey overwrite each other's weights.

## Install and register

The same by hand:

{{steps}}
1. **Install Reproof and both sandbox images.** The validator runs canaries from both domains, so it needs the EVM image and the C image (clang 18, ASan, UBSan).

    ```bash
    git clone https://github.com/mdlog/reproof && cd reproof
    python3 -m venv .venv && . .venv/bin/activate
    pip install -e ".[chain]"
    docker/reproof-evm/build.sh
    docker/reproof-c/build.sh
    ```

2. **Create a wallet and register a hotkey.** `btcli wallet create` prints the mnemonic once: keep it.

    ```bash
    btcli wallet create -w myval -H default
    btcli subnets register --netuid 709 --network test -w myval -H default
    ```

3. **Add stake.** A validator permit goes to the 64 neurons with the most stake (`max_validators` is 64). On a subnet this small, any stake is enough.

    ```bash
    btcli stake add --netuid 709 --network test -w myval -H default --amount-tao 1
    ```
{{/steps}}

The permit is assigned at the next epoch (tempo 360 blocks, about 72 minutes). The validator can run before that, but miners refuse it and the chain refuses its weights until then. Miners accept any hotkey that holds a permit, plus the subnet owner's.

## Start the validator

```bash
reproof validator --network test --netuid 709 --wallet myval/default --runtime docker \
  --state-dir state --intake intake --private-corpus ~/.reproof/private-corpus
```

The validator signs `set_weights` with its hotkey, so it needs no coldkey password while it runs. The main options:

| Flag | Default | Meaning |
|---|---|---|
| `--fanout` | `4` | Miners asked per task, drawn at random |
| `--tasks-per-round` | `6` | Tasks per round |
| `--canary-share` | `0.75` | Share of canaries while live reports are waiting |
| `--pause` | `30` | Seconds per round |
| `--weights-every` | `0` | Minimum blocks between `set_weights` calls, if longer than the subnet's rate limit |
| `--state-dir` | `state` | Where the ledger, task log and verdicts go |
| `--intake` | none | Directory of live reports |
| `--trusted-miners` | none | Hotkeys, comma-separated: the only miners that get a report marked `restricted` |
| `--private-corpus` | none | Directory of canaries kept on this machine only |
| `--allow-private-endpoints` | off | Also contact miners that publish a loopback or private address |

All flags are in the [CLI reference](/docs/reference/cli/#reproof-validator).

> [!WARNING]
> By default the validator contacts only miners that publish a public address. A miner chooses the address it publishes, so a validator that connects to anything could be pointed at its own loopback or internal network. Use `--allow-private-endpoints` only when the miners you want to reach run on the same machine or LAN.

## Private canaries

`--private-corpus DIR` adds cases from `DIR/<domain>/<case id>/`, in the same layout as the public corpus in `corpus/evm/` and `corpus/c/`: a `case.json`, a `vulnerable/` and a `patched/` snapshot, and an `exploit/`.

On start, the validator prints a SHA-256 digest of each private case:

```text
private canary evm/<case id> sha256 <digest>
```

Publish the digests, not the cases. You can reveal a case later, and anyone can check that it matches its digest. That proves the case was fixed in advance and not chosen after seeing the answers.

Before you use a case, check that it behaves as labelled. The exploit must reproduce on `vulnerable/`, must not reproduce on `patched/`, and an empty exploit must not reproduce on `vulnerable/`:

```bash
python -c "from reproof.corpus import load_case, verify_case, case_ok; \
  print(case_ok(verify_case(load_case('evm', '<case id>', root='$HOME/.reproof/private-corpus'), 'docker')))"
```

It prints `True` for a usable case. A mislabelled canary costs honest miners score, so a case that fails this check must not be used. Every canary reaches miners with new contract names and a new salt, so a miner cannot recognize a case by its names or by a hash. See [Canaries](/docs/how-it-works/canaries/).

## Serve an intake

With `--intake DIR`, the validator reads live reports from that directory. Reports arrive there through `reproof check submit` (see [Send reports](/docs/guides/send-reports/)). While reports are waiting, about one task in four is a live report. For each one, the validator writes a verdict file to `<state-dir>/verdicts/`, moves the report to `<intake>/done/`, and logs:

```text
live report <id>.json: confirmed
```

The intake is a plain directory. Anyone who can write to it can submit reports, and anyone who can read the state directory can read the verdicts, so set the file permissions to match who you serve.

## What to watch

| Log line | Meaning |
|---|---|
| `task <id> <kind> uid1:CON+1.19 ...` | One task: its kind as the validator knows it, then each miner's verdict and its score on that task |
| `weights on chain at block <n> (<extrinsic>): uid0=... uid1=...` | Weights accepted, about every 100 blocks (the subnet's `weights_rate_limit`) |
| `set_weights failed: ...` | Printed once per distinct error. Expected before the permit is assigned |
| `uid <n> publishes <endpoint>, which is not a public address; skipped (--allow-private-endpoints to contact it)` | A miner that published a private address |
| `no miner is serving yet` | No reachable miner on the subnet |
| `ledger restored: <n> miner(s)` | Printed on start when the state directory already holds a ledger |

The validator writes these files under its state directory:

| File | Contents |
|---|---|
| `ledger.json` | Each miner's moving average, task count and canary record. Restored on restart |
| `tasks.jsonl` | One line per task: who was asked, what each answered, how each answer scored |
| `rounds.jsonl` | One line per round |
| `verdicts/` | One file per live report |

`status/validator_report.py` condenses `tasks.jsonl` into per-miner canary accuracy and live-report counts, signed with your hotkey, without case ids, snapshots, reports or PoCs. The signature shows that the report came from the hotkey that sets weights; it does not prove the numbers.

Two validators should agree that the reference miner earns, and that the always-refute and always-confirm miners (UIDs 2 and 3 on testnet) earn nothing. If they disagree, compare the two validators' reports before anything else.

## Keep it running

The validator does not restart itself after a crash. Run it as a `systemd` user service, as in [Run a miner](/docs/guides/run-a-miner/#keep-it-running), with `Restart=always` and lingering on so it starts at boot. Keep the same `--state-dir` across restarts so the ledger carries over.

The testnet validator runs under `systemd` too. On 15 December 2026 a reboot of the desktop it ran on stopped every task to every miner for 34 minutes, which is why it became a service. In a test after that, killing it with SIGKILL brought it back a minute later with its ledger restored. On 16 December it moved to a VPS, as system units, with about a minute between the last task on the old machine and the first on the new one.

To move a validator, stop the old one before you copy `--state-dir` for the last time, and never let the two run at once: they would sign with the same hotkey. Copy the hotkey file and the coldkey's public half; the coldkey itself is not needed.

> [!CAUTION]
> Never run two validators on the same hotkey or the same state directory. They would both set weights and both write the same ledger.

## Limits today

- Validators do not share canaries or verdicts. Each one's view is its own, and Yuma consensus is what combines them.
- A validator with little stake gets a permit on this subnet only because the subnet is small. On a busy subnet, the threshold would be the top 64 by stake.
- The Docker sandbox uses the default runtime. The runner can use gVisor (`REPROOF_DOCKER_RUNTIME=runsc`), but the CLI does not expose it and it has not been exercised.
- Sandbox images are built locally and referenced by tag, not pinned by digest.
