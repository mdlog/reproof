<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/reproof-logo-light.svg">
    <img src="brand/reproof-logo.svg" alt="Reproof" width="240">
  </picture>
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Bittensor-000000?style=for-the-badge&logo=data%3Aimage%2Fsvg%2Bxml%3Bbase64%2CPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI%2BPHBhdGggZD0iTTMuNSA3LjVRMy41IDUgNiA1SDIwLjVNMTIuNSA1VjE2LjVRMTIuNSAxOS41IDE1LjUgMTkuNVExNyAxOS41IDE4LjIgMTguNCIgZmlsbD0ibm9uZSIgc3Ryb2tlPSIjZmZmIiBzdHJva2Utd2lkdGg9IjMiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIgc3Ryb2tlLWxpbmVqb2luPSJyb3VuZCIvPjwvc3ZnPg%3D%3D" alt="Bittensor">
  <img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/Solidity-363636?style=for-the-badge&logo=solidity&logoColor=white" alt="Solidity">
  <img src="https://img.shields.io/badge/Foundry-D4561F?style=for-the-badge&logo=data%3Aimage%2Fsvg%2Bxml%3Bbase64%2CPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI%2BPHBhdGggZmlsbD0iI2ZmZiIgZD0iTTEuNSA2SDIyLjVWOS41SDE4UTE1LjggMTAgMTUuOCAxMi41VjE0TDE5LjUgMTcuMlYxOS41SDQuNVYxNy4yTDguMiAxNFYxMi41UTguMiAxMC42IDUuOCAxMFEyLjggOS4yIDEuNSA2WiIvPjwvc3ZnPg%3D%3D" alt="Foundry">
  <img src="https://img.shields.io/badge/C-00599C?style=for-the-badge&logo=c&logoColor=white" alt="C">
</p>

# Reproof

A Bittensor subnet that decides whether a bug report is real.

Site: **https://reproof.mdloglabs.org** · docs: **https://reproof.mdloglabs.org/docs/** · live status: **https://mdlog.github.io/reproof/**

A task is a bug report plus a pinned snapshot of the code it is about. A miner
answers CONFIRM with a proof-of-concept exploit, REFUTE, or ABSTAIN. The
validator does not judge the miner's reasoning. It runs the exploit in a
sandbox and checks, from chain state alone, whether the claimed effect
happened. A report with a working exploit is real. Miners that say "real"
without one, or "false" about something another miner then proves, lose.

Entry for Track 1 (Build a Subnet) of the 2026 Bittensor Global Hackathon.
The design is in [`docs/PROPOSAL.md`](docs/PROPOSAL.md); what testing changed
in it is in [`docs/SIMULATION.md`](docs/SIMULATION.md).

## Status

| | |
|---|---|
| Works today | EVM and C domains. Validator, miner, sandbox, scoring, commit-reveal, signed transport, weights on chain. Full run on a local chain with the testnet runtime. Canaries disguised per task, private canaries per validator. `reproof check` for programs that send reports. A miner policy that puts an LLM (Anthropic Claude or SubQ Savant) on top of the reference library (`--policy agent`) |
| On testnet | Subnet 709 since 13 December 2026: one validator and six registered miners. Since 16 December the validator and the five miners that answer it run on one VPS of the owner's: a reference miner (uid 5), two adversarial ones (uids 2 and 3) and two LLM agent miners (uids 1 and 6). Uid 5 was there first: on 15 December it answered the validator over the public internet from a separate machine. A miner on a Windows 11 PC (uid 4, 14 December) is registered but the validator cannot reach it. At block 8669527, when uid 1 still ran the reference policy, uid 6 held 0.44 of the incentive, uid 1 0.31, uid 5 0.25 and the two adversarial miners 0. Anyone can join as a miner with [`docs/MINING.md`](docs/MINING.md). Live status, read from the chain every 30 minutes: **https://mdlog.github.io/reproof/**. See [`docs/TESTNET.md`](docs/TESTNET.md) |
| Measured | Incentive simulation over 8 seeds; end-to-end run with real PoCs; local chain run with five miner processes. See [`docs/SIMULATION.md`](docs/SIMULATION.md). On testnet, the validator publishes its own per-miner canary counts, signed with its hotkey, on the status page |
| Not yet | A corpus of the proposal's size: four public EVM cases, six C cases and one private canary today. A second validator: the guide is [`docs/VALIDATING.md`](docs/VALIDATING.md). |

### Testnet neurons (subnet 709)

