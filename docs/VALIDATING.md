# Validating on Reproof (testnet subnet 709)

Subnet 709 has one validator today, the subnet owner's. A second validator does three things:

- It checks the first. Yuma consensus clips a validator's weights where they depart from the stake-weighted majority, so one validator alone decides incentive.
- It brings its own canaries. Every validator keeps a private set of cases that miners never see in the repository. A miner that only memorizes the public corpus scores poorly against a validator whose canaries it has never met.
- It serves its own intake. A bounty program can run a validator and send its reports there (see [CHECK.md](CHECK.md)). [GATEWAY.md](GATEWAY.md) covers opening that intake to others over HTTPS.

## What you need

- **Linux with Docker.** The validator re-runs every miner's PoC in the `reproof-evm` sandbox: no network, a read-only root, CPU and memory limits. Do not run a validator with `--runtime local`: that runs untrusted code on your machine.
- **Two CPU cores and 4 GB of RAM** are enough for the current load: a round sends 6 tasks to 4 miners each, about 1 s of sandbox time per PoC (measured on the live validator).
- **No open port.** A validator connects out to miners. Miners accept it once its hotkey holds a validator permit.
- **Test TAO** for the registration burn (τ0.0005 on 14 December 2026) and for stake. `max_validators` is 64, so a permit goes to the 64 neurons with the most stake. On a subnet this small, any stake is enough.

## One command

On Ubuntu or Debian, this installs everything, builds both sandbox images and checks them on a known case:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-validator.sh)
```

It creates a wallet if you have none, writes a systemd unit and prints the commands to register, stake and start. It does not spend TAO or start the validator.

Run one validator per hotkey. Two that share a hotkey overwrite each other's weights.

## Steps by hand

```bash
git clone https://github.com/mdlog/reproof && cd reproof
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[chain]"
docker/reproof-evm/build.sh                       # the EVM sandbox image, a few minutes once
docker/reproof-c/build.sh                         # the C sandbox image (clang 18, ASan, UBSan)

btcli wallet create -w myval -H default           # prints the mnemonic once: keep it
btcli subnets register --netuid 709 --network test -w myval -H default
btcli stake add --netuid 709 --network test -w myval -H default --amount-tao 1
```

The permit is assigned at the next epoch (tempo 360 blocks, about 72 minutes). The validator runs before that, but miners refuse it and the chain refuses its weights until then.

```bash
reproof validator --network test --netuid 709 --wallet myval/default --runtime docker \
  --state-dir state --intake intake --private-corpus ~/.reproof/private-corpus
```

## Private canaries

`--private-corpus DIR` adds cases from `DIR/<domain>/<case id>/`, in the same layout as `corpus/evm/`:

- `case.json`
- `vulnerable/` and `patched/`
- `exploit/`

On start, the validator prints a SHA-256 digest of each private case. Publish the digests, not the cases. You can reveal a case later and anyone can check it matches the digest, which proves it was fixed in advance and not chosen after seeing the answers.

Before using a case, check that it behaves as labelled. The exploit must reproduce on `vulnerable/`, must not reproduce on `patched/`, and an empty exploit must not reproduce on `vulnerable/`:

```bash
python -c "from reproof.corpus import load_case, verify_case, case_ok; \
  print(case_ok(verify_case(load_case('evm', '<id>', root='$HOME/.reproof/private-corpus'), 'docker')))"
```

A mislabelled canary costs honest miners score. A case that fails this check must not be used.

Every canary reaches miners with new contract names and a new salt (`reproof/tasks.py`, `canary_task`). That stops a miner from matching a case by contract name or by hash. It does not hide a public case from a miner that knows the corpus: the spec and the function names stay the same.

That is why your private cases matter most. On testnet, the reference miner proved every real public EVM case in the two days to 17 December 2026 and refuted all 580 real reports on the one private case. Its overall skill was still above the 0.9 that `likely_invalid` needs. So for a live report, a REFUTE counts with the lower of two skills: overall, and on your private cases in the same domain. With one private case that is thin evidence. Aim for several, and replace them, because a miner that has solved a case once can store the answer. Without `--private-corpus`, only the overall skill is used, and the validator says so when it starts.

## What to watch

- **Round lines.** `task <id> <kind> uid1:CON+1.19 ...` shows each miner's verdict and its score on that task.
- **`weights on chain at block N`**, about every 100 blocks (`weights_rate_limit`).
- **`set_weights failed: ...`**, printed once per distinct error. Before the permit, this is expected.
- **`state/tasks.jsonl`**: one line per task. `status/validator_report.py` condenses it into per-miner canary accuracy, signed with your hotkey.
- **`state/verdicts/`**: one file per live report.

Both validators should agree that the reference miner earns, and that the always-refute and always-confirm miners earn nothing. If they disagree, compare the two validators' reports before anything else.

## Limits today

- Validators do not share canaries or verdicts. Each one's view is its own, and Yuma consensus is what combines them.
- A validator with little stake gets a permit on this subnet only because the subnet is small. On a busy subnet, the permit threshold would be the top 64 by stake.
