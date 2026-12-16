"""The hosted intake: API keys, ownership, limits, and what reaches the validator's queue. Loopback only."""
import json
import os
import stat
import urllib.error
import urllib.request

import pytest

from reproof import check, gateway
from reproof.corpus import load_corpus

CASE = load_corpus()[0]
REPORT = {"name": "My Vault", "snapshot": CASE.vulnerable, "report_md": "Withdraw can be abused.", "spec": CASE.spec}


class Site:
    def __init__(self, tmp_path, **kw):
        self.intake, self.state, self.data = (str(tmp_path / n) for n in ("intake", "state", "data"))
        self.keys = gateway.KeyStore(os.path.join(self.data, "keys.json"))
        self.gw = gateway.Gateway(self.intake, self.state, self.data, log=lambda m: None, **kw)
        self.server = gateway.serve(self.gw, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, method, path, key=None, body=None, raw=None):
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method)
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


@pytest.fixture
def site(tmp_path):
    s = Site(tmp_path)
    yield s
    s.server.shutdown()
    s.server.server_close()


def queued(site):
    return sorted(n for n in os.listdir(site.intake) if n.endswith(".json")) if os.path.isdir(site.intake) else []


def write_verdict(site, sid, **fields):
    os.makedirs(os.path.join(site.state, "verdicts"), exist_ok=True)
    with open(os.path.join(site.state, "verdicts", sid + ".json"), "w") as fh:
        json.dump({"task_id": "t", "source": sid + ".json", **fields}, fh)


def test_a_report_goes_in_and_its_verdict_comes_back(site):
    key = site.keys.add("acme")
    code, got = site.call("POST", "/v1/reports", key, REPORT)
    assert code == 202 and got["status"] == "queued" and got["id"].startswith("my-vault-")
    assert queued(site) == [got["id"] + ".json"]
    assert site.call("GET", f"/v1/reports/{got['id']}", key)[1]["status"] == "queued"
    write_verdict(site, got["id"], status="confirmed", by="5Abc", root_cause="rc", poc={"Exploit.sol": "x"})
    code, verdict = site.call("GET", f"/v1/reports/{got['id']}", key)
    assert code == 200 and verdict["status"] == "confirmed" and verdict["poc"] == {"Exploit.sol": "x"}
    assert "source" not in verdict                                    # the validator's file names stay inside
    code, mine = site.call("GET", "/v1/reports", key)
    assert [r["id"] for r in mine["reports"]] == [got["id"]]


@pytest.mark.parametrize("key", [None, "nonsense", "rpf_00000000_" + "x" * 43])
def test_nothing_is_accepted_or_shown_without_a_valid_key(site, key):
    site.keys.add("acme")
    assert site.call("POST", "/v1/reports", key, REPORT)[0] == 401
    assert site.call("GET", "/v1/reports", key)[0] == 401
    assert queued(site) == []


def test_one_client_cannot_see_anothers_report(site):
    a, b = site.keys.add("a"), site.keys.add("b")
    sid = site.call("POST", "/v1/reports", a, REPORT)[1]["id"]
    assert site.call("GET", f"/v1/reports/{sid}", b) == site.call("GET", "/v1/reports/my-vault-00000000", b)
    assert site.call("GET", f"/v1/reports/{sid}", b)[0] == 404
    assert site.call("GET", "/v1/reports", b)[1]["reports"] == []


def test_a_revoked_key_stops_working_without_a_restart(site):
    key = site.keys.add("acme")
    assert site.call("GET", "/v1/reports", key)[0] == 200
    assert site.keys.revoke(key.split("_")[1])
    assert site.call("GET", "/v1/reports", key)[0] == 401


def test_keys_are_stored_hashed_and_private(site):
    key = site.keys.add("acme")
    path = os.path.join(site.data, "keys.json")
    with open(path) as fh:
        assert key.split("_", 2)[2] not in fh.read()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_ownership_survives_a_restart(site, tmp_path):
    key = site.keys.add("acme")
    sid = site.call("POST", "/v1/reports", key, REPORT)[1]["id"]
    again = Site(tmp_path)
    try:
        assert again.call("GET", f"/v1/reports/{sid}", key)[0] == 200
    finally:
        again.server.shutdown()
        again.server.server_close()


def test_a_key_has_a_daily_limit(site):
    key = site.keys.add("small", daily_limit=2)
    assert [site.call("POST", "/v1/reports", key, REPORT)[0] for _ in range(3)] == [202, 202, 429]
    assert site.call("POST", "/v1/reports", site.keys.add("other"), REPORT)[0] == 202


def test_a_full_queue_says_so(tmp_path):
    s = Site(tmp_path, max_queue=1)
    try:
        key = s.keys.add("acme")
        assert [s.call("POST", "/v1/reports", key, REPORT)[0] for _ in range(2)] == [202, 503]
    finally:
        s.server.shutdown()
        s.server.server_close()


