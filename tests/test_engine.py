"""Validator-side pieces that need neither a sandbox nor a chain."""
from reproof.chain_math import weights_by_uid
from reproof.scoring import Ledger, ScoringParams
from reproof.types import TaskScore, TaskTruth, Verdict
from reproof.validator.engine import TaskRecord


def test_ledger_survives_a_restart():
    p = ScoringParams()
    a = Ledger(p)
    truth = TaskTruth("t", "valid", True, "case")
    a.record(truth, {"hk1": TaskScore("hk1", Verdict.CONFIRM, "confirm_ok", 1.0, 0.2, True),
                     "hk2": TaskScore("hk2", Verdict.REFUTE, "refute_valid", -2.0, -1.0, False)})
    a.close_epoch()
    b = Ledger(p).load_json(a.to_json())
    assert b.weights(["hk1", "hk2"]) == a.weights(["hk1", "hk2"])
    assert b.skills() == a.skills()
    assert b.state("hk1").tasks == 1


def test_unearned_weight_goes_to_the_owner_uid():
    uids = {"owner": 0, "m1": 1, "m2": 2}
    assert weights_by_uid({"m1": 0.75, "m2": 0.25}, uids, "owner") == {1: 0.75, 2: 0.25}
    assert weights_by_uid({"m1": 0.0, "m2": 0.0}, uids, "owner") == {0: 1.0}
    half = weights_by_uid({"m1": 0.5}, uids, "owner")
    assert half[1] == 0.5 and abs(half[0] - 0.5) < 1e-9
    assert weights_by_uid({"gone": 1.0}, uids, "owner") == {0: 1.0}      # a deregistered hotkey earns nothing


def _record(scores, proof=None):
    return TaskRecord("t", "live", None, None, list(scores), scores, {}, proof=proof)


def test_triage_confirmed_needs_a_proof_and_nothing_else():
    rec = _record({"a": TaskScore("a", Verdict.CONFIRM, "confirm_ok", 1.0), "b": TaskScore("b", Verdict.REFUTE, "refute_valid", -2.0)},
                  proof={"hotkey": "a", "bundle": {"Exploit.sol": "x"}, "root_cause": "rc"})
    out = rec.triage({"a": 0.0, "b": 1.0})
    assert out["status"] == "confirmed" and out["poc"] == {"Exploit.sol": "x"}


def test_triage_refutes_count_by_measured_skill():
    scores = {"a": TaskScore("a", Verdict.REFUTE, "refute_live", 0.2), "b": TaskScore("b", Verdict.REFUTE, "refute_live", 0.2),
              "c": TaskScore("c", Verdict.CONFIRM, "confirm_failed", -0.5)}
    assert _record(scores).triage({"a": 0.6, "b": 0.5})["status"] == "likely_invalid"
    assert _record(scores).triage({"a": 0.0, "b": 0.0})["status"] == "undecided"      # two blanket refuters decide nothing
    assert _record(scores).triage({"a": 0.6, "b": 0.5})["failed_pocs"] == ["c"]


def test_one_near_perfect_refuter_is_enough_and_one_mediocre_is_not():
    scores = {"a": TaskScore("a", Verdict.REFUTE, "refute_live", 0.2), "b": TaskScore("b", Verdict.REFUTE, "refute_live", 0.2)}
    assert _record(scores).triage({"a": 0.999, "b": 0.0})["status"] == "likely_invalid"   # the testnet case
    assert _record(scores).triage({"a": 0.5, "b": 0.0})["status"] == "undecided"
