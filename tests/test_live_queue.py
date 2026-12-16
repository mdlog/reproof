"""How the validator treats live reports: broken ones are set aside, undecided ones get a second, longer look."""
import json
import os
import random

import pytest

pytest.importorskip("bittensor")

import reproof.neurons.validator as vmod  # noqa: E402
import reproof.net as net  # noqa: E402
from reproof import check  # noqa: E402
from reproof.corpus import load_corpus  # noqa: E402
from reproof.intake import Intake  # noqa: E402
from reproof.types import Answer, Verdict  # noqa: E402
from reproof.validator.engine import LocalClient  # noqa: E402

CASE = load_corpus()[0]
ITEM = {"domain": "evm", "snapshot": CASE.patched, "report_md": "a report", "spec": CASE.spec}


class Peer:
    def __init__(self, uid, hotkey):
        self.uid, self.hotkey, self.endpoint = uid, hotkey, f"127.0.0.1:{9000 + uid}"


class FakeChain:
    block = 1

    def __init__(self, *a, **k):
        self.members = [Peer(0, "VALIDATOR")] + [Peer(i, f"M{i}") for i in range(1, 7)]

    def peers(self, netuid):
        return self.members, "VALIDATOR"


class Wallet:
    class hotkey:
        ss58_address = "VALIDATOR"


class Policy:
    def __init__(self, answer, seen):
        self.answer, self.seen = answer, seen

    def solve(self, task):
        self.seen.append(task.deadline_s)
        return self.answer


@pytest.fixture
def validator(tmp_path, monkeypatch):
    monkeypatch.setattr(vmod, "Chain", FakeChain)
    seen, answer = [], [Answer(Verdict.ABSTAIN, 0.5)]
    monkeypatch.setattr(vmod, "HttpMinerClient", lambda hk, ep, w, uid=None: LocalClient(hk, Policy(answer[0], seen)))
    monkeypatch.setattr(vmod.ValidatorNeuron, "_maybe_set_weights", lambda self, *a: {"sent": False})
    v = vmod.ValidatorNeuron(network="local", netuid=1, wallet=Wallet(), runtime="local", canary_share=0.0,
                             tasks_per_round=1, state_dir=str(tmp_path / "state"), intake_dir=str(tmp_path / "intake"),
                             log=lambda m: None)
    v.seen, v.answer, v.dirs = seen, answer, (str(tmp_path / "intake"), str(tmp_path / "state"))
    return v


def test_a_report_the_validator_cannot_load_is_set_aside_and_the_next_one_is_judged(validator):
    intake, state = validator.dirs
    os.makedirs(intake)
    for name, text in (("a-broken-00000001", "{not json"), ("b-broken-00000002", json.dumps({"snapshot": {}}))):
        with open(os.path.join(intake, name + ".json"), "w") as fh:
            fh.write(text)
    good = check.submit(intake, ITEM, "good")
    validator.answer[0] = Answer(Verdict.REFUTE, 0.05)
    for _ in range(5):
        validator.round()                                           # used to raise every time, then stop the validator
    for sid in ("a-broken-00000001", "b-broken-00000002"):
        got = check.status(intake, state, sid)
        assert got["status"] == "failed" and got["error"]
        assert os.path.exists(os.path.join(intake, "failed", sid + ".json"))
    assert check.status(intake, state, good)["status"] in ("likely_invalid", "undecided")


def test_an_undecided_report_is_asked_again_with_more_time_and_more_miners(validator):
    intake, state = validator.dirs
    sid = check.submit(intake, ITEM, "hard")
    validator.round()
    assert check.status(intake, state, sid)["status"] == "queued"   # no verdict yet: it is going round again
    assert len(validator.seen) == 4 and set(validator.seen) == {120.0}
    del validator.seen[:]
    validator.round()
    assert len(validator.seen) == 6 and set(validator.seen) == {vmod.RETRY_DEADLINE_S}
    got = check.status(intake, state, sid)
    assert got["status"] == "undecided" and got["attempts"] == 2
    assert Intake(intake).pending() == []


def test_a_decided_report_is_asked_once(validator):
    intake, state = validator.dirs
    validator.core.ledger.state("M1")                               # skills come from canaries; make everyone skilled
    validator.core.ledger.skills = lambda: {f"M{i}": 1.0 for i in range(1, 7)}
    validator.answer[0] = Answer(Verdict.REFUTE, 0.05)
    sid = check.submit(intake, ITEM, "false")
    validator.round()
    got = check.status(intake, state, sid)
    assert got["status"] == "likely_invalid" and got["attempts"] == 1


def test_the_queue_is_first_come_first_served(tmp_path):
    names = [check.submit(str(tmp_path), ITEM, n) for n in ("zebra", "apple")]
    for i, n in enumerate(names):
        os.utime(tmp_path / f"{n}.json", (1000 + i, 1000 + i))
    assert [os.path.basename(p)[:-5] for p in Intake(str(tmp_path)).pending()] == names


def test_a_requeued_report_keeps_its_place_and_its_submission_time(tmp_path):
    sid = check.submit(str(tmp_path), ITEM, "x")
    path = tmp_path / f"{sid}.json"
    os.utime(path, (1000, 1000))
    q = Intake(str(tmp_path))
    q.requeue(str(path), attempt=2)
    assert os.path.getmtime(path) == 1000 and q.attempt(str(path)) == 2
    task, truth = q.load(str(path), random.Random(1))
    assert truth.label is None and task.report_md == "a report"


def test_an_endpoint_that_does_not_answer_costs_seconds_not_the_deadline(monkeypatch):
    """A miner behind a home router swallows packets: connecting must not take the task's whole deadline."""
    asked = []

    def connect(address, timeout=None, *a, **k):
        asked.append(timeout)
        raise TimeoutError("timed out")
    monkeypatch.setattr(net.socket, "create_connection", connect)
    monkeypatch.setattr(net.bt.http_auth, "sign", lambda *a, **k: {})
    client = net.HttpMinerClient("5X", "192.0.2.1:8091", None)
    assert client._post("/v1/commit", {}, timeout=300.0, limit=1000) is None
    assert asked == [net.CONNECT_TIMEOUT_S] and net.CONNECT_TIMEOUT_S <= 10
