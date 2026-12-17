---
title: Canaries
description: Tasks whose answer the validator already knows, mixed in with live reports so every miner's accuracy is measured all the time.
---

A canary is a task whose true answer the validator knows but the miner does not. Most of a validator's
tasks are canaries. They are what makes a REFUTE worth anything: a miner's refutation of a live report counts
only as far as its record on canaries says it can tell real bugs from false ones.

## Where canaries come from

Canaries are built from cases in a corpus. A case is one known bug, stored with everything needed to pose it
both ways:

| Part | Contents |
|---|---|
| `vulnerable/` | The code with the bug |
| `patched/` | The same code with the bug fixed |
| `exploit/` | A reference exploit (EVM) or crash input (C) |
| `case.json` | The spec, the root cause and three reports: a valid one, a near miss and a slop one |

The public corpus is in [`corpus/`](https://github.com/mdlog/reproof/blob/main/corpus) and has four EVM cases
and six C cases. A validator can also keep private cases on its own machine (`--private-corpus`). Those never
leave the machine, so no miner can have stored their answers. At start the validator logs a SHA-256 digest of
each private case, so the set can be published later and checked against the log.

`reproof corpus` checks every case before it is used: the reference exploit must reproduce on the vulnerable
code, fail on the patched code, and an exploit that does nothing must fail on both.

## Five kinds of canary

Each canary pairs one snapshot with one report:

| Kind | Code | Report | True answer | What it catches |
|---|---|---|---|---|
| `valid` | Vulnerable | The valid report | Real | Miners that refute without testing |
| `valid_misdescribed` | Vulnerable | The near-miss report | Real | Miners that judge the explanation instead of the code |
| `patched_replay` | Patched | The valid report | False | Miners that remember which bugs are real |
| `near_miss` | Patched | The near-miss report | False | Miners that confirm anything close to a known bug |
| `slop` | Patched | The slop report | False | Miners that confirm anything that sounds plausible |

`patched_replay` is the one that defeats memorizing. It is a true historical report, shown against code where
the bug has been fixed. A miner that recognizes the bug and replays a stored exploit sends a CONFIRM that fails
in the sandbox, and pays for it.

`valid_misdescribed` follows from the rule that the oracle judges impact, not prose. The report points at the
wrong place, but the code is vulnerable, so an exploit that produces the spec's effect proves it. See
[Verdicts](/docs/how-it-works/verdicts/).

## How canaries are drawn

For each canary the validator picks a case at random, then picks a real kind with probability 0.4 or a false
kind with probability 0.6, then a kind within that group. Among real kinds, `valid` is three times as likely as
`valid_misdescribed`. The three false kinds are equally likely.

> [!IMPORTANT]
> The 40% share of real canaries is set on purpose. A miner that refutes everything earns +0.6 on each false
> canary and −2.0 on each real one, so it breaks even when 23% of canaries are real (0.6 / 2.6). Below that,
> blanket refusal pays. See [Scoring and incentives](/docs/how-it-works/incentives/).

While live reports wait in the intake, 75% of tasks are canaries. With an empty intake, all of them are.

## Keeping canaries hidden

A canary measures most when a miner cannot recognize the case it came from. Every canary is changed before it is
sent:

- **A fresh salt.** A `// build <tag>` line with a random 16-hex-digit tag is added to every file, so a
  snapshot never has the same hash twice. Live reports are salted the same way.
- **New names (EVM only).** Contracts, interfaces and libraries, except `Setup`, get new generated names such as
  `StakeRouter`. Files named after them are renamed, and the report text is updated to match. Function names
  stay, because they are part of the interface the exploit calls. C canaries are salted but not renamed.
- **Varied text.** The report is rendered in one of four styles (advisory, bounty, terse, verbose), each with
  several openings. The style is chosen independently of whether the report is true.
- **Random ids.** Task ids are random, and the miner sees the same fields for every task: id, domain, snapshot,
  snapshot hash, report, spec and deadline.

The generated names look like ordinary contract names, so the renaming does not itself mark a task as a canary.

This does not hide a public case from a miner that knows the corpus: the spec and the function names are the same
each time. Skill on public cases therefore says little about code nobody has seen. A validator's private cases
(`--private-corpus`) measure that, and only they let a REFUTE dismiss a live report. See
[Verdicts](/docs/how-it-works/verdicts/#likely_invalid).

## When the label is wrong

The oracle outranks the label. If a miner's exploit reproduces the effect on a canary labeled false, the task
is treated as real for every miner on it, and the overturned label is recorded. A mistake in the corpus then
costs the validator a bad canary, not the miner that found the bug.

## Limits

> [!NOTE]
> These are known gaps in the current build, not plans.

- **The corpus is small.** Ten public cases. The reference miner knows the technique of every public case and
  tries each one, which is why its canary record is near perfect. Its record says little about code it has not
  seen, and performance on unseen code has not been measured.
- **Live text differs from canary text.** Canary reports are rendered from the four styles above. A live report
  reaches miners in the reporter's own words, and live EVM code keeps its own names. A miner that learned to
  spot the difference could be accurate on canaries and refute every live report. No classifier has been
  trained to test this yet.
- **The private pool is not encrypted.** The proposal described an encrypted canary pool per validator. Today
  the private corpus is a directory on the validator's machine.