@pytest.mark.parametrize("change, why", [
    ({"snapshot": {}}, "empty"),
    ({"snapshot": {"Vault.sol": "contract V {}"}}, "Setup.sol"),
    ({"snapshot": dict(CASE.vulnerable, **{"../../etc/evil.sol": "x"})}, "path"),
    ({"snapshot": dict(CASE.vulnerable, **{"/abs.sol": "x"})}, "path"),
    ({"snapshot": dict(CASE.vulnerable, **{"Exploit.sol": "x"})}, "Exploit.sol"),
    ({"snapshot": dict(CASE.vulnerable, **{"A.sol": 7})}, "text"),
    ({"snapshot": ["Setup.sol"]}, "snapshot"),
    ({"report_md": " "}, "report"),
    ({"report_md": 5}, "report"),
    ({"spec": {"effects": []}}, "effects"),
    ({"spec": {"effects": ["eth_profit"]}}, "effect"),
    ({"spec": {"effects": [{"kind": "made_up"}]}}, "made_up"),
    ({"spec": "eth_profit"}, "spec"),
    ({"domain": "c"}, "domain"),
])
def test_what_the_validator_could_not_run_is_refused_at_the_door(site, change, why):
    key = site.keys.add("acme")
    code, got = site.call("POST", "/v1/reports", key, {**REPORT, **change})
    assert code == 400 and why in got["error"], got
    assert queued(site) == []


def test_malformed_and_oversized_bodies_are_refused(site):
    key = site.keys.add("acme")
    assert site.call("POST", "/v1/reports", key, raw=b"not json")[0] == 400
    assert site.call("POST", "/v1/reports", key, raw=b"[1]")[0] == 400
    big = dict(CASE.vulnerable, **{"Big.sol": "x" * (gateway.MAX_BODY_BYTES + 1)})
    assert site.call("POST", "/v1/reports", key, {**REPORT, "snapshot": big})[0] == 413


def test_a_client_cannot_set_the_queues_internal_fields(site):
    key = site.keys.add("acme")
    sid = site.call("POST", "/v1/reports", key, {**REPORT, "attempt": 9, "label": True})[1]["id"]
    with open(os.path.join(site.intake, sid + ".json")) as fh:
        assert set(json.load(fh)) == {"domain", "snapshot", "report_md", "spec"}


def test_a_snapshot_a_miner_would_refuse_by_size_is_refused_at_submit():
    """Escaping makes the JSON larger than the files: the wire limit is what counts."""
    files = dict(CASE.vulnerable, **{"Quotes.sol": "\n" * 1_200_000})
    with pytest.raises(check.CheckError, match="message"):
        check.validate({**REPORT, "snapshot": files})


def test_the_form_is_served_with_a_strict_policy(site):
    with urllib.request.urlopen(site.url + "/", timeout=10) as r:
        page, policy = r.read().decode(), r.headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "nonce-" in policy and "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]
    assert "<form" in page and "__NONCE__" not in page
    assert site.call("GET", "/health")[1]["ok"] is True
    assert site.call("GET", "/nope")[0] == 404


def test_the_key_commands(tmp_path, capsys):
    data = str(tmp_path / "d")
    assert gateway.main(["key", "add", "acme", "--data", data]) == 0
    key = capsys.readouterr().out.strip().splitlines()[-1]
    assert gateway.KeyStore(os.path.join(data, "keys.json")).find(key)["name"] == "acme"
    assert gateway.main(["key", "list", "--data", data]) == 0
    listing = capsys.readouterr().out
    assert "acme" in listing and key not in listing
    assert gateway.main(["key", "revoke", key.split("_")[1], "--data", data]) == 0
    assert gateway.main(["key", "revoke", "ffffffff", "--data", data]) == 1


def test_restricted_reports_are_taken_only_where_the_validator_has_trusted_miners(tmp_path):
    dirs = [str(tmp_path / d) for d in ("intake", "state", "data")]
    body = {**REPORT, "restricted": True}
    closed = gateway.Gateway(*dirs, log=lambda m: None)
    key = closed.authenticate("Bearer " + closed.keys.add("client"))
    with pytest.raises(gateway.Refused, match="restricted"):
        closed.submit(key, body)
    sid = gateway.Gateway(*dirs, restricted=True, log=lambda m: None).submit(key, body)["id"]
    with open(os.path.join(dirs[0], sid + ".json")) as fh:
        assert json.load(fh)["restricted"] is True


def test_slow_callers_without_a_key_do_not_keep_clients_out(site):
    import socket
    key, port = site.keys.add("client"), site.server.server_address[1]
    slow = []
    try:
        for _ in range(gateway.MAX_CONCURRENT + 4):                 # each promises a body and never sends it
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            s.sendall(b"POST /v1/reports HTTP/1.1\r\nHost: x\r\nContent-Length: 100000\r\n\r\n")
            slow.append(s)
        import time
        time.sleep(0.5)
        assert site.call("GET", "/v1/reports", key)[0] == 200
    finally:
        for s in slow:
            s.close()
