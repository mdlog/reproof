---
title: CLI
description: Every reproof command and flag with its default, as defined in the source, plus the environment variables the tools read.
---

Reproof installs one command, `reproof`. `pip install -e .` gives the offline commands; `pip install -e ".[chain]"` adds what `miner`, `validator`, `subnet` and `localnet` need, and `".[chain,agent]"` adds the Anthropic SDK and the HTTP client the `agent` miner policy uses. Every command prints its own help:

```bash
reproof <command> --help
```

## Commands

| Command | What it does |
|---|---|
| [`reproof check`](#reproof-check) | Submit a report to a validator's intake and read its verdict |
| [`reproof gateway`](#reproof-gateway) | Host a validator's intake over HTTP |
| [`reproof miner`](#reproof-miner) | Run a miner |
| [`reproof validator`](#reproof-validator) | Run a validator |
| [`reproof subnet`](#reproof-subnet) | Create or inspect a subnet |
| [`reproof localnet`](#reproof-localnet) | Run the subnet lifecycle on a local chain |
| [`reproof corpus`](#reproof-corpus) | Check that every corpus case behaves as labelled |
| [`reproof sim`](#reproof-sim) | Run the incentive simulations |
| [`reproof e2e`](#reproof-e2e) | Run an adversarial round without a chain |

## Chain options

`reproof miner` and `reproof validator` share these:

| Flag | Default | Meaning |
|---|---|---|
| `--network` | `test` | `finney`, `test`, `local`, or a `ws://` endpoint |
| `--netuid` | required | Subnet number, `709` on testnet |
| `--wallet` | required | `COLDKEY/HOTKEY`, as `btcli` names them, for example `mywallet/default` |
| `--wallet-path` | `~/.bittensor/wallets` | Wallet directory |

## reproof check

Submit a bug report to a validator and read the verdict. The intake and state directories belong to the validator: its `--intake` and `--state-dir`. With a [hosted intake](/docs/guides/send-reports/#through-a-hosted-intake), every command takes `--gateway URL` in place of both, and reads the API key from `REPROOF_API_KEY`. See [Send reports](/docs/guides/send-reports/).

### reproof check submit

```bash
reproof check submit --intake DIR --snapshot DIR --report FILE --spec FILE [--domain evm|c] [--name NAME]
```

| Flag | Default | Meaning |
|---|---|---|
| `--intake` or `--gateway` | one is required | The validator's intake directory, or the address of a hosted intake |
| `--snapshot` | required | Directory with the code under test |
| `--report` | required | The report as the reporter wrote it (markdown) |
| `--spec` | required | JSON with the effects that would make the report true ([Spec format](/docs/reference/spec/)) |
| `--domain` | `evm` | `evm` or `c` |
| `--name` | the snapshot's folder name | Label for the submission id |
| `--restricted` | off | Only the miners the operator trusts see the report |

Reads `.sol` files (EVM) or C source and header files (C) from the snapshot directory and its subdirectories, skipping names that start with a dot. Checks the submission, writes it to the intake, and prints the submission id: the label, lowercased, with anything other than `a-z`, `0-9` and `-` turned into `-`, cut to 40 characters, followed by `-` and eight hex digits.

### reproof check status

```bash
reproof check status ID --intake DIR --state DIR [--out DIR]
```

Prints the current state of a submission once: a verdict, `failed`, `queued`, `judged, verdict not written yet`, or `unknown`. `--out` writes a confirmed report's PoC to that directory.

### reproof check wait

```bash
reproof check wait ID --intake DIR --state DIR [--timeout 3600] [--poll 10] [--out DIR]
```

| Flag | Default | Meaning |
|---|---|---|
| `--intake` | required | The validator's intake directory |
| `--state` | required | The validator's `--state-dir` |
| `--timeout` | `3600` | Seconds to wait for a verdict |
| `--poll` | `10` | Seconds between checks |
| `--out` | none | Write a confirmed report's PoC here |

### reproof check replay

```bash
reproof check replay ID --intake DIR --state DIR [--runtime docker|local]
```

Re-runs a confirmed report's PoC against the snapshot as submitted, under the submitted spec, on this machine. `--runtime` is `docker` by default; `local` uses the host's toolchain. With `--gateway`, also pass the `--snapshot` and `--spec` you submitted (and `--domain c` for C): the PoC then runs on your files.

### Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `check submit` | Queued | | Rejected, or a file could not be read |
| `check status`, `check wait` | A verdict: `confirmed`, `likely_invalid` or `undecided` | | `failed`, no verdict yet, unknown id, or an error |
| `check replay` | The PoC reproduced on this machine | The PoC did not reproduce | No confirmed verdict, or an error |

## reproof gateway

Hosts a validator's intake over HTTP, with API keys and a web form. It listens on loopback and needs a TLS proxy in front. Setup and API: [`docs/GATEWAY.md`](https://github.com/mdlog/reproof/blob/main/docs/GATEWAY.md).

```bash
reproof gateway key add NAME --data DIR [--daily-limit 50]
reproof gateway key list --data DIR
reproof gateway key revoke ID --data DIR
reproof gateway serve --intake DIR --state DIR --data DIR [options]
```

| Flag of `serve` | Default | Meaning |
|---|---|---|
| `--intake`, `--state` | required | The validator's `--intake` and `--state-dir` |
| `--data` | required | Where key hashes and the record of who sent what are kept |
| `--host`, `--port` | `127.0.0.1`, `8090` | Address to listen on |
| `--domains` | `evm` | `evm`, `c` or both, comma-separated |
| `--max-queue` | `100` | Reports that may wait before new ones are refused |
| `--restricted` | off | Take restricted reports. The validator must run with `--trusted-miners` |

## reproof miner

```bash
reproof miner --network test --netuid 709 --wallet COLD/HOT [options]
```

Takes the [chain options](#chain-options) and these:

| Flag | Default | Meaning |
|---|---|---|
| `--host` | `0.0.0.0` | Address to listen on |
| `--port` | `8091` | TCP port the validator connects to |
| `--external-ip` | this machine's outbound address | Address to publish on chain |
| `--policy` | `reference` | `reference`, `agent`, `lazy_refuter`, `slop_confirmer` or `memorizer`. See [Miner policies](/docs/guides/miner-policies/) |
| `--runtime` | `auto` | Sandbox the miner tests its PoCs in: `auto`, `local` or `docker` |
| `--min-validator-stake` | `0.0` | Ignore validators with less stake (alpha) |
| `--refresh` | `60.0` | Seconds between metagraph refreshes |
| `--register` | off | Register the hotkey if it has no UID. Costs the subnet's burn and asks for the coldkey password |

`--runtime auto` uses Docker when it is installed. If Docker is installed but does not answer or lacks the image, nothing runs. Without Docker, EVM tasks use the host's Foundry and C tasks are not run; `local` runs both on the host. See [Run a miner](/docs/guides/run-a-miner/).

## reproof validator

```bash
reproof validator --network test --netuid 709 --wallet COLD/HOT [options]
```

Takes the [chain options](#chain-options) and these:

| Flag | Default | Meaning |
|---|---|---|
| `--runtime` | `docker` | Sandbox for miner PoCs: `auto`, `local` or `docker`. Anything but `docker` runs untrusted code on this machine |
| `--fanout` | `4` | Miners asked per task |
| `--tasks-per-round` | `6` | Tasks per round |
| `--canary-share` | `0.75` | Share of canaries while live reports are waiting |
| `--pause` | `30.0` | Seconds per round |
| `--rounds` | `0` | Stop after this many rounds; `0` runs until interrupted |
| `--weights-every` | `0` | Minimum blocks between `set_weights` calls, if longer than the subnet's rate limit |
| `--state-dir` | `state` | Ledger, task log and verdicts |
| `--allow-private-endpoints` | off | Also contact miners that publish a loopback or private address. Always on for `--network local` |
| `--intake` | none | Directory with live reports |
| `--trusted-miners` | none | Hotkeys, comma-separated: the only miners that get a report marked `restricted`. Without it, such reports fail |
| `--private-corpus` | none | Directory of canary cases kept on this machine only, laid out as `<dir>/<domain>/<case id>/` |

See [Run a validator](/docs/guides/run-a-validator/).

## reproof subnet

### reproof subnet create

```bash
reproof subnet create --wallet OWNER_COLDKEY/HOTKEY [--network test] [--max-cost 5.0] [--wait 180]
```

| Flag | Default | Meaning |
|---|---|---|
| `--network` | `test` | Network |
| `--wallet` | required | `OWNER_COLDKEY/HOTKEY`. The hotkey becomes the subnet owner's hotkey (UID 0) |
| `--wallet-path` | `~/.bittensor/wallets` | Wallet directory |
| `--max-cost` | `5.0` | Do not pay more than this many TAO for the registration |
| `--wait` | `180.0` | Minutes to keep trying when the network-wide rate limit is hit |

### reproof subnet status

```bash
reproof subnet status --netuid 709 [--network test] [--log FILE]
```

Prints each neuron's UID, hotkey, endpoint, permit, stake, incentive, dividends and the weights it received. `--log` appends the snapshot to a JSON-lines file. Example output is on [Testnet deployment](/docs/reference/testnet/#inspect-it-yourself).

## reproof localnet

Runs a local Subtensor chain in Docker (container `reproof-localnet`, image `ghcr.io/raofoundation/subtensor-localnet:testnet`, the runtime deployed on testnet) on `ws://127.0.0.1:9944`.

### reproof localnet up

```bash
reproof localnet up [--slow]
```

Starts the chain with 0.25-second blocks. `--slow` uses 12-second blocks, as on testnet and mainnet.

### reproof localnet down

```bash
reproof localnet down
```

Stops the chain container.

### reproof localnet demo

```bash
reproof localnet demo [options]
```

Creates the subnet on the local chain, starts the stock miners (each registers itself and publishes its endpoint), runs the validator, sets weights, and reads the incentives back from the chain. Start the chain with `localnet up` first.

| Flag | Default | Meaning |
|---|---|---|
| `--dir` | `.localnet` | Wallets, logs and validator state |
| `--miners` | `5` | How many of the 5 stock miners to start: two `reference`, then `lazy_refuter`, `slop_confirmer` and `memorizer` |
| `--rounds` | `8` | Rounds to run |
| `--tasks-per-round` | `6` | Tasks per round |
| `--fanout` | `4` | Miners asked per task |
| `--canary-share` | `0.75` | Share of canaries while live reports are waiting |
| `--runtime` | `docker` | Validator sandbox |
| `--miner-runtime` | `auto` | Miners' own sandbox |
| `--intake` | samples built from the corpus | Directory with live reports |
| `--settle-epochs` | `2` | Epochs to wait after the last round, so the last weights reach consensus, before reading incentive |
| `--log` | `runs/localnet.json` | Where to write the record |

## reproof corpus

```bash
reproof corpus [--domain evm|c] [--case ID ...] [--runtime auto|local|docker]
```

Checks that every public corpus case behaves as labelled: the exploit reproduces on `vulnerable/`, does not reproduce on `patched/`, and an empty exploit does not reproduce on `vulnerable/`.

| Flag | Default | Meaning |
|---|---|---|
| `--domain` | `evm` | Corpus domain |
| `--case` | all | Case id; repeatable |
| `--runtime` | `auto` | Sandbox |

## reproof sim

```bash
reproof sim [--seeds 8] [--only N ...]
```

Runs the incentive simulations: baseline population, blanket REFUTE, the share of real canaries, Sybil hotkeys, memorizing, and deviations from the honest policy. `--seeds` sets the number of random seeds each result is averaged over; `--only` runs one numbered section and is repeatable. The results are written up in [`docs/SIMULATION.md`](https://github.com/mdlog/reproof/blob/main/docs/SIMULATION.md).

## reproof e2e

```bash
reproof e2e [--tasks 40] [--epoch 10] [--fanout 4] [--live-share 0.25] [--runtime auto] [--seed 1] [--log FILE]
```

An adversarial run with the real corpus, real PoCs and the real oracle, without a chain: one validator core, the reference miner, and the bad miners that ship with it.

| Flag | Default | Meaning |
|---|---|---|
| `--tasks` | `40` | Tasks to run |
| `--epoch` | `10` | Tasks per epoch |
| `--fanout` | `4` | Miners asked per task |
| `--live-share` | `0.25` | Share of live tasks |
| `--runtime` | `auto` | Sandbox |
| `--seed` | `1` | Random seed |
| `--log` | none | Write the record to this file |

## Environment variables

| Variable | Default | Read by |
|---|---|---|
| `REPROOF_EVM_IMAGE` | `reproof-evm:0.1` | Sandbox runner and `docker/reproof-evm/build.sh`: EVM image tag |
| `REPROOF_C_IMAGE` | `reproof-c:0.1` | Sandbox runner and `docker/reproof-c/build.sh`: C image tag |
| `REPROOF_DOCKER_RUNTIME` | none | Sandbox runner: Docker runtime, for example `runsc` for gVisor. Not exercised |
| `REPROOF_BUILD_NETWORK` | none | Image build scripts: Docker network for the build, for example `host` on WSL 2 |
| `REPROOF_CC`, `REPROOF_SYMBOLIZER` | `clang`, `llvm-symbolizer` from `PATH` | C oracle: compiler and symbolizer. Set inside the C image |
| `REPROOF_API_KEY` | none | `reproof check --gateway`: the key the intake's operator gave you |
| `REPROOF_AGENT_PROVIDER` | `anthropic` | `agent` policy: model provider, `anthropic` or `subq` |
| `ANTHROPIC_API_KEY` | none | `agent` policy: API key for `anthropic` |
| `SUBQ_API_KEY` | none | `agent` policy: API key for `subq` |
| `REPROOF_LLM_ENV` | `~/.config/reproof/llm.env` | `agent` policy: credentials file, read when no credentials are in the environment |
| `REPROOF_AGENT_MODEL` | `claude-sonnet-5-5` (`anthropic`), `subq-savant-1.4` (`subq`) | `agent` policy: model |
| `REPROOF_AGENT_EFFORT` | `medium` | `agent` policy: effort level |
| `REPROOF_AGENT_MAX_PER_HOUR` | `20` | `agent` policy: model calls per hour |
| `REPROOF_AGENT_MAX_TOKENS` | `16000` | `agent` policy: output token cap per answer |
| `REPROOF_AGENT_CACHE` | `~/.cache/reproof/agent-cache.json` | `agent` policy: judgement cache |

The one-command miner installer reads its own `REPROOF_*` settings; they are listed in [Run a miner](/docs/guides/run-a-miner/#install-with-one-command).
