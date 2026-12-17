---
title: Security model
description: Who has to trust whom in Reproof, the attacks the design expects, what stops each one, and what has not been tested.
---

Reproof assumes that miners are adversaries. They are paid by score, so any way to score without doing the
work will be tried. The design answers that by never taking a miner's word for anything that can be checked.
This page lists what each party must trust, the attacks the build defends against, and the gaps that remain.

## Trust boundaries

| Party | Trusted for | Not trusted for |
|---|---|---|
| Validator | Running the oracle honestly, keeping canary labels private, setting weights from its ledger | Nothing it publishes is taken as proof: its report is signed but self-reported |
| Miner | Nothing | Every exploit is re-run by the validator. Every commitment is checked against its reveal |
| Report receiver | Writing a spec that matches the program's scope | A wrong spec gets a wrong verdict. The subnet cannot tell |
| Bittensor chain | Registration, permits, weights, consensus and payment | — |

A receiver does not have to trust the validator for a `confirmed` verdict. `reproof check replay` runs the
attached exploit against the receiver's own snapshot on the receiver's own machine. `likely_invalid` has no
such check: it rests on the validator's measurement of miner skill.

## Attacks and defenses

Each row names the test or run that shows the defense. Tests are in
[`tests/`](https://github.com/mdlog/reproof/blob/main/tests).

| Attacker | Attack | Defense in the build | Evidence |
|---|---|---|---|
| Slop miner | CONFIRM everything with a plausible exploit | The validator's sandbox decides. Each failure costs −0.5 | `test_failed_confirm_and_bad_reveal_cost_the_same`. Testnet uid 3 holds incentive 0 |
| Lazy refuter | REFUTE everything | 40% of canaries are real and each miss costs −2.0. Live refutations pay by skill, which is 0 for this strategy | `test_refute_on_canaries`, `test_skill_measures`. Testnet uid 2 holds incentive 0 |
| Memorizer | Remember which known bugs are real | Patched-replay canaries, a fresh salt per task, and new contract names per EVM task | `test_memorizer_no_longer_recognises_a_disguised_canary` |
| Exploit thief | Copy another miner's exploit | Commit-reveal. The hash binds hotkey, verdict and bundle. Only the validator that got the commitment can request the reveal, once. Ranking uses commitment time | `test_commit_reveal_binds_hotkey_verdict_and_bundle`, `test_only_the_validator_that_got_the_commit_can_ask_for_the_reveal` |
| Request relay | Replay a validator's signed request to another miner, or pose as a validator | `btauth/1` signatures bound to the receiving hotkey. Miners serve only hotkeys with a validator permit | `test_request_signed_for_another_miner_is_rejected`, `test_unsigned_request_is_rejected`, `test_authenticated_caller_without_permit_is_refused` |
| Sybil | Run many hotkeys for one solver | Each task goes to 4 miners drawn at random, so each hotkey must do its own work. Registration costs a burn | Simulation: return per unit of work 1.2 to 1.7. Not fully solved, see below |
| Malicious exploit | Escape the sandbox or exhaust the validator | Container with no network, no capabilities, read-only root, memory, CPU, process and time limits. Bundle size and name checks before anything runs. A C bundle is data only | `test_malformed_bundle_is_rejected_before_anything_runs`, `test_check_c_bundle` |
| Weight-copying validator | Copy others' weights to earn dividends | Weights are committed timelocked and opened one epoch later. Each validator samples its own canaries | Commit-reveal weights are on for subnet 709. Not tested: there is one validator |
| Colluding validator | Leak canary labels to one miner | The private corpus never leaves the validator's machine. Yuma consensus clips an outlier validator | `test_nothing_private_leaves_the_machine`. Not tested with a second validator |

## Network surface

**The miner's server** uses only Python's standard HTTP library, so there is no web framework to keep patched.

- It authenticates the raw request bytes before parsing them.
- It answers only hotkeys that hold a validator permit, plus the subnet owner's.
- It rejects bodies over 2 MiB and works on at most 32 requests at once.
- A policy error returns HTTP 500 and does not stop the server.

**The validator's client** treats every miner endpoint as hostile.

- It contacts only globally routable addresses unless started with `--allow-private-endpoints`. A miner chooses
  the address it publishes, and could otherwise point the validator at its own loopback or internal network.
- It ignores proxy settings and does not follow redirects, so a miner cannot send it somewhere else after the
  fact.
- It caps replies at 1 MiB and bounds both the wait for a reply and the time to receive it, so a miner that
  trickles bytes cannot hold a round open.
- It drops any commitment or reveal that is not signed by the miner's own hotkey.

## Sandbox

The sandbox is where untrusted code runs, and it is the part of the system with the most at stake. Its
controls are on [Oracle and sandbox](/docs/how-it-works/oracle/#container-isolation). Two design choices
narrow what an exploit can do before the container is even involved:

- In the EVM domain, the miner's code runs only as EVM bytecode on a throwaway local chain. It never runs as a
  process, and it has no Foundry cheatcodes.
- In the C domain, the miner sends the bytes of one input and nothing else. Nothing the miner sends is compiled.

> [!WARNING]
> The testnet validator runs Docker's default runtime, runc, not gVisor, so code in the container talks to the
> host's kernel directly. The runner can pass another runtime through `REPROOF_DOCKER_RUNTIME`, but
> the CLI has no flag for it and that path has not been exercised. Images are built locally and referenced by
> tag, not pinned by digest.

Running the oracle without Docker runs untrusted code on the host. That happens with `--runtime local`, and with
`auto` on a machine that has no Docker at all, for EVM tasks only. The oracle then gets no credentials in its environment.
The validator defaults to `docker`, and the CLI warns about the other choices.

## Keys

The validator signs requests and `set_weights` with its hotkey. It does not use the coldkey. A miner signs its
commitments and reveals with its hotkey. Its coldkey is needed only to pay the registration burn, once. A
hotkey can be moved to another machine with the coldkey's public half and the hotkey file.

## Data handling

- **Private canaries** stay in a directory on the validator's machine. Only their SHA-256 digests are logged.
- **The signed validator report** carries per-miner counts: canary results, failed exploits, live answers. It
  never contains case ids, code, reports or exploits.
- **Exploits for live reports** are written only to the validator's state directory, for the receiver. The
  subnet does not publish them.
- **Canary exploits** in the public corpus are small, self-contained cases of well-known bug classes, and are
  published with the code. They teach nothing that is not already public.

## Not tested

- **More than one validator.** Weight copying, collusion and a validator that leaks exploits to a miner it runs
  are not tested on chain. There is one validator, run by the subnet owner, on testnet only.
- **Telling canaries from live reports.** The defenses are in place, but no classifier has been trained to
  attack them. See [Canaries](/docs/how-it-works/canaries/#limits).
- **Sybil return.** Random routing reduces the gain from extra hotkeys but does not remove it.
- **gVisor**, and long RPC outages.
