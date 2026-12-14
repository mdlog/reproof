"""The validator's signed report: right counts, a signature that binds them, and nothing private inside."""
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "status"))
import validator_report as vr  # noqa: E402

A, B = "5A" + "a" * 46, "5B" + "b" * 46


def row(kind, label, results, case="secret-case-id"):
    return {"task_id": "t", "kind": kind, "case_id": case, "label": label, "asked": list(results) + ["5Z"],
            "unreachable": ["5Z"], "oracle_seconds": 1.5, "oracle_runs": 1, "uids": {A: 1, B: 2, "5Z": 9},
            "results": {hk: {"verdict": v, "outcome": o, "verdict_score": s, "trace_sig": "abc"}
                        for hk, (v, o, s) in results.items()}, "t": 100.0}


@pytest.fixture
def state(tmp_path):
    rows = [row("valid", True, {A: ("CONFIRM", "confirm_verified", 1.0), B: ("REFUTE", "refute_missed_real", -2.0)}),
            row("slop", False, {A: ("REFUTE", "refute_correct", 0.6), B: ("REFUTE", "refute_correct", 0.6)}),
            row("near_miss", False, {A: ("ABSTAIN", "abstain", 0.0), B: ("CONFIRM", "confirm_failed", -0.5)}),
            row("live", None, {A: ("CONFIRM", "confirm_verified", 1.0)}, case=None)]
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "verdicts").mkdir()
    (tmp_path / "verdicts" / "x.json").write_text(json.dumps({"status": "confirmed", "queued_at": 10, "judged_at": 70,
                                                              "poc": {"Exploit.sol": "secret poc"}}))
    return tmp_path


def test_counts_per_miner(state):
    body = vr.build(str(state), network="test", netuid=709)
    by = {m["uid"]: m for m in body["all_time"]["miners"]}
    assert by[1]["confirm_verified"] == 1 and by[1]["refute_correct"] == 1 and by[1]["abstain"] == 1
    assert by[1]["valid_recall"] == 1.0 and by[1]["live_answers"] == 1
    assert by[2]["refute_missed_real"] == 1 and by[2]["confirm_failed"] == 1 and by[2]["refute_precision"] == 0.5
    assert by[9]["unreachable"] == 4
    assert body["all_time"]["canary"] == 3 and body["all_time"]["live"] == 1
    assert body["live_verdicts"] == {"by_status": {"confirmed": 1}, "total": 1, "median_time_to_verdict_s": 60}


def test_window_keeps_only_recent_tasks(state):
    body = vr.build(str(state), network="test", netuid=709, window=2)
    assert body["window"]["tasks"] == 2 and body["all_time"]["tasks"] == 4


def test_nothing_private_leaves_the_machine(state):
    text = json.dumps(vr.build(str(state), network="test", netuid=709))
    for secret in ("secret-case-id", "secret poc", "abc", "Exploit.sol"):
        assert secret not in text


def test_signature_binds_signer_and_numbers(state):
    from bittensor.keyfiles import Keypair
    doc = vr.sign(vr.build(str(state), network="test", netuid=709), Keypair.create_from_uri("//ReportSigner"))
    assert vr.verify(doc)
    tampered = json.loads(json.dumps(doc))
    tampered["body"]["all_time"]["miners"][0]["confirm_verified"] += 1
    assert not vr.verify(tampered)
    assert not vr.verify({**doc, "signer": Keypair.create_from_uri("//Other").ss58_address})
    assert not vr.verify({"body": {}, "signer": "x", "signature": "zz"})
