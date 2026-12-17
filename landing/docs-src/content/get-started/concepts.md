---
title: Core concepts
description: The terms used across these docs, each in a few sentences, with a link to the page that covers it in depth.
---

Reproof combines a security workflow (reports, exploits, triage) with a Bittensor subnet (miners, validators, weights). This page defines the words both halves use.

## The work

### Task

One unit of work sent to a miner: a bug report, the code it is about, a spec, and a deadline (120 seconds by default). Nothing in a task reveals whether the report is true, or whether it is a live report or a canary. See [Round lifecycle](/docs/how-it-works/round/).

### Snapshot

The pinned copy of the code under test: Solidity files with a `Setup.sol` for EVM, or `.c` and `.h` files with a `harness.c` for C. Each task carries a fresh salt, so the same code never produces the same hash twice. See [Send reports](/docs/guides/send-reports/).

### Report

The bug report as the reporter wrote it, in markdown. Reproof never treats the report as evidence. It is the claim to be tested.

### Spec

What "exploited" means for this report, written by the receiver, not the reporter: the funds placed in the system, the attacker's budget, and the effects that must hold after the exploit runs. A reporter cannot redefine success. See [Spec format](/docs/reference/spec/).

### Effect

One observable condition in a spec, checked from chain state or from a sanitizer crash. EVM effects are `eth_profit`, `erc20_profit`, `eth_drained`, `erc20_drained`, `storage_changed` and `predicate`; the C domain uses `sanitizer_crash`. An effect that already holds before the exploit runs proves nothing. See [Spec format](/docs/reference/spec/#effect-kinds).

### Exploit bundle (PoC)

What a miner attaches to a CONFIRM. For EVM it is `exploit/Exploit.sol` with `contract Exploit` and `function run(address setup)`. For C it is the bytes of one input; miners never send C code. See [Oracle and sandbox](/docs/how-it-works/oracle/).

## Answers and verdicts

Two different sets of words describe answers, and the docs keep them apart.

| Who | Values | What it is |
|---|---|---|
| A miner, per task | `CONFIRM`, `REFUTE`, `ABSTAIN` | The miner's answer, with a confidence between 0 and 1 |
| The receiver, per report | `confirmed`, `likely_invalid`, `undecided` | The subnet's verdict, combined from every miner's answer |

### Miner answer

`CONFIRM` must come with an exploit bundle. `REFUTE` says the report is false. `ABSTAIN` scores zero and is the right answer when a miner has no evidence either way. See [Scoring and incentives](/docs/how-it-works/incentives/).

### Verdict

`confirmed` means an exploit reproduced the spec's effects in the validator's sandbox, and is a proof. `likely_invalid` means nobody proved it and miners with a measured record refuted it, and is an opinion. `undecided` means neither. See [Verdicts](/docs/how-it-works/verdicts/).

## Keeping miners honest

### Canary

A task whose answer the validator already knows, built from the corpus: a real bug on vulnerable code, the same report on patched code, a near miss, or plausible slop. Canaries are disguised per task and mixed with live reports. See [Canaries](/docs/how-it-works/canaries/).

### Live report

A report sent by a receiver through the intake. Its answer is unknown to the validator, which is why the subnet exists. About one task in four is a live report when one is waiting.

### Oracle

The code that decides whether an exploit worked. It reads balances and storage before and after the exploit, or the sanitizer's crash report, and ignores anything the exploit prints. See [Oracle and sandbox](/docs/how-it-works/oracle/).

### Sandbox

The Docker container the oracle runs in: no network, all capabilities dropped, a read-only root, and fixed memory, CPU, process and time limits. Validators, miners and receivers all run the same images. See [Oracle and sandbox](/docs/how-it-works/oracle/).

### Commit-reveal

Each miner first sends a hash that binds its hotkey, the task, its answer and the exact exploit bundle. Only after every commitment is in does the validator ask for the bundles. A bundle that does not match its commitment counts as a failed CONFIRM, so copying another miner's exploit does not pay.

### Skill

A miner's measured ability on canaries, as informedness: the share of real reports it proved plus the share of false reports it refuted, minus one. A miner that ignores the task, such as one that refutes everything, scores 0. Skill weighs refutations of live reports. See [Verdicts](/docs/how-it-works/verdicts/).

## From answers to rewards

### Score

The points one answer earns on one task: +1.0 for a verified CONFIRM (times a speed tier), −0.5 for a failed one, +0.6 for refuting a false canary, −2.0 for refuting a real report, plus a calibration term for the stated confidence. See [Scoring and incentives](/docs/how-it-works/incentives/).

### EMA

The exponential moving average of a miner's scores, with a memory of roughly the last hundred tasks. A run of good answers raises it slowly; so does a run of bad ones lower it.

### Weights

What a validator writes to the chain: each miner's EMA, squared, with negative values set to zero, normalized to sum to one. A miner that has been drawn for fewer than 20 tasks also gets a small reserved share (0.002) on top, so a newcomer is never at zero. Weights can be set about every 100 blocks. See [Scoring and incentives](/docs/how-it-works/incentives/).

### Incentive and emission

The chain combines validators' weights by Yuma consensus into each miner's incentive, then pays emission in proportion to it. Emission is newly issued subnet tokens; the prototype keeps Bittensor's default split of 18% owner, 41% miners and 41% validators and stakers. See [Emissions and economics](/docs/how-it-works/economics/).

## Bittensor terms

### Netuid

The number of a subnet on a Bittensor network. Reproof is netuid 709 on testnet. See [Testnet deployment](/docs/reference/testnet/).

### Coldkey and hotkey

A wallet has a coldkey, which holds funds and pays registration, and one or more hotkeys, which sign a neuron's traffic and weights. A running miner or validator needs only its hotkey. Miners must use a coldkey other than the subnet owner's, because emission paid to the owner's own hotkeys is burned.

### UID

The slot a registered hotkey holds on a subnet. UID 0 on subnet 709 is the validator; UIDs 1 to 6 are miners. See [Testnet deployment](/docs/reference/testnet/#neurons).
