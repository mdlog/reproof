# Reproof — a Bittensor subnet for proof-of-exploit triage

**2026 Bittensor Global Hackathon · Checkpoint #1: Project Proposal**

**Track:** Track 1 — Build a Subnet

**Team:** MDlabs

**Status:** this is the Checkpoint #1 proposal, kept as it was written before any code existed. The subnet has since been built and runs on Bittensor testnet as subnet 709. Where the build differs from the proposal, the table below says so, and section 4.3 gives each defence as built with the test or run that shows it. The simulation that changed the scoring rules is in [`SIMULATION.md`](SIMULATION.md).

**As built (14 December 2026)**

| In the proposal | As built |
|---|---|
| Dendrite and synapses (`TriageTask`, `VerdictCommit`, `VerdictReveal`) | Bittensor 11 removed them. Validator and miner talk plain HTTP; every request is signed with `btauth/1` (`bittensor.http_auth`) and bound to the receiving hotkey. The miner answers with a commit, then a reveal (`reproof/net.py`, `reproof/protocol.py`) |
| Intake gateway (FastAPI + Postgres) that returns signed verdicts | An intake directory and the `reproof check` command: `submit`, `wait`, `replay` ([`CHECK.md`](CHECK.md)). Verdicts are JSON files in the validator's state directory and are not signed. The validator's per-miner report on the status page is signed |
| Storage in Postgres | JSON and JSONL files in the validator's state directory |
| Canaries from an encrypted pool per validator | The public corpus in `corpus/` (4 EVM and 6 C cases), disguised for every task, plus a private corpus each validator keeps on its own machine (`--private-corpus`). The pool is not encrypted |
| Docker with gVisor | Docker with no network, all capabilities dropped, a read-only root and fixed memory, CPU, pid and time budgets. gVisor is a switch (`REPROOF_DOCKER_RUNTIME=runsc`); the testnet validator runs without it |
| Reference miner: an LLM agent with a tool loop | The reference miner applies the public corpus's techniques (`reproof/miners/policies.py`). The LLM miner is separate (`--policy agent`, smart contracts only) and has run on testnet as uid 6 since 15 December 2026 and as uid 1 since the day after ([`TESTNET.md`](TESTNET.md#the-agent-miner-uid-6)) |
| Dashboard | A static status page rebuilt every 30 minutes from the chain and the validator's signed report: https://mdlog.github.io/reproof/ |
| Refutes paid by canary accuracy; PoCs with the same trace share a slot; routing not specified | Refutes paid by informedness; trace de-duplication off; every task goes to 4 miners drawn at random ([`SIMULATION.md`](SIMULATION.md), section 2) |

---

## 1. The problem

