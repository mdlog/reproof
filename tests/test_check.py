"""`reproof check`: a report goes into the intake, a validator round judges it, the owner reads and replays it."""
import json
import random

import pytest

from reproof import check
from reproof.corpus import load_corpus
from reproof.tasks import render_report

CASE = load_corpus()[0]


def item(snapshot, claim="valid"):
    return {"domain": "evm", "snapshot": snapshot, "report_md": render_report(CASE.reports[claim], random.Random(1)),
            "spec": CASE.spec}


def test_submit_refuses_what_a_validator_could_not_run(tmp_path):
    for bad, why in (({**item(CASE.vulnerable), "spec": {"effects": []}}, "no effects"),
                     ({**item({"Vault.sol": "contract V {}"})}, "Setup.sol"),
                     ({**item(CASE.vulnerable), "report_md": " "}, "report is empty")):
        with pytest.raises(check.CheckError, match=why):
            check.submit(str(tmp_path), bad)
    assert list(tmp_path.iterdir()) == []


def test_status_follows_the_file_through_the_validator(tmp_path):
    intake, state = tmp_path / "intake", tmp_path / "state"
    sid = check.submit(str(intake), item(CASE.vulnerable), "My Vault!")
    assert sid.startswith("my-vault-") and check.status(str(intake), str(state), sid)["status"] == "queued"
    (intake / "done").mkdir()
    (intake / f"{sid}.json").rename(intake / "done" / f"{sid}.json")
    assert check.status(str(intake), str(state), sid)["status"].startswith("judged")
    (state / "verdicts").mkdir(parents=True)
    v = {"task_id": "t", "source": f"{sid}.json", "status": "confirmed", "by": "5Abc" * 8, "root_cause": "rc",
         "poc": {"Exploit.sol": "contract Exploit {}", "../escape.sol": "x"}, "queued_at": 10.0, "judged_at": 70.0,
         "miners_asked": 3, "answers": {"CONFIRM": 1, "REFUTE": 1, "ABSTAIN": 1}}
    (state / "verdicts" / "t.json").write_text(json.dumps(v))
    got = check.status(str(intake), str(state), sid)
    assert got["status"] == "confirmed"
    text = check.describe(sid, got)
    assert "time to verdict  60 s" in text and "1 confirm, 1 refute, 1 abstain" in text
    written = check.write_poc(got, str(tmp_path / "poc"))
    assert [p.rsplit("/", 1)[-1] for p in written] == ["Exploit.sol"]       # nothing lands outside --out
    assert not (tmp_path / "escape.sol").exists()


def test_read_snapshot_takes_only_source_files(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "Setup.sol").write_text("contract Setup {}")
    (tmp_path / "sub" / "Pool.sol").write_text("contract Pool {}")
    (tmp_path / "notes.md").write_text("x")
    (tmp_path / ".hidden.sol").write_text("x")
    assert check.read_snapshot(str(tmp_path)) == {"Setup.sol": "contract Setup {}", "sub/Pool.sol": "contract Pool {}"}


class FixedPolicy:
    def __init__(self, answer):
        self.answer = answer

    def solve(self, task):
        return self.answer


@pytest.mark.docker
def test_a_live_report_through_one_validator_round(tmp_path, monkeypatch):
    bt = pytest.importorskip("bittensor")
    from bittensor.keyfiles import Keypair

    from reproof.chain import Peer
    from reproof.net import MinerNode, MinerServer
    from reproof.neurons import validator as vmod
    from reproof.types import Answer, Verdict

    vkey, mkey = Keypair.create_from_uri("//CheckValidator"), Keypair.create_from_uri("//CheckMiner")
    node = MinerNode(mkey, FixedPolicy(Answer(Verdict.CONFIRM, 0.95, dict(CASE.exploit), "Vault.withdraw", "why")),
                     allow=lambda hk: hk == vkey.ss58_address, log=lambda m: None)
    node.set_trusted([vkey.ss58_address])
    server = MinerServer(node, "127.0.0.1", 0).start()

    class FakeChain:
        block = 1000

        def __init__(self, *a, **kw):
            pass

        def peers(self, netuid):
            mk = lambda uid, hk, ep: Peer(uid=uid, hotkey=hk, endpoint=ep, validator_permit=uid == 0, stake=1.0,
                                          incentive=0.0, dividends=0.0, last_update=990)
            return [mk(0, vkey.ss58_address, None), mk(1, mkey.ss58_address, f"127.0.0.1:{server.port}")], vkey.ss58_address

        def hyperparameters(self, netuid):
            return {"weights_rate_limit": 100}

    monkeypatch.setattr(vmod, "Chain", FakeChain)
    intake, state = tmp_path / "intake", tmp_path / "state"
    sid = check.submit(str(intake), item(CASE.vulnerable))
    try:
        v = vmod.ValidatorNeuron(network="local", netuid=1, wallet=type("W", (), {"hotkey": vkey, "coldkey": vkey, "coldkeypub": vkey})(), runtime="docker",
                                 tasks_per_round=1, canary_share=0.0, state_dir=str(state), intake_dir=str(intake),
                                 log=lambda m: None)
        summary = v.round()
    finally:
        server.stop()
        bt.http_auth.clear_verifier(mkey.ss58_address)
    assert summary["tasks"][0]["kind"] == "live"
    got = check.status(str(intake), str(state), sid)
    assert got["status"] == "confirmed" and got["by"] == mkey.ss58_address
    assert got["answers"]["CONFIRM"] == 1 and got["miners_asked"] == 1 and got["judged_at"] >= got["queued_at"]
    assert check.main(["replay", sid, "--intake", str(intake), "--state", str(state)]) == 0
