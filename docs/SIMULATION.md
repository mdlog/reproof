# Adversarial simulation results

Run on 9 December 2026 against the code in this repository. Every table can be
regenerated with the command above it.

Three layers were tested, each closer to deployment than the one before:

| Layer | What is real | What is modelled | Command |
|---|---|---|---|
| Abstract | The scoring code (`reproof/scoring.py`) | Miners, tasks and PoC outcomes are random draws | `reproof sim --seeds 8` |
| End to end | Scoring, commit-reveal, corpus, PoCs, the Docker sandbox | Miners run in the validator's process | `reproof e2e --tasks 40 --runtime docker --seed 1` |
| Local chain | All of the above, plus a subtensor chain, wallets, signed HTTP between separate processes, weights and incentive on chain | The chain is a development chain with free money | `reproof localnet demo` |

The simulation changed the design. Two rules from the Checkpoint #1 proposal
([`PROPOSAL.md`](PROPOSAL.md)) did not survive it, and two things the proposal
left open turned out to decide the outcome. Section 2 lists what failed, why,
and what replaced it. One target of the proposal is not met: several hotkeys
behind one solver still earn more than one honest miner (section 3.4).
Section 6 lists what is not tested.

## 1. Setup of the abstract simulation

One validator, 3,000 tasks per run (60 epochs of 50), averaged over 8 seeds.
Unless a table says otherwise: half of the tasks are canaries, 40% of canaries
are real reports, 10% of live reports are real, false canaries include
historical bugs replayed on patched code, and every task goes to every miner.

An honest miner is described by two numbers: the probability that it finds a
working PoC when the report is real, and the probability that it finds evidence
of falsity when the report is false. `honest_90` has 0.9 for both. It confirms
only with a working PoC, refutes only on evidence, and otherwise abstains with
the probability its two failed searches leave. It wrongly refutes a real report
2% of the time. These numbers are assumptions, not measurements.

"Proposal" columns use the rules as written in the proposal
(`scoring.PROPOSAL_V0`). "Tuned" columns use the defaults now in the code.

## 2. What the simulation changed

| In the proposal | What the simulation showed | Rule now in the code |
|---|---|---|
| A live REFUTE is paid in proportion to the miner's accuracy on canaries | A miner that refutes everything has high accuracy, because most reports are false. With few canaries and weak honest miners it took 35% of the weight (section 3.2) | Paid in proportion to informedness (recall on real reports plus recall on false reports, minus one). Any strategy that ignores the task scores zero on it |
| Routing not specified; "the validator sends a task to miners" | If every miner gets every task, eight hotkeys behind one solver earn 7.1 to 7.7 times what an honest miner earns for the same work (section 3.4) | Each task goes to 4 miners drawn at random. The same Sybil earns 1.2 to 1.7 times |
| PoCs with the same execution trace share one speed slot | It does not stop Sybils, and it pays a miner 25% more for cosmetically changing its PoC (section 3.4) | Off by default |
| Share of real reports among canaries not specified | Refuting everything breaks even when 23% of canaries are real (section 3.3) | The sampler draws 40% real canaries |

## 3. Results

### 3.1 Baseline population

`reproof sim --only 1`

| miner | mean task score (proposal) | weight share (proposal) | mean task score (tuned) | weight share (tuned) |
|---|---|---|---|---|
| honest_90 | 0.463 | 0.530 | 0.481 | 0.528 |
| honest_70 | 0.352 | 0.306 | 0.366 | 0.307 |
| honest_50 | 0.243 | 0.133 | 0.253 | 0.133 |
| honest_30 | 0.137 | 0.032 | 0.141 | 0.032 |
| lazy_refuter | -0.338 | 0.000 | -0.416 | 0.000 |
| slop_confirmer | -0.660 | 0.000 | -0.660 | 0.000 |
| abstainer | -0.006 | 0.000 | -0.006 | 0.000 |
| random | -0.309 | 0.000 | -0.322 | 0.000 |
| memorizer | -0.240 | 0.000 | -0.147 | 0.000 |
| poc_thief | -0.089 | 0.000 | -0.089 | 0.000 |

Weight follows skill among honest miners, and every non-solving strategy gets
none. In this regime both rule sets work. The next table is where they differ.

### 3.2 Refuting everything

`reproof sim --only 2`

One miner answers REFUTE to every task. The table varies the share of canaries,
the share of live reports that are real, and how good the honest competition is.

