"""Miner HTTP server and the validator's client for it.

Transport is plain HTTP with Bittensor's btauth/1 request signatures
(`bittensor.http_auth`): the request proves which hotkey sent it, that it was
addressed to this miner, that the body is the one that was signed, and that it
is fresh. The miner signs its replies with its hotkey.

Only the standard library is used for HTTP, so the miner has no web framework
to keep patched.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

import bittensor as bt
from bittensor.keyfiles import Keypair

from . import protocol as P
from .commit import seal
from .types import Commit, Reveal, Task

PENDING_TTL_S = 900.0        # a reveal nobody asked for is dropped after this long
MAX_PENDING = 256
MAX_CONCURRENT = 32          # validators' requests a miner works on at once; more get 503
MAX_CONNECTIONS = 256        # open connections, whoever they come from; more are closed at once
MAX_PER_ADDRESS = 16         # of those, from one address. A validator needs one at a time
CONNECT_TIMEOUT_S = 5.0      # reaching a miner; the task's deadline is for the thinking that follows


def hotkey_of(signer) -> Keypair:
    """Accepts a Wallet or a bare hotkey Keypair."""
    return signer.hotkey if hasattr(signer, "hotkey") else signer


def _sign(signer, kind: str, payload: dict) -> str:
    return "0x" + hotkey_of(signer).sign(P.signed_bytes(kind, payload)).hex()


def _signature_ok(hotkey_ss58: str, kind: str, payload: dict, signature) -> bool:
    if not isinstance(signature, str) or not signature.startswith("0x"):
        return False
    try:
        return bool(Keypair(ss58_address=hotkey_ss58).verify(P.signed_bytes(kind, payload), bytes.fromhex(signature[2:])))
    except Exception:
        return False


# --- miner side -------------------------------------------------------------

class MinerNode:
    """A policy behind the commit-reveal protocol, for one hotkey.

    `allow(hotkey)` decides which authenticated callers are served; on a subnet
    it is "holds a validator permit in the current metagraph".
    """

    def __init__(self, signer, policy, allow: Callable[[str], bool] = lambda hotkey: True, log=print):
        self.signer, self.policy, self.allow, self.log = signer, policy, allow, log
        self.hotkey = hotkey_of(signer).ss58_address
        self._pending: dict[tuple[str, str], tuple[float, Reveal]] = {}
        self._lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_CONCURRENT)
        self.served = 0

    def set_trusted(self, validator_hotkeys) -> None:
        """Tells the request verifier which senders exist and which signature scheme each one uses.

        The scheme is never taken from the request itself. This miner serves sr25519 hotkeys only.
        """
        bt.http_auth.configure_verifier(self.hotkey, trusted_sender_schemes={hk: bt.CRYPTO_SR25519 for hk in validator_hotkeys})

    def commit(self, caller: str, task: Task) -> dict:
        t0 = time.time()
        commit, reveal = seal(self.hotkey, task.task_id, self.policy.solve(task))
        with self._lock:
            now = time.time()
            for key in [k for k, (at, _) in self._pending.items() if now - at > PENDING_TTL_S]:
                del self._pending[key]
            while len(self._pending) >= MAX_PENDING:
                del self._pending[min(self._pending, key=lambda k: self._pending[k][0])]
            self._pending[(caller, task.task_id)] = (now, reveal)
            self.served += 1
        self.log(f"task {task.task_id} from {caller[:8]}: {commit.verdict.value} p={commit.confidence:.2f} "
                 f"in {time.time() - t0:.2f}s")
        wire = P.commit_to_wire(commit)
        return {"protocol": P.PROTOCOL, "commit": wire, "signature": _sign(self.signer, "commit", wire)}

    def reveal(self, caller: str, task_id: str) -> dict | None:
        """Only the validator that received the commitment can ask for its reveal, and only once."""
        with self._lock:
            entry = self._pending.pop((caller, task_id), None)
        if entry is None:
            return None
        wire = P.reveal_to_wire(entry[1])
        return {"protocol": P.PROTOCOL, "reveal": wire, "signature": _sign(self.signer, "reveal", wire)}


def _handler(node: MinerNode):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "reproof-miner"
        timeout = 30

        def log_message(self, fmt, *args):       # the node logs what matters itself
            pass

        def _reply(self, status: int, obj: dict) -> None:
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def do_GET(self):
            if self.path == P.ROUTE_HEALTH:
                return self._reply(200, {"protocol": P.PROTOCOL, "hotkey": node.hotkey, "served": node.served})
            self._reply(404, {"error": "not found"})

        def do_POST(self):
            if self.path not in (P.ROUTE_COMMIT, P.ROUTE_REVEAL):
                return self._reply(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._reply(411, {"error": "Content-Length required"})
            if not 0 < length <= P.MAX_REQUEST_BYTES:
                return self._reply(413, {"error": f"body must be 1..{P.MAX_REQUEST_BYTES} bytes"})
            raw = self.rfile.read(length)
            # Authenticate the raw bytes before anything parses them. self.path is the request target as sent.
            try:
                caller = bt.http_auth.verify(dict(self.headers.items()), raw, method="POST", path=self.path,
                                             self_hotkey_ss58=node.hotkey)
            except bt.http_auth.AuthError as e:
                return self._reply(401, {"error": str(e)})
            if not node.allow(caller.hotkey_ss58):
                return self._reply(403, {"error": "caller is not a validator on this subnet"})
            # Only now: a slot taken before this point could be held by anybody who opens a connection.
            if not node.slots.acquire(blocking=False):
                return self._reply(503, {"error": "busy"})
            try:
                self._answer(caller, raw)
            finally:
                node.slots.release()

        def _answer(self, caller, raw: bytes):
            try:
                msg = P.loads(raw, P.MAX_REQUEST_BYTES)
                if self.path == P.ROUTE_COMMIT:
                    return self._reply(200, node.commit(caller.hotkey_ss58, P.task_from_wire(msg.get("task"))))
                out = node.reveal(caller.hotkey_ss58, str(msg.get("task_id", "")))
                return self._reply(200, out) if out else self._reply(404, {"error": "no pending reveal for this task"})
            except P.ProtocolError as e:
                return self._reply(400, {"error": str(e)})
            except Exception as e:                # a policy bug must not take the server down
                node.log(f"error while serving {self.path}: {type(e).__name__}: {e}")
                return self._reply(500, {"error": "internal error"})

    return Handler


class _Server(ThreadingHTTPServer):
    """Every connection costs a thread before its sender is known, so their number is limited, and one
    address gets only a part of it."""
    daemon_threads = True

    def __init__(self, *args):
        self._open: dict[str, int] = {}
        self._open_lock = threading.Lock()
        super().__init__(*args)

    def verify_request(self, request, client_address) -> bool:
        ip = client_address[0]
        with self._open_lock:
            if sum(self._open.values()) >= MAX_CONNECTIONS or self._open.get(ip, 0) >= MAX_PER_ADDRESS:
                return False                    # socketserver closes the connection
            self._open[ip] = self._open.get(ip, 0) + 1
            return True

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            ip = client_address[0]
            with self._open_lock:
                self._open[ip] -= 1
                if not self._open[ip]:
                    del self._open[ip]


class MinerServer:
    def __init__(self, node: MinerNode, host: str = "0.0.0.0", port: int = 8091):
        self.node = node
        self.httpd = _Server((host, port), _handler(node))
        self.port = self.httpd.server_address[1]
        self._thread: threading.Thread | None = None

    def start(self) -> "MinerServer":
        self._thread = threading.Thread(target=self.httpd.serve_forever, name=f"miner-{self.port}", daemon=True)
        self._thread.start()
        return self

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# --- validator side ---------------------------------------------------------

def endpoint_is_public(endpoint: str) -> bool:
    """True for "ip:port" with a globally routable address.

    A miner chooses the address it publishes. A validator that connects to anything would let a miner
    point it at the validator's own loopback or internal network, so by default only public addresses
    are contacted.
    """
    host, _, port = endpoint.rpartition(":")
    try:
        return ipaddress.ip_address(host.strip("[]")).is_global and 0 < int(port) < 65536
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None             # a 3xx reply becomes an HTTPError


class _Connection(http.client.HTTPConnection):
    """Gives up quickly on an address that swallows packets (a miner behind a home router), and then
    allows the full request timeout for the answer."""

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), min(CONNECT_TIMEOUT_S, self.timeout))
        self.sock.settimeout(self.timeout)


class _Handler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_Connection, req)


# A miner's server is contacted directly and exactly where it said it is: no proxy from the
# environment, and no redirect that could send the validator somewhere the miner chose afterwards.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Handler(), _NoRedirect())


class HttpMinerClient:
    """The `MinerClient` the validator core drives: one miner, reached at the endpoint it published on chain."""

    def __init__(self, hotkey: str, endpoint: str, signer, *, uid: int | None = None, reveal_timeout: float = 20.0):
        self.hotkey, self.uid, self.signer = hotkey, uid, signer
        self.base = endpoint if "://" in endpoint else f"http://{endpoint}"
        self.reveal_timeout = reveal_timeout
        self.last_error = ""

    def _post(self, route: str, obj: dict, timeout: float, limit: int) -> dict | None:
        body = json.dumps(obj).encode()
        headers = bt.http_auth.sign(self.signer, method="POST", path=route, body=body, receiver_ss58=self.hotkey)
        headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + route, data=body, headers=headers, method="POST")
        # `timeout` bounds the wait for the reply to start (the miner is thinking) and, separately, the
        # time to receive it, so a miner that trickles bytes cannot hold a round open.
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                end, chunks, size = time.monotonic() + timeout, [], 0
                while size <= limit:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if time.monotonic() > end:
                        raise TimeoutError("reply took too long")
            return P.loads(b"".join(chunks), limit)
        except urllib.error.HTTPError as e:
            self.last_error = f"HTTP {e.code}: {e.read(300).decode(errors='replace')}"
        except (OSError, P.ProtocolError) as e:      # refused, timed out, reset, or a malformed reply
            self.last_error = f"{type(e).__name__}: {e}"
        return None

    def commit(self, task: Task) -> Commit | None:
        msg = self._post(P.ROUTE_COMMIT, {"protocol": P.PROTOCOL, "task": P.task_to_wire(task)},
                         timeout=task.deadline_s, limit=P.MAX_REPLY_BYTES)
        if msg is None:
            return None
        try:
            commit = P.commit_from_wire(msg.get("commit"))
        except P.ProtocolError as e:
            self.last_error = str(e)
            return None
        if commit.hotkey != self.hotkey or not _signature_ok(self.hotkey, "commit", msg["commit"], msg.get("signature")):
            self.last_error = "commit is not signed by this miner's hotkey"
            return None
        return commit

    def reveal(self, task_id: str, leaked: list[Reveal]) -> Reveal | None:
        msg = self._post(P.ROUTE_REVEAL, {"protocol": P.PROTOCOL, "task_id": task_id},
                         timeout=self.reveal_timeout, limit=P.MAX_REPLY_BYTES)
        if msg is None:
            return None
        try:
            reveal = P.reveal_from_wire(msg.get("reveal"))
        except P.ProtocolError as e:
            self.last_error = str(e)
            return None
        if reveal.hotkey != self.hotkey or not _signature_ok(self.hotkey, "reveal", msg["reveal"], msg.get("signature")):
            self.last_error = "reveal is not signed by this miner's hotkey"
            return None
        return reveal
