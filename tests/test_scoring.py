import math

import pytest

from reproof.commit import artifact_hash, reveal_matches, seal
from reproof.scoring import PROPOSAL_V0, CanaryStats, Ledger, ScoringParams, calibration_score, score_task
from reproof.types import Answer, Reveal, Submission, TaskTruth, Verdict

P = ScoringParams()
VALID = TaskTruth("t", "valid", True, "c")
FALSE = TaskTruth("t", "slop", False, "c")
LIVE = TaskTruth("t", "live", None)


def sub(hk, verdict, p=0.5, t=0.0, **kw):
    return Submission(hotkey=hk, verdict=verdict, confidence=p, commit_time=t, **kw)


def test_verified_confirms_are_ranked_by_commit_time():
    subs = [sub("late", Verdict.CONFIRM, t=3, reproduced=True, trace_sig="b"),
            sub("first", Verdict.CONFIRM, t=1, reproduced=True, trace_sig="a"),
            sub("third", Verdict.CONFIRM, t=5, reproduced=True, trace_sig="c"),
            sub("fourth", Verdict.CONFIRM, t=6, reproduced=True, trace_sig="d")]
    s = score_task(VALID, subs, {}, P)
    assert [s[h].verdict_score for h in ("first", "late", "third", "fourth")] == [1.0, 0.6, 0.4, 0.25]


def test_duplicate_pocs_share_one_slot():
    subs = [sub(f"sybil{i}", Verdict.CONFIRM, t=1 + i, reproduced=True, trace_sig="same") for i in range(4)]
    subs.append(sub("other", Verdict.CONFIRM, t=9, reproduced=True, trace_sig="different"))
    s = score_task(VALID, subs, {}, PROPOSAL_V0)
    assert sum(s[f"sybil{i}"].verdict_score for i in range(4)) == pytest.approx(1.0)
    assert s["other"].verdict_score == 0.6
    # Default: no de-duplication, each verified PoC takes the next slot in commit order.
    s = score_task(VALID, subs, {}, P)
    assert [s[f"sybil{i}"].verdict_score for i in range(4)] == [1.0, 0.6, 0.4, 0.25]
    assert s["other"].verdict_score == 0.25


def test_failed_confirm_and_bad_reveal_cost_the_same():
    s = score_task(FALSE, [sub("a", Verdict.CONFIRM, reproduced=False),
                           sub("b", Verdict.CONFIRM, reproduced=True, reveal_ok=False)], {}, P)
    assert s["a"].verdict_score == s["b"].verdict_score == -0.5
    assert s["a"].outcome == "confirm_failed" and s["b"].outcome == "confirm_reveal_mismatch"


def test_refute_on_canaries():
    assert score_task(FALSE, [sub("a", Verdict.REFUTE)], {}, P)["a"].verdict_score == 0.6
    assert score_task(VALID, [sub("a", Verdict.REFUTE)], {}, P)["a"].verdict_score == -2.0


def test_live_refute_is_provisional_and_reversed_by_a_verified_poc():
    alone = score_task(LIVE, [sub("a", Verdict.REFUTE)], {"a": 0.8}, P)
    assert alone["a"].verdict_score == pytest.approx(0.24) and alone["a"].calibration is None
    both = score_task(LIVE, [sub("a", Verdict.REFUTE), sub("b", Verdict.CONFIRM, reproduced=True)], {"a": 0.8}, P)
    assert both["a"].verdict_score == -2.0 and both["a"].outcome == "refute_reversed"
    assert both["b"].verdict_score == 1.0


def test_oracle_outranks_a_wrong_canary_label():
    s = score_task(FALSE, [sub("finder", Verdict.CONFIRM, reproduced=True), sub("refuter", Verdict.REFUTE)], {}, P)
    assert s["finder"].verdict_score == 1.0 and s["refuter"].verdict_score == -2.0
    assert s["finder"].extra["canary_label_overturned"]


def test_oracle_fault_scores_nobody():
    s = score_task(VALID, [sub("a", Verdict.CONFIRM, reproduced=False, oracle_ok=False)], {}, P)
    assert s["a"].total == 0.0 and s["a"].outcome == "oracle_fault" and s["a"].calibration is None


def test_calibration_is_proper_inside_the_clamp():
    # For a true probability b, the expected score is maximized by reporting b.
    for b in (0.1, 0.3, 0.5, 0.8):
        def expected(p):
            return b * calibration_score(p, True, P) + (1 - b) * calibration_score(p, False, P)
        best = max((i / 100 for i in range(2, 99)), key=expected)
        assert abs(best - b) < 0.011
    assert calibration_score(0.5, True, P) == pytest.approx(0.0)
    assert calibration_score(0.0, True, P) == pytest.approx(0.2 * (1 + math.log2(1 / 64)))


def test_skill_measures():
    lazy = CanaryStats(tp=0, fn=40, tn=60, fp=0)          # refutes everything
    honest = CanaryStats(tp=35, fn=0, tn=55, fp=0)
    assert lazy.skill(PROPOSAL_V0) > 0.55                 # plain accuracy rewards it
    assert lazy.skill(P) < 0.03                           # informedness does not
    assert honest.skill(P) > 0.9
    assert CanaryStats().skill(P) == 0.0                  # no history, no skill


def test_abstain_rate_voids_the_calibration_bonus_only():
    led = Ledger(P)
    for i in range(10):
        verdict = Verdict.ABSTAIN if i < 6 else Verdict.REFUTE
        led.record(FALSE, score_task(FALSE, [sub("a", verdict, p=0.1)], {}, P))
    mean = led.close_epoch()["a"]
    assert mean == pytest.approx(4 * 0.6 / 10)            # verdict scores only


def test_weights_sharpen_and_floor_newcomers():
    led = Ledger(ScoringParams(newcomer_tasks=5, newcomer_floor=0.01, ema_alpha=1.0))
    for hk, v in (("good", 1.0), ("ok", 0.5), ("bad", -0.5)):
        st = led.state(hk)
        st.ema, st.tasks = v, 100
    led.state("new")
    w = led.weights()
    assert sum(w.values()) == pytest.approx(1.0)
    assert w["bad"] == 0.0 and w["new"] == pytest.approx(0.01)
    assert w["good"] / w["ok"] == pytest.approx(4.0)


def test_commit_reveal_binds_hotkey_verdict_and_bundle():
    bundle = {"Exploit.sol": "contract Exploit {}"}
    commit, reveal = seal("alice", "t1", Answer(Verdict.CONFIRM, 0.9, bundle))
    assert reveal_matches(commit, reveal)
    assert not reveal_matches(commit, Reveal("t1", "alice", reveal.salt, {"Exploit.sol": "contract Exploit { }"}))
    assert not reveal_matches(commit, None)
    # A thief who replays alice's commitment under its own hotkey cannot open it.
    stolen = type(commit)(**{**commit.__dict__, "hotkey": "mallory"})
    assert not reveal_matches(stolen, Reveal("t1", "mallory", reveal.salt, bundle))
    assert artifact_hash("alice", "t1", Verdict.CONFIRM, reveal.salt, bundle) != artifact_hash("alice", "t1", Verdict.REFUTE, reveal.salt, bundle)