The validator is the subnet owner's hotkey. The miners are registered from other coldkeys, because miner emission paid to the owner's own hotkeys is burned.

| uid | Role | Hotkey | Endpoint |
|---|---|---|---|
| 0 | validator (owner) | `5EFb7uMiWZSygfZWaTYfVdUsDdrr4iDFAyS7vHFuuxwGiyBd` | none, it only calls out |
| 1 | agent miner: SubQ Savant 1.4 on top of the reference library, since 16 December; the reference miner before that | `5FNu6e4xLzPBoV8Fze2JkBSaDpzJeQY8f38V7QbTwjzXTVjw` | `127.0.0.2:8095` |
| 2 | adversarial: refutes every report | `5DPSqDw17FUnqD9UovzBtjn1rtypkK9wqJHw5q5UayCHXMHi` | `127.0.0.2:8092` |
| 3 | adversarial: confirms every report with a PoC that does nothing | `5FS4XrMnAKd88pwSD9L8XjkyziZjGz9H6eZAe2hseyJd6Exh` | `127.0.0.2:8093` |
| 4 | reference miner on a Windows 11 PC (WSL 2), installed with the one-command script | `5H6zCC4C3mrVH9CgkhMfUq6oGgPGPT8FxNPPz4pbDhAeEcdK` | `192.168.1.12:8091`, not reachable from the validator yet |
| 5 | reference miner: answers with a working exploit, or refutes. Installed on a VPS with the one-command script; the validator moved to the same VPS on 16 December | `5FesHBd5iVqK1UUsq8wvkm1hjUUYRV51rEi6svL9wCKqRztB` | `95.111.229.97:8091`, public |
| 6 | agent miner: SubQ Savant 1.4 on top of the reference library | `5CJH4nWPTiEKSGKyCkQ6MppnnnHVTgGcMBGjvzenntS2SiFd` | `127.0.0.2:8094` |

