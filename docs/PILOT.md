# Pilot: reports sent to the live subnet

## What was run (14 December 2026)

Six reports went to the subnet 709 validator on testnet through `reproof check submit` ([CHECK.md](CHECK.md)), the way a bounty program would send them. The validator did not know which reports were true. Miners could not tell them apart from canaries.

The reports were built from the public corpus. The reference miner's library already knows these bug classes, so this pilot measures the **delivery path**:
- does a report get in;
- does it come back with a verdict;
- how long that takes;
- can the receiver check the result without trusting the validator.

It does **not** measure how well the subnet handles code nobody has seen; see "Not measured yet" below.

Record: [`runs/check-pilot-20261214.json`](runs/check-pilot-20261214.json).

| submission | code | truth | verdict | time to verdict | miner answers |
|---|---|---|---|---|---|
| open-receipt-mint | vulnerable | real | **confirmed**, PoC attached | 38 s | 2 confirm, 1 refute |
| unprotected-initialize | vulnerable | real | **confirmed**, PoC attached | 70 s | 2 confirm, 1 refute |
| unchecked-transfer-return | patched | false | undecided (old rule) | 68 s | 1 confirm, 2 refute |
| reentrancy-vault | patched | false | undecided (old rule) | 45 s | 1 confirm, 2 refute |
| unchecked-transfer-return | patched | false | **likely_invalid** (new rule) | 19 s | 1 confirm, 2 refute |
| reentrancy-vault | patched | false | **likely_invalid** (new rule) | 14 s | 1 confirm, 2 refute |

Each report went to the three registered miners:
- uid 1: the reference miner.
- uid 2: always refutes.
- uid 3: always confirms, with a fake PoC.

On both real reports, uid 1's PoC reproduced in the validator's sandbox. `reproof check replay` then ran the same PoC again on the submitter's machine, and it reproduced there too (0.3 s and 0.2 s). On the false reports, uid 3's fake PoCs failed in the sandbox and were listed as failed.

## What the pilot found

**The first two false reports came back `undecided`, not `likely_invalid`.** A REFUTE counts with the refuting miner's skill. Skill is informedness on canaries: true-positive rate plus true-negative rate, minus one. A blanket refuter scores 0 on it.

- uid 1 had 0.999 after about 13,000 canaries, because it missed four of about 5,240 real ones.
- uid 2 had 0.

The rule asked for a total skill of at least 1.0. That is the maximum a single miner can reach, so one honest miner could never meet it. The quorum is now 0.9: one miner with a near-perfect record, or several good ones, is enough. The fix is commit `Triage: one refuter with a near-perfect canary record is enough for likely_invalid`, with a test in `tests/test_engine.py`. The same two reports, sent again after the change, came back `likely_invalid`.

The localnet demo in the README did not hit this, because it ran two reference miners whose skills added up past 1.0.

## Time and cost

- **Time to verdict** was 14 s to 70 s. Most of it is waiting for the validator to pick the report: it takes a live report into about one task in four.
- **Sandbox time** was under 2 s per report. Only PoCs attached to a CONFIRM are run.
- **Miner cost** for the reference miner is its own sandbox runs, about 1 s each. It calls no model.

## Not measured yet

**Reports on code nobody has seen.** That is the case that matters for a bounty program. The plan was 8 new targets modelled on public incidents, unknown to the reference library:
- Nomad's zero root;
- Multichain's phantom permit;
- an arbitrary-call router;
- Platypus's emergency withdraw;
- Popsicle's reward debt;
- Uranium's k-constant;
- a double-entry token;
- a caller-supplied verifier.

These targets have not been written yet. The case format and the three-way check they must pass are in [VALIDATING.md](VALIDATING.md#private-canaries).

Until they exist, nothing here shows how the subnet handles such code. The reference miner would abstain on it. `--policy agent` is built for it. It has run on testnet as uid 6 since 15 December 2026 ([TESTNET.md](TESTNET.md#the-agent-miner-uid-6)), but not on targets like these.
