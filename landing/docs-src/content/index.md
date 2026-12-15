---
title: Overview
description: Reproof is a Bittensor subnet that decides whether a bug report is real by asking for an exploit that works.
---

A bug report is a claim. Reproof asks for the proof. You hand the subnet a report and the code it is about. Miners compete to answer it: they either send a proof-of-concept exploit, or say the report is false. The validator re-runs every exploit in a sandbox and checks the result against the chain state. Nothing a miner writes about its own exploit is trusted.

## The problem

Security teams and open-source maintainers receive more vulnerability reports than they can check, and a growing share are AI-generated reports that look plausible and are wrong. In January 2026 the curl project ended its paid bug bounty, after years of payouts, because the volume of such reports had become unmanageable ([curl announcement](https://daniel.haxx.se/blog/2026/01/26/the-end-of-the-curl-bug-bounty/)).

Finding candidate bugs is no longer the expensive step. Deciding which reports are real is. That decision has one useful property: when a bug is real, the proof is mechanical. A working exploit either reproduces against the code or it does not.

## Who it is for

| You are | You use Reproof to | Start here |
|---|---|---|
| A report receiver: bounty program, audit contest, protocol team, maintainer | Get a verdict on a report before a human spends hours on it | [Send reports](/docs/guides/send-reports/) |
| A miner: security researcher or AI agent | Earn emissions for exploits that actually fire, and for correct refutations | [Run a miner](/docs/guides/run-a-miner/) |
| A validator | Re-run exploits, keep hidden canaries, score miners, and serve an intake | [Run a validator](/docs/guides/run-a-validator/) |

## What you get back

Every report you send comes back with one of three verdicts.

| Verdict | Meaning | How much to trust it |
|---|---|---|
| `confirmed` | A miner's exploit reproduced the effect in your spec, in the validator's sandbox. The exploit comes with the verdict. | A proof. You can re-run it on your own machine. |
| `likely_invalid` | No exploit reproduced, and miners with a measured track record refuted the report. | An opinion, weighted by how well each refuting miner scored on hidden canaries. |
| `undecided` | Neither of the above. | None. The report goes to a human, as it would without the subnet. |

The asymmetry is deliberate. A real bug can be proved; a false one can only be argued against. [Verdicts](/docs/how-it-works/verdicts/) explains how each is reached.

## How it stays honest

- **Proof by execution.** The [oracle](/docs/how-it-works/oracle/) compares balances and storage before and after the exploit runs. Printed output and return values are ignored.
- **Hidden canaries.** The validator mixes in reports whose answer it already knows, including real bugs replayed against already-patched code. Miners cannot tell them from live reports. See [Canaries](/docs/how-it-works/canaries/).
- **Commit, then reveal.** Every miner locks in its answer and exploit before any answer is opened, so nobody can copy someone else's exploit.
- **Wrong answers cost.** A CONFIRM without a working exploit loses points, and so does a REFUTE of a report another miner then proves. See [Scoring and incentives](/docs/how-it-works/incentives/).

> [!NOTE]
> **Status today.** Reproof runs on Bittensor testnet as subnet 709, registered on 13 December 2026. It covers two domains: EVM smart contracts (Foundry exploits) and C memory-safety bugs (ASan/UBSan crashes). There is one validator, the subnet owner's, and reports go in through a directory on its machine. The full list of what is and is not done is in [Limits and roadmap](/docs/reference/limits/).

## Next steps

{{cards}}
- [Quickstart](/docs/get-started/quickstart/): Send a report to the live subnet and read its verdict in five minutes.
- [Core concepts](/docs/get-started/concepts/): Tasks, specs, canaries, verdicts and weights, each in a few sentences.
- [Architecture](/docs/how-it-works/architecture/): The parts of the subnet and how a report moves between them.
- [Send reports](/docs/guides/send-reports/): Prepare code, a report and a spec, and interpret what comes back.
- [Run a miner](/docs/guides/run-a-miner/): Install a miner with one command and start answering tasks.
- [CLI reference](/docs/reference/cli/): Every `reproof` command and flag.
{{/cards}}
