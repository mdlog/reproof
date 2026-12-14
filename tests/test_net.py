"""The signed HTTP layer, without a chain: a real server on loopback, real hotkey signatures."""
import json
import urllib.error
import urllib.request

import pytest

bt = pytest.importorskip("bittensor")
from bittensor.keyfiles import Keypair  # noqa: E402

from reproof import protocol as P  # noqa: E402
from reproof.commit import reveal_matches  # noqa: E402
from reproof.net import HttpMinerClient, MinerNode, MinerServer, endpoint_is_public  # noqa: E402
from reproof.types import Answer, Task, Verdict, snapshot_hash  # noqa: E402


class FixedPolicy:
    def __init__(self, answer):
        self.answer = answer

    def solve(self, task):
        return self.answer


def make_task(tid="t1"):
    snap = {"Setup.sol": "contract Setup {}"}
    return Task(task_id=tid, domain="evm", snapshot=snap, snapshot_hash=snapshot_hash(snap), report_md="r", spec={"effects": []})


@pytest.fixture
def net():
    validator, miner, stranger = (Keypair.create_from_uri(u) for u in ("//TestValidator", "//TestMiner", "//TestStranger"))
    node = MinerNode(miner, FixedPolicy(Answer(Verdict.CONFIRM, 0.9, {"Exploit.sol": "contract Exploit {}"}, "rc", "why")),
                     allow=lambda hk: hk == validator.ss58_address, log=lambda m: None)
    node.set_trusted([validator.ss58_address, stranger.ss58_address])
    server = MinerServer(node, "127.0.0.1", 0).start()
    yield {"validator": validator, "miner": miner, "stranger": stranger, "node": node,
           "endpoint": f"127.0.0.1:{server.port}"}
    server.stop()
    bt.http_auth.clear_verifier(miner.ss58_address)


def test_commit_then_reveal_round_trip(net):
    client = HttpMinerClient(net["miner"].ss58_address, net["endpoint"], net["validator"])
    task = make_task()
    commit = client.commit(task)
    assert commit is not None, client.last_error
    assert commit.verdict is Verdict.CONFIRM and commit.hotkey == net["miner"].ss58_address
    reveal = client.reveal(task.task_id, [])
    assert reveal is not None and reveal.bundle == {"Exploit.sol": "contract Exploit {}"}
    assert reveal_matches(commit, reveal)
    assert client.reveal(task.task_id, []) is None          # a reveal is handed out once


def test_unsigned_request_is_rejected(net):
    body = json.dumps({"protocol": P.PROTOCOL, "task": P.task_to_wire(make_task())}).encode()
    req = urllib.request.Request(f"http://{net['endpoint']}{P.ROUTE_COMMIT}", data=body, method="POST")
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(req, timeout=5)
    assert err.value.code == 401


def test_authenticated_caller_without_permit_is_refused(net):
    client = HttpMinerClient(net["miner"].ss58_address, net["endpoint"], net["stranger"])
    assert client.commit(make_task()) is None
    assert client.last_error.startswith("HTTP 403")


def test_unknown_sender_is_not_authenticated(net):
    outsider = Keypair.create_from_uri("//TestOutsider")     # not in the verifier's table at all
    client = HttpMinerClient(net["miner"].ss58_address, net["endpoint"], outsider)
    assert client.commit(make_task()) is None
    assert client.last_error.startswith("HTTP 401")


def test_request_signed_for_another_miner_is_rejected(net):
    other = Keypair.create_from_uri("//TestOtherMiner")
    client = HttpMinerClient(other.ss58_address, net["endpoint"], net["validator"])   # signed for `other`, sent here
    assert client.commit(make_task()) is None
    assert client.last_error.startswith("HTTP 401")


def test_only_the_validator_that_got_the_commit_can_ask_for_the_reveal(net):
    task = make_task("t2")
    assert HttpMinerClient(net["miner"].ss58_address, net["endpoint"], net["validator"]).commit(task) is not None
    net["node"].allow = lambda hk: True
    thief = HttpMinerClient(net["miner"].ss58_address, net["endpoint"], net["stranger"])
    assert thief.reveal("t2", []) is None and thief.last_error.startswith("HTTP 404")


def test_tampered_snapshot_is_refused(net):
    client = HttpMinerClient(net["miner"].ss58_address, net["endpoint"], net["validator"])
    task = make_task("t3")
    bad = Task(task.task_id, task.domain, {"Setup.sol": "contract Setup { uint x; }"}, task.snapshot_hash, "r", {})
    assert client.commit(bad) is None
    assert client.last_error.startswith("HTTP 400")


def test_reply_signed_by_the_wrong_key_is_dropped(net, monkeypatch):
    # A server that answers for a hotkey it does not hold (the endpoint on chain points at someone else).
    import reproof.net as netmod
    impostor = Keypair.create_from_uri("//TestImpostor")
    monkeypatch.setattr(netmod, "_sign", lambda signer, kind, payload: "0x" + impostor.sign(P.signed_bytes(kind, payload)).hex())
    client = HttpMinerClient(net["miner"].ss58_address, net["endpoint"], net["validator"])
    assert client.commit(make_task("t4")) is None
    assert "not signed" in client.last_error


def test_wire_rejects_out_of_range_confidence():
    with pytest.raises(P.ProtocolError):
        P.commit_from_wire({"task_id": "t", "hotkey": "h", "verdict": "CONFIRM", "confidence": float("nan"), "artifact_hash": "x"})
    with pytest.raises(P.ProtocolError):
        P.commit_from_wire({"task_id": "t", "hotkey": "h", "verdict": "MAYBE", "confidence": 0.5, "artifact_hash": "x"})


def test_only_public_addresses_count_as_public():
    assert endpoint_is_public("8.8.8.8:8091")
    for endpoint in ("127.0.0.2:8091", "10.0.0.5:8091", "192.168.1.7:8091", "172.20.10.11:8101", "169.254.169.254:80",
                     "0.0.0.0:8091", "[::1]:8091", "example.com:8091", "8.8.8.8:0", "8.8.8.8"):
        assert not endpoint_is_public(endpoint), endpoint


def test_validator_does_not_follow_redirects():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    hits = []

    class Redirector(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/internal")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    server = HTTPServer(("127.0.0.1", 0), Redirector)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        miner, validator = Keypair.create_from_uri("//TestMiner"), Keypair.create_from_uri("//TestValidator")
        client = HttpMinerClient(miner.ss58_address, f"127.0.0.1:{server.server_address[1]}", validator)
        assert client.commit(make_task("t5")) is None
        assert client.last_error.startswith("HTTP 302") and hits == []
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("network, ip, warned", [
    ("test", "192.168.1.5", True),     # behind a home router
    ("test", "10.0.0.2", True),        # a cloud VM's private interface
    ("test", "8.8.8.8", False),
    ("local", "127.0.0.2", False),     # a local chain: the validator contacts private addresses anyway
])
def test_miner_warns_before_registering_when_its_address_is_private(monkeypatch, network, ip, warned):
    from reproof.neurons import miner

    class Stop(Exception):
        pass

    def no_chain(*args, **kwargs):     # stop where the miner would connect to the chain and pay to register
        raise Stop

    monkeypatch.setattr(miner, "Chain", no_chain)
    logs = []
    with pytest.raises(Stop):
        miner.run(network=network, netuid=1, wallet=None, host="0.0.0.0", port=8091, external_ip=ip,
                  policy="reference", runtime="local", min_validator_stake=0.0, refresh_s=60.0,
                  register=True, log=logs.append)
    assert any(line.startswith("warning:") for line in logs) == warned
