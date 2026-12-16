---
title: Limits and roadmap
description: What Reproof does not do yet, what has not been measured, and what comes next.
---

Reproof is a hackathon prototype running on testnet. This page lists its limits plainly, so you can judge a verdict, a miner's earnings or a deployment decision against what actually exists.

## Network

- **One validator.** Subnet 709 has one validator, the subnet owner's. Yuma consensus can only check a validator against others, so today that validator alone decides incentive. A second validator needs its own machine and stake; the guide is ready in [Run a validator](/docs/guides/run-a-validator/).
- **Testnet only.** There is no mainnet subnet. A mainnet decision comes after pilots with real users.
- **One machine.** The validator and every miner that answers it run on one VPS of the owner's as `systemd` services. If that VPS goes down, the subnet stops. They moved there on 16 December 2026 from a desktop whose reboot the day before had stopped the subnet for 34 minutes.

## Intake and verdicts

- **The hosted intake is by invitation.** The testnet validator takes EVM reports at [95-111-229-97.sslip.io](https://95-111-229-97.sslip.io/), with an API key the owner hands out. It runs on the validator's machine and has no uptime promise. It does not take C reports. To host your own, see [`docs/GATEWAY.md`](https://github.com/mdlog/reproof/blob/main/docs/GATEWAY.md).
- **Verdicts are not signed.** They are JSON files in the validator's state directory. A `confirmed` verdict does not need a signature, because you can re-run its exploit with `reproof check replay`. A `likely_invalid` verdict has no such check. The validator's per-miner report on the [status page](https://mdlog.github.io/reproof/) is signed.
- **Code goes to miners.** The validator sends your report and code to the miners it picks. Do not send code under an embargo you are not allowed to share. A [restricted](/docs/guides/send-reports/#before-you-send) report goes only to miners the operator trusts, but the link to a miner is plain HTTP and a miner with a language model sends the code to its provider.
- **The impact is proved, not the explanation.** A report with the right impact and the wrong cause comes back `confirmed`, with the real root cause in the verdict. See [Verdicts](/docs/how-it-works/verdicts/).

## Miners

- **The reference miner does not use AI.** UIDs 4 and 5 run the `reference` policy, and only UID 5 can be reached. The policy tries the techniques of the public corpus against the code, in its own sandbox. It does not read the report, and it can only confirm bug classes it already knows. A new miner that runs it unchanged splits the existing reference miner's incentive rather than adding what the subnet can verify.
- **Two miners use a language model, with a short record.** UID 6 has run the `agent` policy on testnet since 15 December 2026, first with Claude, which declined most of the reports it was asked about, then with SubQ Savant. UID 1 switched to the same policy, with SubQ Savant, on 16 December. The policy handles EVM only; for C tasks it falls back to the library. The model is rarely asked, because the same few canary snapshots come back and each is judged once. See [Miner policies](/docs/guides/miner-policies/).
- **Miners behind NAT need a public address.** The validator contacts public addresses only. UID 4, on a home network, is registered but has never been reached.

## Domains and toolchains

| Domain | What is supported |
|---|---|
| EVM | Solidity 0.8.28, EVM cancun, Foundry without network access. Exploits are `contract Exploit` with `function run(address setup)` |
| C | `.c` and `.h` files with a `harness.c` in the OSS-Fuzz convention, built with clang 18 under ASan and UBSan. An exploit is the bytes of one input |

Other languages, other compiler versions, and bugs without a mechanical oracle (web applications, business logic that does not move funds or crash) are out of scope.

## Sandbox

The sandbox is Docker with no network, all capabilities dropped, no new privileges, a read-only root, and limits of 2 GB of memory, 2 CPUs, 512 processes and a time budget. It uses the default Docker runtime. The runner can switch to gVisor through the `REPROOF_DOCKER_RUNTIME=runsc` environment variable, but the CLI does not expose it and the testnet validator runs without it. A validator that accepts exploits from the public on mainnet should use gVisor or a dedicated virtual machine.

## Corpus

The public corpus has 4 EVM cases and 6 C cases. Each validator also keeps private canaries that are never published. The proposal aimed at about 50 EVM tasks for the first corpus; the current one is smaller.

## Not measured yet

- **Reports on code no miner has seen.** This is the case that matters most to a bounty program. The planned pilot of eight unseen targets, modelled on public incidents, has not been run. The [delivery pilot](https://github.com/mdlog/reproof/blob/main/docs/PILOT.md) measured only the path: reports got in and came back with verdicts in 14 to 70 seconds.
- **Long RPC outages.** Validator and miners retry failed rounds and reconnect, but a long outage has not been tested.

## Economics

- **Nobody pays per verdict yet.** Miners are paid only by emission.
- **Testnet emission has no market value.** Mining on testnet is for trying the subnet, not for income.

See [Emissions and economics](/docs/how-it-works/economics/) for the planned model.

## Roadmap

The plan below is from the [Checkpoint #1 proposal](https://github.com/mdlog/reproof/blob/main/docs/PROPOSAL.md#9-roadmap), with the status on 15 December 2026.

| When (proposal) | Milestone | Status |
|---|---|---|
| 10–15 Dec | Local subnet, EVM sandbox and oracle, first canary corpus | Done, with a smaller corpus than planned |
| 13–22 Dec | Testnet subnet with one validator, the reference miner and two adversarial miners; adversarial simulation | Done: subnet 709, and the [simulation](https://github.com/mdlog/reproof/blob/main/docs/SIMULATION.md) |
| 3–11 Jan | C/C++ domain; intake and CLI; dashboard; pilot verdicts | C domain, `reproof check` and the status page are done. The hosted intake is live, by invitation, since 16 December. The unseen-code pilot is not done |
| 12 Jan | Final submission: repository, demo video, testnet deployment, pitch | In progress |
| After | Pilots with open-source maintainers and a bounty program; mainnet decision | Not started |

Beyond the proposal's dates, the next steps follow from the limits above: a second validator on another machine, a larger corpus, and the pilot on unseen code.
