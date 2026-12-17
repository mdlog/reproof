---
title: Round lifecycle
description: What the validator does in one round, from building tasks to putting weights on chain, with the time limits of each step.
---

The validator works in rounds. Each round it builds a small batch of tasks, puts each one through four
phases, folds the scores into its ledger and, when the chain allows it, sets weights. The phases are in
[`reproof/validator/engine.py`](https://github.com/mdlog/reproof/blob/main/reproof/validator/engine.py) and
the round loop in
[`reproof/neurons/validator.py`](https://github.com/mdlog/reproof/blob/main/reproof/neurons/validator.py).

{{diagram:round}}

## One round, step by step

{{steps}}
1. **Read the metagraph.** The validator reads the subnet's registered hotkeys, their UIDs and the endpoints they publish. It skips miners that publish a private or loopback address, unless it runs with `--allow-private-endpoints`, and logs each skipped UID once.
2. **Build the tasks.** A round has 6 tasks by default (`--tasks-per-round`). While live reports wait in the intake, each task is a live report with probability 0.25 and a canary otherwise (`--canary-share 0.75`). With an empty intake every task is a canary. Every snapshot gets a fresh salt and every task a random id, so a miner sees the same kind of object either way.
3. **Route.** Each task goes to 4 miners drawn at random from the reachable ones (`--fanout`). If fewer than 4 are reachable, all of them get it. Random routing is what limits Sybil hotkeys; see [Security model](/docs/how-it-works/security/).
4. **Collect commitments.** The validator posts the task to the 4 miners at the same time. Each answers with a verdict (CONFIRM, REFUTE or ABSTAIN), a confidence between 0 and 1, and a hash that binds its hotkey, the task, the verdict, a secret salt and the exploit bundle. The validator records when each answer arrived, counted from the moment it sent the task. A commitment with the wrong task id or hotkey, or an invalid signature, is dropped.
5. **Collect reveals.** Only after the commitment phase is closed does the validator ask each miner that committed for its reveal: the salt, the bundle and a root-cause note. It recomputes the hash and compares it with the commitment.
6. **Run the oracle.** The validator goes through the commitments in arrival order. Every CONFIRM whose reveal matches is re-run in the sandbox against the validator's own copy of the code. The first exploit that reproduces the spec's effect becomes the task's proof. Results are cached by snapshot and bundle, so the same exploit is run once. See [Oracle and sandbox](/docs/how-it-works/oracle/).
7. **Score.** Every answer is scored against the oracle's result, the canary label and the miner's record. See [Scoring and incentives](/docs/how-it-works/incentives/).
8. **Record.** The validator adds the scores to its ledger and writes one line per task to `tasks.jsonl`. For a live report it writes the triage result to `verdicts/<task id>.json` and moves the report file to the intake's `done/` folder. See [Verdicts](/docs/how-it-works/verdicts/).
9. **Close the round.** After the last task, each miner's mean score for the round is folded into its moving average, and the ledger is saved to `ledger.json`.
10. **Set weights if due.** The validator turns the moving averages into weights. If enough blocks have passed since its last `set_weights`, it signs and sends them. Otherwise it waits for a later round.
{{/steps}}

Tasks in a round run one after another. Within a task, the four miners are asked in parallel, both for
commitments and for reveals.

## Why commit before reveal

A miner that sees another miner's exploit could submit a copy. The two phases stop that:

- A commitment is a hash. It says nothing about the exploit, so there is nothing to copy while commitments
  are being collected.
- The hash includes the miner's hotkey, so a copied hash fails to match when another hotkey reveals it.
- The miner hands its reveal only to the validator that received the commitment, and only once.
- Every miner commits to its bundle before any reveal is requested. A bundle obtained afterwards does not
  match the earlier hash, and a CONFIRM whose reveal does not match costs −0.5.
- Verified exploits are ranked by when their commitment arrived, not by when they were revealed.

The format is in [`reproof/commit.py`](https://github.com/mdlog/reproof/blob/main/reproof/commit.py). The hash
is SHA-256 over a domain tag (`reproof-commit-v1`), the task id, the hotkey, the verdict, a 16-byte random salt
and a digest of the bundle. Only a CONFIRM carries a bundle.

## Time limits

| Step | Limit | Where it is set |
|---|---|---|
| Miner's commitment | 120 s for the reply to start, and 120 s to receive it | `Task.deadline_s` in `reproof/types.py` |
| Miner's reveal | 20 s | `HttpMinerClient` in `reproof/net.py` |
| One sandbox run | 240 s, then the container is killed | `run_poc` in `reproof/sandbox/runner.py` |
| Build of the snapshot or the exploit, inside the sandbox | 120 s each | the oracles' `build_timeout_s` default |
| One C run of the input | 10 s, 3 runs | `c_oracle.py` defaults |
| Gap between rounds | Next round starts 30 s after the last one started, or at once if the round took longer | `--pause` |
| Weights | No sooner than the subnet's weight rate limit: 100 blocks, about 20 minutes, on subnet 709 | the chain, or `--weights-every` if longer |

A miner that does not answer within its limit gets a score of 0 for the task and is listed as unreachable in
`tasks.jsonl`. Its average decays, so a miner that goes offline loses its weight. After five unanswered tasks in a
row it is benched: it is contacted for about one in ten of the tasks it is drawn for, the rest count as unanswered
(`benched` in `tasks.jsonl`), and another miner takes its place. One answer ends that.

## What one round costs in time

Measured on testnet subnet 709:

| Run | Time to verdict | Sandbox time |
|---|---|---|
| Pilot, 14 December 2026, six reports through `reproof check` | 14 to 70 s | under 2 s per report |
| Demo, 15 December 2026, three reports | 36 to 128 s | not recorded separately |

Most of the time to verdict is waiting for the report to be drawn, since about one task in four is a live
report while reports wait. The sandbox itself is a small share.

## From weights to emissions

Setting weights is not the end of the chain's side. On subnet 709:

| When | What happens |
|---|---|
| The validator logs `weights on chain` | The weights are stored as a timelocked commitment. Nobody can read them yet |
| The next epoch boundary (an epoch is 360 blocks, 72 minutes) | The chain opens the commitment and the weights become readable |
| One epoch later | Yuma consensus computes incentive from the opened weights and emissions follow |

So a miner's incentive changes between 72 and 144 minutes after the validator's `weights on chain` line. See
[Emissions and economics](/docs/how-it-works/economics/).

## Failures inside a round

- **A miner fails.** A refused connection, a timeout, a malformed or unsigned reply: the miner is left out of
  that task, as above.
- **The oracle fails.** If the sandbox breaks for a reason that is not the miner's, the answer is marked
  `oracle_fault` and scores nothing either way.
- **A live report cannot run.** Before a live report goes out, the validator runs its code with a PoC that does
  nothing. If the code does not build, Setup reverts, or the effect already holds, the report moves to
  `<intake>/failed/` with the reason and no miner sees it. If the sandbox itself is down, the report waits.
- **`set_weights` fails.** No permit yet, or RPC trouble: the validator logs the error once and tries again
  the next round. The spacing between weight updates is read from the chain, so it survives a restart.
- **A whole round fails.** The validator logs it and starts the next round. After 5 failed rounds in a row it
  exits. On subnet 709 the validator runs as a `systemd` service that starts it again 60 seconds later.
- **The validator restarts.** The ledger is reloaded from `ledger.json`, so moving averages and canary
  records carry over.
