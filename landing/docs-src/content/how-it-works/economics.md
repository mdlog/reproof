---
title: Emissions and economics
description: Where miner rewards come from, who earns what on a Bittensor subnet, what is real on testnet today, and what is only planned.
---

Reproof miners are not paid by the people who send reports. They are paid by the Bittensor network, in the
subnet's own token, for scoring well on the validator's tasks. This page explains that flow and separates
what runs today from what is planned.

## Where rewards come from

Each Bittensor subnet receives a stream of newly issued tokens, called emissions, in its own alpha token.
The chain splits each subnet's emission three ways. Reproof keeps Bittensor's default split:

| Recipient | Share | How it is divided |
|---|---|---|
| Subnet owner | 18% | To the subnet owner |
| Miners | 41% | By incentive, which Yuma consensus computes from the validators' weights |
| Validators and their stakers | 41% | By dividends, which Yuma consensus computes from stake and weights |

Reproof decides only one thing in this flow: the weights its validators set. Everything after that, including
consensus, incentive and payment, is done by the chain. See
[Scoring and incentives](/docs/how-it-works/incentives/) for how weights are computed.

## What miners are paid for

A miner earns for its moving-average score on validator tasks, most of which are canaries. In effect it is paid
for two things:

- **Proving real reports quickly.** A working exploit is the largest single reward, +1.0 at the top speed tier.
- **Refuting false ones on evidence.** +0.6 per false canary, and a share of +0.3 × skill on live reports.

It is not paid for volume, for the number of hotkeys it runs, or for text. Weight that no miner earns goes to
the owner's UID, and the chain burns miner emission sent to the owner's hotkey, so an empty or dishonest field
does not collect emissions by default.

## Why emissions fit this problem

The output of a miner can be checked by anyone who runs the oracle, so independent validators can agree on
scores without trusting each other. That is the setting in which Yuma consensus works well.

Emissions also pay for the cold start. Before any paying demand exists, almost every task is a canary.
Emissions pay miners to build the measured record on canaries that later makes their live verdicts worth
trusting.

## On testnet today

> [!IMPORTANT]
> Reproof runs only on Bittensor testnet, as subnet 709. Test TAO and testnet alpha have no market value.
> Nobody pays per verdict, and there is one validator, run by the subnet owner.

What has happened on subnet 709:

| When | Event |
|---|---|
| 13 December 2026, block 8651379 | Subnet registered (extrinsic `8651379-0006`), activated three blocks later |
| Block 8652032 | First weights on chain |
| Block 8652482 | First incentive: uid 1 has incentive 1.0 and 147.6 alpha of emission, uid 0 (the owner's validator) has dividends 1.0 |
| 15 December 2026 | A second reference miner, uid 5, registered from a VPS at the floor price of 0.0005 test TAO |

Registering a hotkey costs a burn that varies per subnet. On subnet 709 the price started at 1 test TAO, halves
every 360 blocks toward a floor of 0.0005, and is multiplied by 1.26 with each registration. Miners need their
own coldkeys, because emission paid to the owner's hotkeys is burned.

## What it costs to validate

Checking an answer is much cheaper than producing it. Writing an exploit can take hours; re-running one takes
seconds. In the pilot on 14 December 2026, sandbox time was under 2 seconds per report. Every limit in the
sandbox (memory, CPU, processes, 240 seconds of wall time) caps the worst case per run, and each task records
its sandbox time.

The validator is otherwise a Python process plus Docker. It needs no GPU and calls no paid API.

## Planned, not built

The proposal
([`PROPOSAL.md`](https://github.com/mdlog/reproof/blob/main/docs/PROPOSAL.md) section 8) describes how the
subnet would earn outside emissions. None of the following exists yet:

- **Paid verdicts.** Bug bounty platforms and security teams that receive outside reports would pay per
  verdict through a hosted intake API. The API exists (`reproof gateway`), with a daily limit per key; payment
  does not.
- **A free tier.** Maintainers of critical open-source projects would get verdicts for free, funded by the
  owner's share of emissions.
- **Buybacks.** Revenue from paid verdicts would buy the subnet's alpha.
- **A smaller canary share.** As live volume grows, fewer tasks would be canaries, and emissions would shift
  from training miners to paying for production work. Today the share is fixed by `--canary-share`.
- **First users.** The target is three open-source maintainers and one bounty program as pilots, starting
  with EVM projects. The pilot on 14 December 2026 used reports built from the public corpus, not reports
  from an outside program.

A move to mainnet has not been decided.
