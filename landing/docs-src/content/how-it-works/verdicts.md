---
title: Verdicts
description: The three results a live report can get, what each one means, what it does not mean, and how to check a confirmed one yourself.
---

When a validator judges a live report, it writes a triage result for the report receiver. There are three
possible results. Only one of them is a proof.

| Status | Means | Based on |
|---|---|---|
| `confirmed` | An exploit reproduced the spec's effect in the validator's sandbox. The exploit is attached | A proof. One miner is enough |
| `likely_invalid` | Nobody produced a working exploit, and the miners that refuted have a strong enough record, including on cases they were never shipped | An opinion, weighted by measured track record |
| `undecided` | Anything else | Nothing. The report goes to a human, as it would without the subnet |

The rule is `TaskRecord.triage` in
[`reproof/validator/engine.py`](https://github.com/mdlog/reproof/blob/main/reproof/validator/engine.py).

## confirmed

A report is confirmed when at least one miner's revealed exploit matched its commitment and reproduced every
effect in the spec, as decided by the [oracle](/docs/how-it-works/oracle/). If several did, the earliest
commitment is the one attached.

The verdict carries the proving miner's hotkey (`by`), its root-cause note and the exploit itself (`poc`). The
receiver does not have to trust the validator: `reproof check replay` runs the attached exploit against the
snapshot the receiver submitted, under the same spec, in a sandbox on the receiver's own machine. See
[Send reports](/docs/guides/send-reports/).

## likely_invalid

When nobody proves the report, the validator adds up the canary skill of every miner that answered REFUTE. If
the sum is at least 0.9, the result is `likely_invalid`.

Skill is informedness on canaries: the share of real canaries the miner confirmed with a working exploit, plus
the share of false canaries it refuted, minus one. It runs from 0 to 1. A miner that ignores the task, such as
one that refutes everything, scores 0, so its refutations add nothing. A new miner also starts at 0. The
formula is on [Scoring and incentives](/docs/how-it-works/incentives/#skill).

If the validator has private canaries, each refuter counts with the lower of two skills: its skill on all canaries,
and its skill on the private ones in the report's domain. A live report is never in the public corpus, so a record on
public cases alone does not show that a miner can judge it. On testnet, the reference miner kept an overall skill of 0.90
while it refuted all 580 real reports on the one private case in the two days to 17 December 2026. Under this rule
its refutation counts for nothing. A validator without private canaries has only the overall skill to go on.

The threshold is 0.9, not 1.0, so that one miner with a near-perfect record is enough. In the pilot on
14 December 2026 the threshold was 1.0. The testnet reference miner then had skill 0.999 after about 13,000
canaries, having missed 4 of about 5,240 real ones, and two false reports came back `undecided`. After the
change to 0.9, the same two reports came back `likely_invalid`.

The result lists the refuting hotkeys (`refuted_by`), their summed skill (`refute_skill`) and the hotkeys
whose exploits failed (`failed_pocs`).

## undecided

Nobody proved the report and the refuters' combined record is not strong enough. Reproof has no opinion it can
back, and says so. An `undecided` report should be handled as if the subnet had not seen it.

Before a report ends here it is asked twice: the second time every miner that is online gets it, with 300 seconds
instead of 120.

## Impact, not explanation

The oracle checks the effect in the spec, not the report's explanation. A report that names the wrong function
or the wrong bug class is still confirmed if the code is vulnerable to the claimed impact and a miner proves it.
The root-cause note attached to the verdict is the proving miner's, and can differ from the report's.

On 15 December 2026, a false report on the public `reentrancy-vault` case, claiming an integer overflow,
was sent against the vulnerable code. It was confirmed in 102 s. The attached root cause was the reentrancy in
`Vault.withdraw`, not the overflow the report claimed. The same false report against the patched code came
back `likely_invalid`.

For a receiver this means `confirmed` answers "can the impact in the spec be reached on this code", which is
the question that decides a payout. It does not certify the report's analysis.

## What a verdict does not say

- **Severity.** The spec sets the bar for reproduction. Reproof does not grade how bad the bug is.
- **Anything outside the spec.** A report whose impact cannot be written as an on-chain effect or a sanitizer
  crash cannot be confirmed. At best it is `undecided`.
- **Certainty for `likely_invalid`.** It is an informed opinion. A real bug that none of the four miners asked
  could exploit can still come back `likely_invalid`.

## The verdict file

The validator writes one JSON file per live report to `<state-dir>/verdicts/<task id>.json`:

| Field | Meaning |
|---|---|
| `task_id` | The random id the task had on the subnet |
| `source` | The intake file name, which `reproof check` uses to find the verdict |
| `queued_at`, `judged_at` | Unix times when the report was queued and judged |
| `block` | The chain block at judgment |
| `miners_asked` | How many miners got the task |
| `answers` | Counts of CONFIRM, REFUTE and ABSTAIN among the miners that answered |
| `oracle_seconds` | Sandbox time spent on this report |
| `attempts` | 1, or 2 when the first round was undecided |
| `status` | `confirmed`, `likely_invalid`, `undecided`, or `failed` when the validator could not run the report |
| `error` | For `failed`: the reason, such as the compiler's message |
| `by`, `root_cause`, `poc` | For `confirmed`: the proving hotkey, its note and the exploit |
| `refuted_by`, `refute_skill`, `failed_pocs` | Otherwise: the refuters, their summed skill, and miners whose exploits failed |

The exploit stays in the validator's state directory. It is not included in the signed validator report or on
the status page.

## Measured results

Live reports sent through `reproof check` on testnet subnet 709:

| Date | Code | Report | Result | Time |
|---|---|---|---|---|
| 14 December 2026 | Vulnerable | Real | `confirmed` | 38 s |
| 14 December 2026 | Vulnerable | Real | `confirmed` | 70 s |
| 14 December 2026 | Patched | False | `undecided` (threshold 1.0) | 68 s |
| 14 December 2026 | Patched | False | `undecided` (threshold 1.0) | 45 s |
| 14 December 2026 | Patched | False | `likely_invalid` (threshold 0.9) | 19 s |
| 14 December 2026 | Patched | False | `likely_invalid` (threshold 0.9) | 14 s |
| 15 December 2026 | Vulnerable | Real | `confirmed` | 128 s |
| 15 December 2026 | Vulnerable | False, wrong bug class | `confirmed` | 102 s |
| 15 December 2026 | Patched | False | `likely_invalid`, refute skill 1.883 | 36 s |

Replaying the two confirmed exploits from 14 December on the receiver's side took 0.3 s and 0.2 s of sandbox
time. All reports came from the public corpus, which the testnet miners know. These runs show the pipeline
working end to end, not how well miners do on reports they have not seen.
