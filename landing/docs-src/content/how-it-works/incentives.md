---
title: Scoring and incentives
description: How each answer is scored, how scores become weights on chain, and why guessing, refuting everything or copying does not pay.
---

Every answer a miner gives is scored once, right after the oracle has run. Scores feed a moving average per
miner, and the moving averages become the weights the validator puts on chain. All values on this page are
the defaults in
[`reproof/scoring.py`](https://github.com/mdlog/reproof/blob/main/reproof/scoring.py), the same code the
simulations run.

## Score per task

A miner's answer has a verdict and a confidence `p`: its stated probability that the report is real.

| Answer | Situation | Verdict score |
|---|---|---|
| CONFIRM | The exploit reproduced in the validator's sandbox | +1.0 × speed tier |
| CONFIRM | The exploit did not reproduce, or no exploit was sent | −0.5 |
| CONFIRM | The reveal does not match the commitment | −0.5 |
| CONFIRM | The sandbox failed for a reason that is not the miner's | 0, and the task is not counted |
| REFUTE | False canary | +0.6 |
| REFUTE | Real canary, or a live report another miner proved on the same task | −2.0 |
| REFUTE | Live report nobody proved | +0.3 × the miner's skill |
| ABSTAIN | Any task | 0 |

The oracle outranks the label. If any exploit reproduces on a task, the report counts as real for every miner
on it, even if the canary was labeled false.

The asymmetry is deliberate. Missing a real bug is the most dangerous error, so it costs the most. A failed
CONFIRM costs less, but enough that sending exploits that do not work loses money.

### Speed tiers

Verified exploits on the same task are ranked by when their commitment reached the validator:

| Rank | 1st | 2nd | 3rd | 4th |
|---|---|---|---|---|
| Speed tier | 1.0 | 0.6 | 0.4 | 0.25 |

With four miners per task there is no 5th. The rule that exploits with the same trace share one slot
(`dedup_traces`) is in the code but off. In simulation it did not stop Sybil hotkeys and paid a miner 25% more
for a cosmetic change to its exploit.

### Calibration

On canaries, where the answer is known, the confidence is scored too:

```text
q = p        if the report is real
q = 1 - p    if it is false
q is clamped to [1/64, 63/64]

calibration = 0.2 × (1 + log2(q))
```

The term is 0 at `p = 0.5`, at most +0.195 for a confident right answer, and as low as −1.0 for a confident
wrong one. Live reports have no known answer, so they get no calibration term.

If more than half of a miner's tasks in a round are ABSTAIN, its calibration bonus for that round is void. A
negative calibration still counts. This stops a miner from abstaining on hard tasks and collecting the bonus
on easy ones.

## Skill

Skill measures whether a miner's verdicts carry information. It is informedness, also called Youden's J,
computed over the miner's non-abstain answers on canaries:

```text
tpr = (tp + 1) / (tp + fn + 2)     share of real canaries confirmed with a working exploit
tnr = (tn + 1) / (tn + fp + 2)     share of false canaries refuted

skill = max(0, tpr + tnr - 1)
```

The `+1` and `+2` are a small prior, so a new miner starts at 0. A miner that answers the same way regardless
of the task, such as one that refutes everything, also scores 0.

Skill does two things. It scales the provisional pay for refuting a live report, and it decides whether
refutations add up to a `likely_invalid` [verdict](/docs/how-it-works/verdicts/).

> [!NOTE]
> The proposal paid live refutations by plain accuracy on canaries. Most reports are false, so a miner that
> refutes everything has high accuracy. In simulation, with few canaries and weak honest miners, it took 35%
> of the weight. Under informedness its score was negative in all twelve regimes tested.

## From scores to weights

{{diagram:weights}}

{{steps}}
1. **Round mean.** At the end of each round, a miner's verdict scores plus calibration are averaged over the tasks it answered in that round.
2. **Moving average.** The round mean is folded into the miner's moving average with α = 0.01 per task, so the average reflects roughly its last hundred tasks.
3. **Sharpen.** Each miner's raw weight is its moving average squared. A negative average counts as 0.
4. **Newcomer floor.** Miners with fewer than 20 scored tasks share a reserve of 0.002 each, capped at 0.5 in total, so a new miner is not at zero before it has a record. Everyone shares the rest in proportion to raw weight.
5. **Map to UIDs.** Weights are mapped from hotkeys to UIDs. Weight that nobody earned goes to the subnet owner's UID. The chain burns miner emission paid to the owner's hotkey, so in a round with no deserving miner, nobody is paid.
6. **Set weights.** The validator signs `set_weights` with its hotkey when the subnet's rate limit allows. On subnet 709 the weights are committed timelocked and opened at the next epoch boundary.
{{/steps}}

## Worked examples

Confidences are those the open-source policies send: the reference miner says 0.98 when it confirms and 0.05
when it refutes, the always-REFUTE miner 0.05 and the always-CONFIRM miner 0.95.

| Miner | Task | Verdict | Calibration | Total |
|---|---|---|---|---|
| Reference, first to prove | Real canary | +1.0 | +0.19 | +1.19 |
| Reference | False canary | +0.6 | +0.19 | +0.79 |
| Always REFUTE | Real canary | −2.0 | −0.66 | −2.66 |
| Always CONFIRM, exploit fails | False canary | −0.5 | −0.66 | −1.16 |
| Always CONFIRM, exploit fails | Real canary | −0.5 | +0.19 | −0.31 |

+1.19 and +0.79 are the per-task scores the testnet validator logs for the reference miner.

## Why the obvious strategies lose

| Strategy | What stops it |
|---|---|
| Confirm everything with a fake exploit | The sandbox runs it. Every failure costs −0.5 plus a calibration penalty |
| Refute everything | 40% of canaries are real and each miss costs −2.0. Live refutations pay by skill, which is 0 for this strategy |
| Remember which known bugs are real | Patched-replay canaries show a real report on fixed code, and EVM names are changed per task |
| Copy another miner's exploit | Commit-reveal: the hash binds the hotkey and the bundle, and ranking uses commitment time |
| Answer only easy tasks | Abstaining scores 0, and abstaining on more than half a round voids the calibration bonus |

In simulation, four miners of equal skill each played the honest policy (confirm what reproduces, refute on
evidence, otherwise abstain), and then one of them deviated
([`SIMULATION.md`](https://github.com/mdlog/reproof/blob/main/docs/SIMULATION.md) section 3.6):

| Policy of the fourth miner | Weight share (fair share 0.250) |
|---|---|
| Honest | 0.250 |
| Refutes whenever it found no exploit | 0.131 |
| Sends a non-working exploit whenever it found none | 0.022 |
| Honest verdicts, confidence forced to 0 or 1 | 0.198 |

That checks three specific deviations. It is not a proof that the honest policy is an equilibrium.

## On testnet

On subnet 709 the always-REFUTE miner (uid 2) and the always-CONFIRM miner (uid 3) hold incentive 0. Weights
the validator set on 15 December 2026 at block 8664217:

| UID | Miner | Weight |
|---|---|---|
| 1 | Reference policy, on the machine the validator ran on | 0.657 |
| 5 | Reference policy, on a VPS (a separate machine at the time) | 0.341 |
| 4 | Registered, never reached | 0.002 |

Uid 4's 0.002 is the newcomer floor. It had never answered a task, and at the time an unanswered task did not count as
scored, so it stayed a newcomer. Unanswered tasks now count with a score of 0, so the floor ends after 20 tasks either way.

## Known gaps

- **Sybil hotkeys still gain.** Each task goes to 4 random miners, so one solver behind several hotkeys is paid
  for the work it does, not once per hotkey. Some gain remains when two of its hotkeys are drawn for the same
  task: in simulation, 1.2 to 1.7 times an honest miner's return per unit of work, against 7.1 to 7.7 if every
  miner got every task. The target of at most 1 is not met.
- **One validator.** All testnet weights come from the owner's validator. Behavior with several validators,
  including weight copying, is not tested.