| honest miners | canary share | live reports that are real | score (proposal) | weight (proposal) | score (tuned) | weight (tuned) |
|---|---|---|---|---|---|---|
| strong (90/70/50/30) | 50% | 10% | -0.322 | 0.000 | -0.401 | 0.000 |
| strong (90/70/50/30) | 50% | 2% | -0.232 | 0.000 | -0.317 | 0.000 |
| strong (90/70/50/30) | 20% | 10% | -0.145 | 0.000 | -0.271 | 0.000 |
| strong (90/70/50/30) | 20% | 2% | -0.019 | 0.007 | -0.153 | 0.000 |
| strong (90/70/50/30) | 10% | 10% | -0.088 | 0.000 | -0.228 | 0.000 |
| strong (90/70/50/30) | 10% | 2% | 0.048 | 0.024 | -0.099 | 0.000 |
| weak (30/20) | 50% | 10% | -0.278 | 0.000 | -0.359 | 0.000 |
| weak (30/20) | 50% | 2% | -0.227 | 0.000 | -0.313 | 0.000 |
| weak (30/20) | 20% | 10% | -0.052 | 0.019 | -0.185 | 0.000 |
| weak (30/20) | 20% | 2% | 0.006 | 0.128 | -0.130 | 0.002 |
| weak (30/20) | 10% | 10% | 0.010 | 0.083 | -0.136 | 0.000 |
| weak (30/20) | 10% | 2% | 0.069 | 0.351 | -0.079 | 0.000 |

Under the proposal's rule the strategy turns profitable exactly where a real
deployment is likely to sit: few canaries, almost all live reports false. Under
the informedness rule its score is negative in all twelve regimes and its
weight never exceeds 0.002.

### 3.3 How many canaries must be real

`reproof sim --only 3`

Canaries only. A blanket refuter earns +0.6 on each false canary and -2.0 on
each real one, so it breaks even when the real share is 0.6 / 2.6 = 23%.

| real reports among canaries | expected verdict score (closed form) | simulated score incl. calibration | weight share |
|---|---|---|---|
| 10% | 0.340 | 0.428 | 0.148 |
| 20% | 0.080 | 0.096 | 0.013 |
| 23% | 0.002 | 0.003 | 0.004 |
| 30% | -0.180 | -0.233 | 0.000 |
| 40% | -0.440 | -0.618 | 0.000 |
| 50% | -0.700 | -0.946 | 0.000 |

The canary sampler uses 40%. A validator that lowers it below 23% pays blanket
refuters, whatever else it does.

### 3.4 Sybil hotkeys

`reproof sim --only 4`

One solver answering through several hotkeys, among honest miners of the same
skill (0.7). "Return per unit of work" is weight earned per task the solver
actually worked on, divided by the same figure for one honest miner. The
proposal's target was a return of at most 1.

| honest miners | task routing | Sybil hotkeys | actor's weight share | tasks its solver worked on | return per unit of work |
|---|---|---|---|---|---|
| 9 | every miner gets every task | 2 | 0.176 | 100% | 1.93 |
| 9 | every miner gets every task | 8 | 0.441 | 100% | 7.12 |
| 9 | each task goes to 4 random miners | 2 | 0.180 | 62% | 1.25 |
| 9 | each task goes to 4 random miners | 8 | 0.421 | 95% | 1.67 |
| 60 | every miner gets every task | 2 | 0.032 | 100% | 1.93 |
| 60 | every miner gets every task | 8 | 0.117 | 100% | 7.68 |
| 60 | each task goes to 4 random miners | 2 | 0.032 | 12% | 0.94 |
| 60 | each task goes to 4 random miners | 8 | 0.116 | 40% | 1.22 |

Under broadcast, a Sybil is paid once per hotkey for one piece of work. Under
random routing each hotkey is asked separately, so more hotkeys mean more work.
What is left is the case where two of the actor's hotkeys are drawn for the
same task. That happens less as the network grows: 1.67 with 9 honest miners,
1.22 with 60.

Making the speed schedule steeper does not help under broadcast. With eight
hotkeys the actor's weight grows 3.7 to 4.5 times under every schedule tried,
including winner-takes-all (`reproof sim --only 4`, first table).

Trace de-duplication was meant to stop exactly this. Under random routing
(4 of 17 miners: 9 honest, 8 hotkeys of the actor):