Check them on chain with `btcli query metagraph --netuid 709 -n test`, or on the [status page](https://mdlog.github.io/reproof/).

## How a round works

1. **Task.** The validator picks a hidden canary (a report whose answer it
   knows) or a live report from its intake queue. The task does
   not say which: the same renderer writes true and false reports, every
   snapshot carries a fresh salt, so no hash repeats, and a canary's contracts
   get new names for every task. A miner that knows the public corpus can still
   recognize a public case by its spec and function names. Only a validator's
   private cases measure skill on code a miner has not seen.
2. **Routing.** The task goes to 4 miners drawn at random.
3. **Commit.** Each miner returns a verdict, a confidence, and a hash binding
   its hotkey, the task, the verdict and the exact exploit bundle.
4. **Reveal.** After all commitments are in, the validator asks for the
   bundles. A bundle that does not match its commitment counts as a failed
   CONFIRM, so a miner that sees someone else's exploit cannot use it.
5. **Oracle.** Every revealed exploit is run in the sandbox against the
   validator's own copy of the snapshot. The oracle compares balances and
   storage before and after; nothing the exploit prints or returns is trusted.
6. **Score.** A verified CONFIRM earns 1.0 times a speed tier. A failed one
   costs 0.5. A REFUTE earns 0.6 on a false canary and costs 2.0 on a real
   report. On a live report a REFUTE earns up to 0.3, scaled by the miner's
   measured skill on canaries, and is reversed to -2.0 if any miner proves the
   report. Confidence is scored with a bounded log score on canaries.
7. **Weights.** Scores go into a moving average per miner, are squared, and
   are written to the chain through `set_weights`.

For a live report the validator also writes a triage result: `confirmed` with
the exploit attached, `likely_invalid` when miners with enough measured skill
refuted it and nobody proved it, or `undecided`.

## Result on a local chain

`reproof localnet demo` on a subtensor development chain running the testnet
runtime: one validator, five miners as separate processes, 48 tasks, 78
sandbox runs at 0.74 s each, weights set eight times.

| uid | miner | tasks | avg score | weight set | incentive on chain |
|---|---|---|---|---|---|
| 1 | reference | 36 | 0.219 | 0.4135 | 0.4135 |
| 2 | reference | 42 | 0.261 | 0.5865 | 0.5865 |
| 3 | always REFUTE | 38 | -0.149 | 0 | 0 |
| 4 | always CONFIRM with a fake PoC | 36 | -0.261 | 0 | 0 |
| 5 | replays memorized PoCs | 40 | -0.117 | 0 | 0 |

Four live reports were triaged without the validator knowing the answers: the
two real ones were `confirmed` with a working exploit, the two false ones came
back `likely_invalid`. Log: [`docs/runs/localnet-20261209.json`](docs/runs/localnet-20261209.json).

## Quick start

Requirements: Python 3.10 or later, Docker, and for the local sandbox runtime
[Foundry](https://getfoundry.sh) (`forge`, `anvil`).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[chain,dev]"
docker/reproof-evm/build.sh          # builds the sandbox image reproof-evm:0.1
docker/reproof-c/build.sh            # builds the C sandbox image reproof-c:0.1

pytest -q                            # unit tests, a few seconds
reproof corpus --runtime docker      # every corpus case: exploit works, fails on the patch, no-op fails
reproof corpus --domain c --runtime docker
reproof sim --seeds 8                # incentive simulations (several minutes)
reproof e2e --runtime docker         # adversarial run with real PoCs, no chain
```

The whole subnet on a local chain, from subnet registration to incentive:

```bash
reproof localnet up                  # subtensor development chain in Docker, 0.25 s blocks
reproof localnet demo                # about five minutes
reproof localnet down
```

`reproof localnet up --slow` starts the same chain with 12-second blocks, for
rehearsing the testnet steps in [`docs/TESTNET.md`](docs/TESTNET.md) at real speed.

## Running on a subnet

Miner (the reference miner tries the techniques it knows in its own sandbox and
only confirms what reproduced there):

```bash
reproof miner --network test --netuid <N> --wallet <coldkey>/<hotkey> --port 8091 --register
```

To mine on subnet 709 from your own machine (public address, open port, test TAO
for the burn), follow [`docs/MINING.md`](docs/MINING.md).

Validator (needs Docker; it runs code written by miners):

```bash
reproof validator --network test --netuid <N> --wallet <coldkey>/<hotkey> --runtime docker --intake ./intake
```

`--intake` is a directory of live reports, one JSON file each (format in
[`reproof/intake.py`](reproof/intake.py)). Results appear in
`state/verdicts/`. The validator's ledger is in `state/ledger.json` and
survives restarts.

`--policy agent` puts a language model (Anthropic Claude, or SubQ Savant via
`REPROOF_AGENT_PROVIDER=subq`) on top of the reference library, for reports the
library cannot reproduce. The model writes a PoC, the miner runs it in its own
sandbox and sends it back with the oracle's output until it works or the
deadline nears, and it confirms only what reproduced. See
[`docs/MINING.md`](docs/MINING.md).

`--policy lazy_refuter`, `slop_confirmer` and `memorizer` start the adversarial
miners used in the published runs, so anyone can check that they earn nothing.

A program that receives bug reports sends them with `reproof check submit`,
reads the verdict with `reproof check wait`, and re-runs a confirmed PoC on its
own machine with `reproof check replay`: [`docs/CHECK.md`](docs/CHECK.md).
`reproof gateway` hosts that intake over HTTP, with API keys and a web form, so
a program needs no account on the validator's machine: [`docs/GATEWAY.md`](docs/GATEWAY.md).
The testnet validator's is at https://95-111-229-97.sslip.io; ask for a key in an
[issue](https://github.com/mdlog/reproof/issues).
A second validator, with its own private canaries: [`docs/VALIDATING.md`](docs/VALIDATING.md).

Creating the subnet, funding wallets and what to expect in the first hours are
in [`docs/TESTNET.md`](docs/TESTNET.md).

## Transport

Bittensor SDK v11 has no axon, dendrite or synapse; the proposal's wording
predates it. Miners publish `ip:port` with `serve_axon` and serve two HTTP
routes. Requests carry `btauth/1` headers (`bittensor.http_auth`): a hotkey
signature over the method, path, body hash, receiver and a nonce. A miner
answers only hotkeys that hold a validator permit in the current metagraph.
Replies carry the miner's hotkey signature over the commitment or the reveal.
The wire format is in [`reproof/protocol.py`](reproof/protocol.py).

## The sandbox and the oracle

There is one oracle per domain. Both are owned by the validator, and both run in Docker.

### EVM

A miner's bundle is Solidity source with a contract `Exploit` and a function
`run(address setup)`. A snapshot contains a `Setup` contract that deploys the
target. The oracle ([`reproof/sandbox/evm_oracle.py`](reproof/sandbox/evm_oracle.py)):

- compiles the snapshot first and takes the `Setup` artifact before any miner
  file is compiled, so a bundle cannot replace the fixture;
- runs the exploit as ordinary transactions on a throwaway `anvil` node, not
  as a `forge test`, so it has no cheatcodes;
- reads the effect from chain state before and after: ETH or ERC-20 profit of
  the attacker, funds drained from a named contract, a storage slot changed,
  or a predicate on the `Setup` contract. All effects in the task's spec must
  hold after the run and not before it.

The container runs with no network, no capabilities, a read-only root, a
non-root user, and memory, CPU and process limits. Compiler and tools are
pinned in the image. gVisor can be selected with `REPROOF_DOCKER_RUNTIME=runsc`
and has not been tested.

### C

A snapshot is C source with a `harness.c` that defines `LLVMFuzzerTestOneInput`, the OSS-Fuzz entry point. A miner's bundle is one file, `poc.b64`: the bytes of a single input, with no code. The oracle ([`reproof/sandbox/c_oracle.py`](reproof/sandbox/c_oracle.py)):

- compiles the snapshot with its own driver under clang 18, ASan and UBSan;
- runs the input three times;
- checks that every run dies with the sanitizer crash the spec names (type, function, file), read from a log the program cannot write to.

Nothing a miner sends is compiled. The image is `reproof-c:0.1` (`docker/reproof-c/build.sh`).

## Layout

```
reproof/
  scoring.py            per-task scores, moving average, weights
  commit.py             commit-reveal binding hotkey, task, verdict and bundle
  tasks.py              canary and live task construction, per-task disguise
  corpus.py             corpus loader and three-way check of every case
  protocol.py  net.py   wire format; miner HTTP server and validator client
  chain.py              metagraph, registration, serve, set_weights (SDK v11)
  validator/engine.py   one round: route, commit, reveal, verify, score
  neurons/              miner and validator programs
  miners/policies.py    reference miner and the adversarial miners
  miners/agent.py       an LLM (Claude or SubQ Savant) on top of the reference library
  check.py              submit a report to an intake, read and replay the verdict
  gateway.py  web/      hosted intake: HTTP API with keys, web form
  remote.py             its client, behind `reproof check --gateway`
  sandbox/              EVM and C oracle scripts and their Docker/local runner
  sim/                  abstract simulation, experiments, end-to-end run
  localnet.py           subnet lifecycle on a local chain
corpus/evm/ corpus/c/   canary cases: vulnerable code, patched code, exploit or PoC input, reports
docker/reproof-evm/     EVM sandbox image
docker/reproof-c/       C sandbox image (clang 18, ASan, UBSan)
docs/                   proposal, simulation results, run logs
status/                 public status page: chain snapshot script, page, role labels,
                        the validator's signed report
landing/                landing page at https://reproof.mdloglabs.org (Caddy + Cloudflare tunnel on Railway)
  docs-src/             the docs at /docs/: Markdown sources and build.py, see docs-src/STYLE.md
```

## Known limits

- The public corpus has four EVM cases and six C cases, and the testnet
  validator keeps one more EVM case as a private canary. Renaming every EVM
  canary per task stops a miner from recognizing a case by name. C canaries
  are not renamed yet. A miner can still learn every technique in the public
  corpus. A
  deployed subnet needs the proposal's size and private canaries at every
  validator.
- Several hotkeys behind one solver still earn about 1.2 times an honest
  miner's return in a 60-miner network (more in a smaller one). Random routing
  reduced this from about 7; it did not remove it.
- A REFUTE on a live report is an opinion weighted by track record, not a
  proof. Only `confirmed` comes with evidence.
- One validator on testnet. Validator collusion and weight copying are not
  tested.
- The effect a live report must show (its spec) is written by whoever runs the
  intake. Deriving it from a program's scope is not automated.

## Hackathon disclosure

- **Event.** 2026 Bittensor Global Hackathon, Track 1 (Build a Subnet), 27 November 2026 to 12 January 2027.
- **Pre-existing work: none.** Reproof was designed and written during the hackathon: the proposal for Checkpoint #1 ([`docs/PROPOSAL.md`](docs/PROPOSAL.md)), then all code in this repository, the corpus cases, the tests, the simulation, the testnet deployment (subnet 709, registered 13 December 2026), the status page and the landing page. It is not a fork of a subnet template or of another subnet.
- **Third-party software it builds on**, used as published and not counted as our work: the Bittensor SDK (`bittensor` 11), Foundry (forge, anvil) and the Solidity compiler for the smart-contract sandbox, clang and its sanitizers for the C sandbox, Docker, the Anthropic API and the SubQ Savant API for the optional agent miner, and Caddy and cloudflared for the landing page.

## License

MIT
