"""A live report is tried with a PoC that does nothing before any miner sees it, and a restricted one
reaches only the miners the operator trusts."""
import os

import pytest

pytest.importorskip("bittensor")

import reproof.neurons.validator as vmod  # noqa: E402
from reproof import check  # noqa: E402
from reproof.intake import Intake  # noqa: E402
from reproof.sandbox.runner import RunResult  # noqa: E402
from reproof.types import Answer, Verdict  # noqa: E402
from test_live_queue import CASE, ITEM, validator  # noqa: E402,F401


@pytest.fixture
def live(validator, monkeypatch):
    """Who was asked about each live report. A slot without one goes to a canary, which is not counted here."""
    asked, real = [], validator.core.run_task

    def run_task(task, truth, clients, *a):
        if truth.kind == "live":
            asked.append([c.hotkey for c in clients])
        return real(task, truth, clients, *a)
    monkeypatch.setattr(validator.core, "run_task", run_task)
    return asked


def oracle(monkeypatch, v, **result):
    calls = []

    def verify(task, bundle):
        calls.append(bundle)
        return RunResult(**{"ok": True, "reproduced": False, "stage": "done", **result})
    monkeypatch.setattr(v.core, "verify", verify)
    return calls


def run_one(v, item=ITEM, rounds=1):
    sid = check.submit(v.dirs[0], item, "r")
    for _ in range(rounds):
        v.round()
    return sid, check.status(*v.dirs, sid)


@pytest.mark.parametrize("result, says", [
    ({"ok": False, "stage": "build_snapshot", "error": "Vault.sol:3: ParserError"}, "ParserError"),
    ({"ok": False, "stage": "deploy_setup", "error": "Setup reverted"}, "Setup reverted"),
    ({"stage": "timeout", "error": "exceeded 240s"}, "exceeded 240s"),
    ({"reproduced": True}, "already holds"),
])
def test_a_report_that_cannot_be_judged_fails_and_reaches_no_miner(validator, live, monkeypatch, result, says):
    oracle(monkeypatch, validator, **result)
    monkeypatch.setattr(vmod, "docker_available", lambda image: True)
    _, got = run_one(validator)
    assert got["status"] == "failed" and says in got["error"]
    assert live == []


def test_a_sandbox_outage_leaves_the_report_in_the_queue(validator, live, monkeypatch):
    validator.core.runtime = "docker"
    oracle(monkeypatch, validator, ok=False, stage="oracle_fault", error="no result: cannot connect to docker")
    monkeypatch.setattr(vmod, "docker_available", lambda image: False)
    _, got = run_one(validator, rounds=3)
    assert got["status"] == "queued" and live == []


def test_the_second_attempt_does_not_repeat_the_check(validator, monkeypatch):
    calls = oracle(monkeypatch, validator)
    _, got = run_one(validator, rounds=2)
    assert got["status"] == "undecided" and got["attempts"] == 2 and len(calls) == 1


def test_real_sandbox_code_that_does_not_compile_fails_with_the_compiler_message(validator, live):
    broken = {**ITEM, "snapshot": {**CASE.patched, "Extra.sol": "pragma solidity ^0.8.20;\ncontract Extra { uint x = ; }"}}
    validator.answer[0] = Answer(Verdict.REFUTE, 0.05)
    _, got = run_one(validator, broken)
    assert got["status"] == "failed" and "Extra.sol" in got["error"] and live == []


def test_real_sandbox_a_spec_with_a_getter_setup_does_not_have_fails(validator, live):
    spec = {**CASE.spec, "effects": [{"kind": "eth_drained", "of_getter": "nosuch()", "max_remaining_wei": "0"}]}
    _, got = run_one(validator, {**ITEM, "spec": spec})
    assert got["status"] == "failed" and "nosuch()" in got["error"] and live == []


# --- restricted reports

RESTRICTED = {**ITEM, "restricted": True}


def test_a_restricted_report_goes_only_to_trusted_miners_on_both_attempts(validator, live, monkeypatch):
    oracle(monkeypatch, validator)
    validator.trusted = frozenset({"M2", "M5"})
    _, got = run_one(validator, RESTRICTED, rounds=2)
    assert live == [["M2", "M5"], ["M2", "M5"]]
    assert got["status"] == "undecided" and got["restricted"] is True


def test_a_restricted_report_fails_when_the_validator_trusts_nobody(validator, live, monkeypatch):
    oracle(monkeypatch, validator)
    _, got = run_one(validator, RESTRICTED)
    assert got["status"] == "failed" and "trusted" in got["error"] and live == []


def test_a_restricted_report_waits_while_no_trusted_miner_is_serving(validator, live, monkeypatch):
    oracle(monkeypatch, validator)
    validator.trusted = frozenset({"GONE"})
    sid, got = run_one(validator, RESTRICTED)
    assert got["status"] == "queued" and live == []
    assert [os.path.basename(p) for p in Intake(validator.dirs[0]).pending()] == [sid + ".json"]


def test_a_waiting_restricted_report_does_not_hold_up_the_next_one(validator, monkeypatch):
    oracle(monkeypatch, validator)
    validator.trusted = frozenset({"GONE"})
    check.submit(validator.dirs[0], RESTRICTED, "waits")
    validator.tasks_per_round = 2
    _, got = run_one(validator, rounds=2)
    assert got["status"] == "undecided"


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_restricted_must_be_true_or_false(value):
    with pytest.raises(check.CheckError, match="restricted"):
        check.validate({**ITEM, "restricted": value})