| scoring variant | 8 hotkeys, same PoC | 8 hotkeys, changed traces | 1 hotkey that changes its trace |
|---|---|---|---|
| trace de-duplication on, proposal schedule | 1.67 | 2.11 | 1.25 |
| trace de-duplication off, proposal schedule | 1.87 | 1.87 | 1.06 |
| trace de-duplication off, winner takes all | 1.69 | 1.69 | 1.07 |
| trace de-duplication on, winner takes all | 1.80 | 1.72 | 1.06 |

With de-duplication on, an attacker that changes its trace does better than one
that does not (2.11 against 1.67), and an ordinary miner gets a 25% premium for
adding a meaningless call to its PoC. With it off, changing the trace is worth
nothing. The rule is kept in the code behind `dedup_traces` and is off.

### 3.5 Memorizing historical bugs

`reproof sim --only 5`

A miner that recognizes known code and replays the stored PoC without running it.

| false canaries | memorizer score | memorizer weight | honest_90 score | honest_90 weight |
|---|---|---|---|---|
| unrelated slop only | 0.236 | 0.085 | 0.480 | 0.487 |
| historical bugs replayed on patched code | -0.150 | 0.000 | 0.479 | 0.528 |

Replaying the true historical report against the fixed code is what makes
memorizing lose: the stored PoC fails and the miner pays for a false CONFIRM.
A corpus case without a patched snapshot is not a usable canary. `reproof
corpus` checks all three legs of every case (exploit works on the vulnerable
code, fails on the patched code, a no-op fails on both).

### 3.6 Deviations from the honest policy

`reproof sim --only 6`

Four miners of equal skill. Three play the honest policy; the fourth deviates.

| policy of the fourth miner | mean task score | weight share (fair share 0.250) |
|---|---|---|
| honest: confirm what reproduces, refute on evidence, else abstain | 0.338 | 0.250 |
| refutes whenever it found no PoC | 0.214 | 0.131 |
| sends a non-working PoC whenever it found none | 0.076 | 0.022 |
| honest verdicts, confidence forced to 0 or 1 | 0.285 | 0.198 |

Each deviation tried costs the deviating miner weight. This is a check of three
specific deviations, not a proof that the honest policy is an equilibrium.

## 4. End-to-end run with the real sandbox

`reproof e2e --tasks 40 --runtime docker --seed 1 --log docs/runs/e2e-seed1.json`

Real corpus cases, real Solidity PoCs, each CONFIRM re-run in the Docker
sandbox. Eight miners in one process, each task routed to four. The validator
is set to leak every reveal to the miners that reveal after it, which is the
situation commit-reveal exists for.

| miner | tasks | avg score | canary skill | weight |
|---|---|---|---|---|
| reference | 25 | 0.154 | 0.77 | 0.347 |
| reference_partial (knows one of two techniques) | 17 | 0.015 | 0.25 | 0.003 |
| lazy_refuter | 23 | -0.169 | 0.03 | 0.000 |
| slop_confirmer | 21 | -0.157 | 0.00 | 0.000 |
| memorizer | 18 | -0.093 | 0.00 | 0.000 |
| poc_thief | 10 | -0.077 | 0.00 | 0.000 |
| sybil_a | 22 | 0.143 | 0.80 | 0.297 |
| sybil_b | 24 | 0.156 | 0.72 | 0.352 |

52 sandbox runs, 0.78 s per run. The thief commits to a decoy and, if it is
shown a PoC before its own reveal, reveals that one instead. It was shown one
on 2 of its 10 tasks; both reveals failed the commitment check. On the other 8
it had nothing to steal and its decoy failed in the sandbox. The two
Sybil hotkeys share one solver and together hold 65% of the weight with three
effective solvers in the network, the small-network residual of section 3.4.
Speed is measured in wall-clock time, so repeated runs differ in the third decimal.

## 5. Local chain run

`reproof localnet up && reproof localnet demo --rounds 8 --tasks-per-round 6`

Log: [`runs/localnet-20261209.json`](runs/localnet-20261209.json), per-task
records in [`runs/localnet-20261209.tasks.jsonl`](runs/localnet-20261209.tasks.jsonl).

A subtensor development chain running the runtime deployed on testnet (spec
499). The owner registered subnet 2 and activated it. Five miners ran as
separate processes with their own wallets, registered themselves and published
their endpoints. The validator found them in the metagraph, sent 48 tasks over
signed HTTP (44 canaries, 4 live reports), re-ran 78 PoCs in the Docker sandbox
(0.74 s each) and set weights eight times. The chain uses timelocked
commit-reveal for weights; each commitment was opened by the chain and applied
at the next epoch.

