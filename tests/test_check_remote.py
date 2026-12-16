"""`reproof check --gateway URL`: the same commands against a hosted intake."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from reproof import check
from reproof.corpus import load_corpus
from reproof.gateway import Gateway, serve

CASE = load_corpus()[0]


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    intake, state = str(tmp_path / "intake"), str(tmp_path / "state")
    os.makedirs(os.path.join(state, "verdicts"))
    gw = Gateway(intake, state, str(tmp_path / "data"), log=lambda m: None)
    monkeypatch.setenv("REPROOF_API_KEY", gw.keys.add("client"))
    httpd = serve(gw, "127.0.0.1", 0)
    target = tmp_path / "target"
    for path, text in CASE.vulnerable.items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_text(text)
    (tmp_path / "report.md").write_text("the report")
    (tmp_path / "spec.json").write_text(json.dumps(CASE.spec))
    files = ["--snapshot", str(target), "--spec", str(tmp_path / "spec.json")]
    yield f"http://127.0.0.1:{httpd.server_address[1]}", files, str(tmp_path / "report.md"), state
    httpd.shutdown()


def verdict(state, sid, **fields):
    with open(os.path.join(state, "verdicts", "t.json"), "w") as fh:
        json.dump({"source": sid + ".json", **fields}, fh)


def test_submit_and_status_through_the_gateway(hosted, capsys, tmp_path):
    url, files, report, state = hosted
    assert check.main(["submit", "--gateway", url, *files, "--report", report]) == 0
    sid = capsys.readouterr().out.strip()
    assert check.main(["status", sid, "--gateway", url]) == 2 and "queued" in capsys.readouterr().out
    verdict(state, sid, status="confirmed", by="5Miner", root_cause="r", poc=CASE.exploit)
    assert check.main(["wait", sid, "--gateway", url, "--poll", "0.1", "--out", str(tmp_path / "poc")]) == 0
    assert "confirmed" in capsys.readouterr().out and (tmp_path / "poc" / "Exploit.sol").exists()


def test_replay_uses_the_callers_own_files_not_the_gateways(hosted, capsys, monkeypatch):
    import reproof.sandbox.runner as runner
    url, files, report, state = hosted
    check.main(["submit", "--gateway", url, *files, "--report", report])
    sid = capsys.readouterr().out.strip()
    verdict(state, sid, status="confirmed", by="5Miner", poc=CASE.exploit)
    seen = []

    def run_poc(domain, snapshot, bundle, spec, *, runtime):
        seen.append((domain, snapshot, bundle, spec))
        return runner.RunResult(ok=True, reproduced=True, stage="done", runtime=runtime)
    monkeypatch.setattr(runner, "run_poc", run_poc)
    assert check.main(["replay", sid, "--gateway", url, *files]) == 0
    assert seen == [("evm", CASE.vulnerable, CASE.exploit, CASE.spec)]
    assert check.main(["replay", sid, "--gateway", url]) == 2                # nothing of the caller's to run it on
    assert "--snapshot" in capsys.readouterr().err


def test_the_gateways_reason_reaches_the_user(hosted, capsys, monkeypatch):
    url, files, report, _ = hosted
    monkeypatch.setenv("REPROOF_API_KEY", "rpf_00000000_wrong")
    assert check.main(["submit", "--gateway", url, *files, "--report", report]) == 2
    assert "API key" in capsys.readouterr().err


def test_a_key_is_needed_and_never_taken_from_the_command_line(hosted, capsys, monkeypatch):
    monkeypatch.delenv("REPROOF_API_KEY")
    assert check.main(["status", "x-00000000", "--gateway", hosted[0]]) == 2
    assert "REPROOF_API_KEY" in capsys.readouterr().err


def test_the_key_is_not_sent_in_clear_text(hosted, capsys):
    assert check.main(["status", "x-00000000", "--gateway", "http://intake.example.org"]) == 2
    assert "https" in capsys.readouterr().err


def test_the_key_does_not_follow_a_redirect(hosted, capsys):
    got = []

    class Elsewhere(BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/stolen")
            self.end_headers()

        def log_message(self, *a):
            pass
    httpd = HTTPServer(("127.0.0.1", 0), Elsewhere)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    assert check.main(["status", "x-00000000", "--gateway", f"http://127.0.0.1:{httpd.server_address[1]}"]) == 2
    httpd.shutdown()
    assert got == ["/v1/reports/x-00000000"]


def test_either_a_gateway_or_the_validators_directories(capsys):
    with pytest.raises(SystemExit):
        check.main(["status", "x-00000000"])
    with pytest.raises(SystemExit):
        check.main(["status", "x-00000000", "--gateway", "http://127.0.0.1:1", "--intake", "a", "--state", "b"])
