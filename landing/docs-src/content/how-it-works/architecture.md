---
title: Architecture
description: The parts of a Reproof subnet, who runs each one, and how a report travels between them.
---

A Reproof subnet has three kinds of participants: the people who receive bug reports, the validators that
check answers, and the miners that produce them. The Bittensor chain connects them: it records who is
registered, carries the validators' weights and pays the miners. Everything that decides whether a report is
real happens in a sandbox on the validator's machine.

{{diagram:architecture}}

## Components

### Report receiver

A bounty program, an audit contest or a protocol team that wants a verdict on a report it received. It uses
`reproof check` to queue the report together with the code it is about and a spec that says which on-chain
effect would make the report true. It reads the verdict back and can re-run a confirmed exploit on its own
machine with `reproof check replay`. See [Send reports](/docs/guides/send-reports/).

### Intake

A directory on the validator's machine (`--intake`). Each queued report is one JSON file holding the
snapshot, the report text and the spec. After the round that judged it, the file moves to `done/` and the
verdict is written to the validator's state directory. There is no hosted API yet: today a receiver needs
access to that machine, or an operator who runs `reproof check` for them.

### Validator

One long-running process, `reproof validator`, that does six jobs:

- **Task source.** Builds each task from either a hidden canary or a waiting live report. See
  [Canaries](/docs/how-it-works/canaries/).
- **Router.** Sends each task to 4 miners drawn at random (`--fanout`).
- **Commit-reveal client.** Collects every miner's commitment first and asks for the exploits only after the
  commitment phase is closed.
- **Oracle runner.** Re-runs every revealed exploit in the sandbox. See
  [Oracle and sandbox](/docs/how-it-works/oracle/).
- **Ledger.** Keeps each miner's moving-average score and its record on canaries in `ledger.json`, which
  survives a restart.
- **Weight setter.** Converts the ledger into weights and signs `set_weights` with its hotkey. The coldkey
  is not needed while it runs.

### Miners

Each miner runs `reproof miner`, an HTTP server on a port it publishes on chain. Behind the server is a
*policy*, the code that turns a task into an answer: CONFIRM with an exploit, REFUTE, or ABSTAIN. The
open-source `reference` policy tests every exploit in its own copy of the sandbox before it confirms. See
[Miner policies](/docs/guides/miner-policies/).

> [!NOTE]
> The honest miners on testnet (uids 1 and 5) run the `reference` policy. It uses no AI and does not read the
> report: it tries a library of known exploit techniques against the code. Uids 2 and 3 run the always-REFUTE
> and always-CONFIRM policies, which exist to show that they earn nothing. The `agent` policy, which adds Claude, handles EVM only
> and has been tested against a stand-in for the API and the real sandbox, not against the real API.

### Sandbox images

Two Docker images hold the pinned toolchains: `reproof-evm:0.1` (Foundry with solc 0.8.28) and
`reproof-c:0.1` (clang 18 with ASan and UBSan). The validator, the miners and a receiver that replays an
exploit all use the same images, so a result reproduces the same way on each machine.

### Bittensor chain

The chain holds the metagraph (registered hotkeys, their UIDs and published endpoints), validator permits and
stake. It takes the validator's weights, combines the weights of all validators with Yuma consensus, and pays
emissions to miners in proportion to the resulting incentive. See
[Emissions and economics](/docs/how-it-works/economics/).

### Status page and validator report

The chain shows weights and incentive but not why. A public status page, https://mdlog.github.io/reproof/,
is rebuilt from the chain every 30 minutes. Alongside it the validator publishes a report of what it measured
per miner (canary results, failed exploits, live answers), signed with its hotkey. The signature shows which
hotkey wrote the report. It does not prove the numbers, and the page labels them as self-reported. The report
never contains case names, code, reports or exploits.

## What runs where

| Component | Runs on | Operated by | Trusted for |
|---|---|---|---|
| `reproof check` | The validator's machine today | The report receiver, or the validator operator for them | Nothing: it only queues and reads |
| Validator and its sandbox | The validator's machine | The validator operator | Every score and every verdict |
| Miner and its sandbox | The miner's machine | The miner | Nothing: its exploits are re-run by the validator |
| `reproof check replay` | The receiver's machine | The receiver | The receiver's own check of a confirmed exploit |
| Chain, Yuma consensus, emissions | Bittensor | The network | Registration, weights, payment |
| Status page | GitHub Actions and Pages | The subnet owner | A public view; validator numbers are self-reported |

## How a report travels

A receiver queues a report into the intake. On its next round the validator reads the metagraph, picks the
miners that publish a reachable endpoint, and builds six tasks. While reports are waiting, each task is a live
report with probability 0.25 and a canary otherwise, so a queued report is usually picked up within one
round.

The validator posts the task to four random miners. Each miner answers with a commitment: its verdict, its
confidence and a hash that binds its hotkey, the task and the exact exploit bundle. When all commitments are
in, the validator asks each miner for its bundle and checks it against the hash. It runs every confirmed
exploit in the sandbox against its own copy of the code. The first exploit that reproduces the spec's effect
becomes the proof.

The validator then scores every answer, updates the ledger, and writes the triage result for a live report to
`<state-dir>/verdicts/`. When the subnet's rate limit allows, it puts new weights on chain. The full sequence
is in [Round lifecycle](/docs/how-it-works/round/).

## Transport and authentication

Validators and miners talk over plain HTTP with two routes on the miner, `/v1/commit` and `/v1/reveal`
(protocol `reproof/1`, see
[`reproof/protocol.py`](https://github.com/mdlog/reproof/blob/main/reproof/protocol.py)).

- **Requests are signed.** Every request carries Bittensor's `btauth/1` headers: the validator's hotkey
  signs the method, path, body hash, the receiving miner's hotkey and a nonce. A request signed for one miner
  is rejected by another.
- **Only validators are served.** A miner answers hotkeys that hold a validator permit in the current
  metagraph, plus the subnet owner's hotkey, which is the only validator on a new subnet before permits are
  handed out.
- **Replies are signed.** The miner signs each commitment and reveal with its own hotkey, so the validator
  holds evidence of what each miner said.
- **A reveal is given once, to one caller.** Only the validator that received a commitment can ask for its
  reveal, and only once. Unclaimed reveals expire after 15 minutes.
- **The validator goes where the chain says, and nowhere else.** It contacts public addresses only, unless
  started with `--allow-private-endpoints`, so a miner cannot point it at the validator's own internal
  network. It ignores proxy settings and does not follow redirects.
- **Sizes are bounded.** A task is at most 2 MiB, a reply at most 1 MiB. A miner works on at most 32
  requests at once and answers `503` to the rest.