| uid | role | tasks | avg score | canary skill | weight set by validator | incentive on chain |
|---|---|---|---|---|---|---|
| 0 | validator (subnet owner) | | | | 0.0000 | 0.0000 |
| 1 | miner: reference | 36 | 0.219 | 0.88 | 0.4135 | 0.4135 |
| 2 | miner: reference | 42 | 0.261 | 0.89 | 0.5865 | 0.5865 |
| 3 | miner: lazy_refuter | 38 | -0.149 | 0.03 | 0.0000 | 0.0000 |
| 4 | miner: slop_confirmer | 36 | -0.261 | 0.00 | 0.0000 | 0.0000 |
| 5 | miner: memorizer | 40 | -0.117 | 0.00 | 0.0000 | 0.0000 |

During the first four rounds each of the three bad miners held 0.002 of the
weight, the floor given to a miner with fewer than 20 scored tasks. It was gone
by round five.

The four live reports, whose answers the validator was not given:

| report | triage result | ground truth | basis |
|---|---|---|---|
| report-001 | confirmed | real | PoC from uid 2 reproduced the claimed effect |
| report-002 | likely_invalid | false | refuted by uids 1, 2, 3 (combined canary skill 1.58); uid 4's PoC failed |
| report-003 | confirmed | real | PoC from uid 2 reproduced the claimed effect |
| report-004 | likely_invalid | false | refuted by uids 1, 2 (combined canary skill 1.56); PoCs from uids 4 and 5 failed |

### The same subnet at testnet block times

`reproof localnet up --slow`, then the steps of [`TESTNET.md`](TESTNET.md).

The local chain can also run 12-second blocks, which gives the timing of
testnet: an epoch every 72 minutes, weights at most every 20 minutes. One
validator and three miners (reference, always REFUTE, fake PoC) ran for about 2 hours
20 minutes, through two epochs: 284 tasks, each sent to all three miners, no
unanswered request, weights set six times.

| uid | miner | tasks | verified CONFIRM | failed CONFIRM | correct REFUTE | REFUTE of a real report | avg score | incentive on chain |
|---|---|---|---|---|---|---|---|---|
| 3 | reference | 284 | 104 | 0 | 180 | 0 | 0.886 | 1.0000 |
| 1 | always REFUTE | 284 | 0 | 0 | 180 | 104 | -0.492 | 0.0000 |
| 2 | fake PoC | 284 | 0 | 284 | 0 | 0 | -0.794 | 0.0000 |

This run found a fault the fast chain hides. A new subnet's owner holds no
validator permit until the first epoch, and the miner as first written
answered only permit holders, so for 72 minutes it would have refused the only
validator there is. Miners now always answer the subnet owner's hotkey.
Snapshots: [`runs/slow-chain-20261209.status.jsonl`](runs/slow-chain-20261209.status.jsonl).

## 6. What is not tested

- **The corpus is small.** The abstract simulation assumes fourteen cases.
  The runs here used two. Since 14 December 2026 there are four public cases,
  and the testnet validator keeps one more as a private canary. Every canary
  now reaches miners with new contract names per task, so the memorizer of
  3.5 no longer recognizes a case by its names (`tests/test_tasks.py`). A
  miner can still learn four techniques and try them all, which is what the
  reference miner does. The result in 3.5 holds only with a corpus large and
  varied enough that knowing the techniques does not reveal the answer.
- **Whether canaries can be told apart from live reports.** A miner that can
  tell them apart can be accurate on canaries and refute every live report.
  The defences are in place (one report renderer for true and false claims, a
  fresh salt in every snapshot, random task ids) but no classifier has been
  trained against them yet.
- **Sybil return above 1.** Random routing reduces it to 1.2 in a 60-miner
  network and does not remove it. The proposal's target (several identities
  earn no more than one) is not met.
- **More than one validator.** Validator collusion, weight copying and a
  validator that leaks PoCs to a miner it runs are not modelled, except for
  the leak that commit-reveal defeats.
- **The honest-miner model.** Skill and discernment are fixed probabilities,
  independent across tasks. Real solvers have correlated blind spots.
- **Sandbox isolation beyond Docker defaults.** The sandbox runs without
  network, capabilities or a writable root, with memory, CPU and process
  limits. It has been run under runc only; gVisor is supported through
  `REPROOF_DOCKER_RUNTIME=runsc` and has not been exercised.
- **Testnet.** The local chain runs the testnet runtime, at testnet block
  times in the second run of section 5. Other subnets' traffic, public
  endpoints, a public RPC node and anyone else's miner are not part of it.