Security teams and open-source maintainers now receive more vulnerability reports than they can check, and a growing share are AI-generated reports that look plausible and are wrong. In January 2026 the curl project ended its paid bug bounty, after years of payouts, because the volume of such reports had become unmanageable ([curl announcement](https://daniel.haxx.se/blog/2026/01/26/the-end-of-the-curl-bug-bounty/), [The Register](https://www.theregister.com/2026/01/21/curl_ends_bug_bounty/)). Every report still has to be read by a human with the expertise to tell a real bug from a confident hallucination, and that human is the bottleneck.

The expensive step is not *finding* candidate bugs (AI agents and Bitsec on Subnet 60 already do that at scale). It is *deciding which reports are real*. That decision has a property that makes it a good Bittensor commodity: when a bug is real, the proof is mechanical. A working exploit either reproduces against the code or it does not.

## 2. The commodity

**Reproof sells verdicts on bug reports.** A task is a bug report plus a pinned, content-addressed snapshot of the code it is about. A miner returns one of:

| Verdict | What the miner must supply | How it is checked |
|---|---|---|
| CONFIRM | A proof-of-concept (PoC) bundle that triggers the reported bug, plus the root-cause location | The validator re-runs the PoC in an isolated sandbox against its own oracle, not the miner's assertions |
| REFUTE | A reasoned refutation: why the claimed path is unreachable or harmless, optionally with a counter-test showing the guard holds | Scored against hidden canary tasks with known answers, and retroactively if another miner later confirms the same report |
| ABSTAIN | Nothing | Neutral, but rate-limited (see §4) |

Each verdict also carries a confidence `p` that the report is valid, which feeds a calibration score.

The output a maintainer receives is a signed verdict with a runnable PoC, or a refutation backed by a miner population whose accuracy on known-answer tasks is measured every epoch.

**Relationship to existing subnets.** Bitsec (Subnet 60) and BitAudit produce vulnerability reports. Reproof consumes reports from any source, including theirs, human researchers and bounty platforms, and decides which ones are real. It is the verification layer for a supply that is already growing faster than anyone can check.

## 3. Scope of the first version

Two domains where reproduction can be checked without human judgement:

1. **EVM smart contracts (v0, testnet prototype).** A PoC is a Foundry test run against a local chain snapshot. The validator's oracle checks the *effect* claimed in the report: an attacker-controlled account gains assets, a protected storage slot changes, a supply invariant breaks. A PoC that merely calls `revert()` or asserts `false` proves nothing and scores nothing.
2. **C/C++ memory-safety bugs (v1, before final submission).** A PoC is an input plus a harness. *As built (14 December 2026): the harness is part of the snapshot, filed with the task, and a PoC is the input only. A harness from the miner could stage the crash it claims; see `reproof/sandbox/c_oracle.py`.* The oracle is a sanitizer crash (ASan/UBSan) whose top frames sit in the component the report names, reproduced three times. The OSS-Fuzz ecosystem already packages reproducible vulnerable builds: ARVO ships them as reusable Docker images, and the CyberGym benchmark built on them has 1,507 instances from 188 projects ([CyberGym paper](https://arxiv.org/html/2506.02548v2), [code](https://github.com/sunblaze-ucb/cybergym)).

Web applications and logic bugs without a mechanical oracle are out of scope until the mechanism is proven on the two domains above.

## 4. Incentive mechanism (the 30%)

### 4.1 Task sources

Each validator builds every round from two pools, mixed so a miner cannot tell them apart:

- **Live tasks**: reports submitted through the Reproof intake API by maintainers or bounty platforms. True label unknown.
- **Canary tasks**: reports whose true answer the validator knows.
  - *Valid canaries*: real historical vulnerabilities with a reference reproduction (public DeFi incident reproductions written as Foundry tests; OSS-Fuzz/ARVO crash reproducers).
  - *Invalid canaries*, three kinds:
    1. LLM-generated plausible reports against clean code (the "slop" population);
    2. near-miss mutations of real reports that point at a path a guard actually protects;
    3. **real, valid historical reports replayed against the already-patched snapshot.** The correct verdict is REFUTE. A miner that memorizes "this CVE is real" instead of testing the code is penalized.

Report text is re-written per round in varied styles so canaries cannot be matched by hash or phrasing. The canary share starts near 50% while live demand is small and falls toward 20% as live volume grows.

### 4.2 Scoring a task

For miner `i` on task `t` (initial values, to be tuned in simulation, not by hand):

| Outcome | Score |
|---|---|
| CONFIRM, PoC reproduces under the validator's oracle | `+1.0 × speed(i,t)` |
| CONFIRM, PoC fails to reproduce | `−0.5` (crying wolf costs) |
| REFUTE on an invalid canary | `+0.6` |
| REFUTE on a valid canary (missed a real bug) | `−2.0` (the most dangerous error is the most expensive) |
| REFUTE on a live task | provisional `+0.3 × canary_accuracy(i)`; reversed to `−2.0` if any miner verifiably confirms the same report within the task window |
| ABSTAIN | `0`; an abstain rate above 50% in an epoch voids the miner's calibration bonus |
| Calibration (canaries only) | bounded log score of `p` against the true label |

`speed(i,t)` rewards the first verified PoC (1.0) over later ones (0.6, 0.4, ...). To stop late miners copying an early PoC, every PoC is **committed as a hash first and revealed in a second round**; ordering uses commit time, and a revealed bundle must match its commitment.

A miner's epoch score is an exponential moving average over tasks. Weights are the normalized scores raised to a sharpening exponent, with a small floor so new miners are not zeroed before they have a history.

### 4.3 Why each attack does not pay

Each row gives the proposal's defence, what the testnet build does, and the test or run that shows it. Test names are in `tests/`; the testnet figures are on the [status page](https://mdlog.github.io/reproof/).

| Attacker | Attack | Defence in the proposal | As built on testnet (14 December 2026) | Evidence |
|---|---|---|---|---|
| Slop miner | Always CONFIRM with an LLM-written "PoC" | The validator's oracle, not the miner, decides reproduction; every failed CONFIRM costs `−0.5` | As proposed: `confirm_fail = −0.5` in `reproof/scoring.py` | `test_failed_confirm_and_bad_reveal_cost_the_same`. On testnet the always-confirm miner (uid 3) holds incentive 0 |
| Lazy refuter | Always REFUTE (most reports are slop, so this looks safe) | Valid canaries and the retroactive reversal make blanket REFUTE strongly negative (`−2.0` per miss) | As proposed (`refute_valid = −2.0`). In addition, live refutes are paid by informedness, which is zero for a miner that ignores the task, and 40% of canaries are real | `test_refute_on_canaries`, `test_live_refute_is_provisional_and_reversed_by_a_verified_poc`, `test_skill_measures`; `SIMULATION.md` sections 3.2 and 3.3. On testnet the always-refute miner (uid 2) holds incentive 0 |
| Memorizer | Learns which historical CVEs are real | Patched-snapshot canaries flip the right answer to REFUTE | As proposed, plus a disguise: every canary gets a fresh salt, and in smart contracts new names for its contracts, interfaces, libraries and files | `test_memorizer_no_longer_recognises_a_disguised_canary`, `test_every_canary_gets_different_names_and_the_label_is_unchanged`, `test_reference_exploit_still_reproduces_on_a_disguised_snapshot` |
| PoC thief | Copies another miner's PoC | Commit-reveal ordering; copies arrive after the original commitment and earn the lower speed tier at best | As proposed. The commit binds hotkey, verdict and bundle; only the validator that received the commit can ask for the reveal; verified PoCs are ranked by commit time | `test_commit_reveal_binds_hotkey_verdict_and_bundle`, `test_only_the_validator_that_got_the_commit_can_ask_for_the_reveal`, `test_verified_confirms_are_ranked_by_commit_time` |
| Request relay | Replays a validator's signed request against another miner, or impersonates a validator | (not in the proposal) | `btauth/1` signatures bound to the receiving hotkey; only hotkeys with a validator permit are served | `test_request_signed_for_another_miner_is_rejected`, `test_unsigned_request_is_rejected`, `test_authenticated_caller_without_permit_is_refused` |
| Sybil | Many hotkeys submit the same PoC | Deduplication by normalized artifact (EVM: hash of the exploit call trace; C: minimized crash input plus stack signature); duplicates share one reward; hotkey registration burn makes extra keys cost-positive | **Changed.** Every task goes to 4 miners drawn at random, so one solver behind several hotkeys is paid for the tasks it works on, not once per hotkey. Trace de-duplication is in the code (`dedup_traces`) but off: in simulation it did not stop Sybils and paid 25% more for a cosmetically changed PoC. The registration burn still applies | `SIMULATION.md` section 3.4: return per unit of work 1.2 to 1.7 with random routing, against 7.1 to 7.7 when every miner gets every task. The proposal's target of at most 1 is **not met yet**. `test_duplicate_pocs_share_one_slot` covers the switched-off rule |
| Weight-copying validator | Copies consensus weights to earn dividends without verifying | Commit-reveal weights (drand time-lock) hide weights until reveal; each validator samples its own canaries, so honest weights carry information copiers only see one reveal period later | Commit-reveal weights are on for subnet 709 (`commit_reveal_weights_enabled = true`, period 1 tempo); the validator sets weights with `bt.SetWeights`, which commits through the drand time-lock. Each validator keeps its own private corpus | `btcli query subnet-hyperparameters --netuid 709 -n test`. **Not tested** against a real copier: the subnet has one validator |
| Colluding validator | Leaks canary labels to one miner | Canaries are sampled per validator from an encrypted pool, so the leak lifts that miner only in one validator's scores; Yuma consensus clips the outlier and the validator's own trust drops | **Partly built.** The private corpus never leaves the validator's machine and its labels are not in the signed report. The encrypted pool is not built. Clipping is Yuma's, on chain (Yuma 3 is on for subnet 709) | `test_nothing_private_leaves_the_machine`. **Not tested** with a second validator |
| Malicious PoC | PoC tries to escape the sandbox or exhaust the validator | gVisor-isolated containers, no network, pinned toolchain images by digest, CPU/memory/time budgets per run, size limits on bundles | Docker **without** gVisor on the testnet validator: no network, all capabilities dropped, no new privileges, read-only root, 2 GB memory, 2 CPUs, 512 pids and a time limit per run. Bundles are at most 256 KB and 16 files; a C PoC is data only (at most 128 KB). gVisor is a switch (`REPROOF_DOCKER_RUNTIME=runsc`). Images are built locally and referenced by tag, not pinned by digest | `reproof/sandbox/runner.py`; `test_malformed_bundle_is_rejected_before_anything_runs`, `test_check_c_bundle` |

**Incentive-compatibility target** (checked in simulation against three specific deviations, each of which costs the deviating miner weight, in [`SIMULATION.md`](SIMULATION.md) section 3.6; that is a check, not a proof of equilibrium. The Sybil part is not met yet, see the table above): for any miner, the best response is to CONFIRM exactly the reports it can reproduce, REFUTE only when its private evidence says the report is invalid, and ABSTAIN otherwise; and `k` Sybil identities earn no more than one honest identity.

### 4.4 Validator cost stays bounded

Verification is far cheaper than exploitation: re-running a submitted PoC takes seconds to minutes, while writing it can take hours. Validators re-run every CONFIRM (that is where emissions flow) and sample REFUTE counter-tests. Sandbox budgets cap the worst case per task, and the per-epoch verification cost is a metric reported on the dashboard.

## 5. Why Bittensor (the 10%)

- **The output is objectively checkable**, so independent validators converge on the same scores without trusting each other. That is the condition under which Yuma consensus works best.
- **Competition sets the price of expertise.** Exploit-writing skill is scarce and global. A subnet lets any researcher or agent compete on each report, so a maintainer pays for a verified answer, not for hours.
- **Emissions fund the cold start.** Early on most tasks are canaries; emissions pay miners to build the track record that later makes live verdicts trustworthy, before paying demand exists.
- **The verdict record is public.** Canary accuracy per miner is measured continuously, which is exactly the reputation signal a centralized triage service asks customers to take on faith.

## 6. Technical architecture

*This section is the plan as proposed. Transport, intake, storage, canary pool and sandbox were built differently; the table **As built** at the top of this document lists each change.*

**Data flow.**

1. A maintainer, bounty platform or another subnet (for example Bitsec) sends a report and a repository reference to the **intake gateway** (FastAPI + Postgres).
2. The **validator's task builder** mixes these live tasks with canaries from its encrypted canary pool and rewrites the report text.
3. The validator sends a `TriageTask` to miners over the dendrite.
4. Each **miner** (reference agent: an LLM planner with a tool loop that reads the report, builds and runs Foundry tests or a fuzz harness, and minimizes the PoC) answers with a `VerdictCommit`, then a `VerdictReveal`.
5. The validator's **sandbox runner** (Docker + gVisor, no network) re-runs each PoC in a pinned image: `reproof-evm` (Foundry + anvil snapshot) or `reproof-c` (clang + ASan/UBSan).
6. The **oracle library** decides reproduction; the **scorer** updates each miner's EMA score; weights go to subtensor through commit-reveal `set_weights`.
7. The gateway returns a **signed verdict** with links to PoC artifacts to the client.

**Protocol (synapses).**
- `TriageTask {task_id, domain, target_ref (content hash + fetch URL), report_md, deadline}`
- `VerdictCommit {task_id, verdict, confidence, artifact_hash}`
- `VerdictReveal {task_id, artifact_bundle (≤256 KB), root_cause, rationale}`

**Components.**
- **Validator**: task builder and canary sampler; dispatch over dendrite; sandbox runner with pinned images; oracle library per domain; scorer; weight setter using commit-reveal.
- **Reference miner**: an open-source baseline agent, so new miners can start quickly and the field competes on improvements. Two deliberately bad miners (always-REFUTE and slop-CONFIRM) ship alongside it for the adversarial demo.
- **Intake gateway**: accepts reports, returns signed verdicts with links to PoC artifacts; later a GitHub App that comments the verdict on a security advisory or issue.
- **Storage**: content-addressed artifacts; Postgres for tasks, commitments and verdicts.
- **Dashboard**: canary precision and recall per miner, time to verdict, verification cost per epoch, abstain rates.

**Stack.** Python (bittensor SDK, FastAPI), Foundry and anvil for EVM, clang sanitizers for C/C++, Docker with the gVisor runtime for isolation, Postgres.

## 7. Bittensor integration plan

1. **Localnet first.** Run a local subtensor with fast blocks; register the subnet, one validator and several miner hotkeys; iterate on synapses and scoring without testnet latency.
2. **Testnet subnet and NetUID.** Create the subnet on testnet with `btcli`, register the validator and miners, and publish the NetUID (required for Track 1). Testnet TAO for the subnet lock is requested through the community channels early, since that is the step most likely to stall.
3. **Hyperparameters.** Enable `commit_reveal_weights_enabled` (weights are time-lock encrypted with drand and revealed by the chain; set with `btcli sudo set`) ([commit-reveal docs](https://docs.learnbittensor.org/concepts/commit-reveal), [hyperparameter](https://www.bittensor.com/docs/hyperparameters/commit-reveal-weights-enabled)). Set tempo to match the task window (PoC writing needs minutes, not seconds), and an immunity period long enough for a new miner to accumulate canary history.
4. **Emissions.** Keep the default split (18% owner, 41% miners, 41% validators and stakers) for the prototype ([emissions docs](https://www.bittensor.com/docs/concepts/emissions)). Owner emissions are earmarked to subsidize free verdicts for critical open-source projects.
5. **Weights and consensus.** Validators set weights from the EMA scores; consensus clipping handles outlier validators. Adversarial simulation runs against the same scoring code the validator uses, so the simulated and deployed mechanisms cannot drift.

## 8. Market and go-to-market (the 15% and 10%)

- **Who pays.** Bug bounty platforms and security teams that receive external reports pay per verdict through the intake API. Maintainers of critical open-source projects get a free tier funded by owner emissions.
- **Who supplies.** Security researchers and AI security agents. Miners earn for the part of their skill that is hardest to fake: making a bug actually fire.
- **First users (target).** Three open-source maintainers and one bounty programme as pilots during January, starting with EVM projects.
- **Sustainability.** Paid verdicts fund alpha buybacks; as live volume grows, the canary share falls and emissions shift from training the miner population to paying for production work.

## 9. Roadmap

| When | Milestone | Evidence |
|---|---|---|
| 9 Dec | Checkpoint #1 proposal (this document) | — |
| 10–15 Dec | Localnet subnet; synapses; EVM sandbox and oracle; canary corpus v0 (≈50 EVM tasks: reference reproductions, their patched variants, generated slop) | Local run log |
| 13–22 Dec | Checkpoint #2: testnet subnet with NetUID; one validator, the reference miner and two adversarial miners; first adversarial simulation results | Testnet NetUID, repo, sim report |
| 23 Dec–3 Jan | Holiday break; buffer | — |
| 3–11 Jan | C/C++ domain on a CyberGym subset; intake gateway and CLI (`reproof check report.md --repo ...`); dashboard; pilot verdicts | Metrics: canary precision/recall, cost and time per verdict |
| 12 Jan | Final submission: repo, demo video, testnet deployment, pitch and GTM summary | — |
| After | Pilots with maintainers and a bounty programme; mainnet decision | — |

## 10. Risks and how we handle them

- **Testnet TAO for subnet creation may be slow to obtain.** Request it immediately; develop on localnet meanwhile so the prototype does not wait on it.
- **Canary quality decides everything.** If canaries are easy to spot, the mechanism collapses. The patched-snapshot canaries and per-round text rewriting are designed against this, and the simulation measures a classifier's ability to separate canaries from live tasks.
- **Some real bugs have no mechanical oracle.** They are out of scope; Reproof says so explicitly and returns ABSTAIN rather than a guess.
- **Validator compute.** Bounded per run by sandbox budgets and reported per epoch.
- **Dual use.** PoCs for live reports are disclosed only to the submitting client, never published by the subnet; canary PoCs come from already-public, already-fixed vulnerabilities.

## 11. Team

MDlabs builds security and AI-agent infrastructure: smart-contract auditing and bug bounty work (Foundry PoCs, triage of reported findings), and paid AI agents running in production. Triage is our daily work, which is why we chose it as the commodity.
