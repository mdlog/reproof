"""The hosted intake: an HTTP front door to a validator's queue, so a program needs no account on its machine.

    reproof gateway key add NAME --data DIR          prints a new API key once
    reproof gateway serve --intake DIR --state DIR --data DIR [--port 8090]

    POST /v1/reports          {"name", "domain", "snapshot", "report_md", "spec"}  ->  202 {"id", "status"}
    GET  /v1/reports          the caller's own submissions
    GET  /v1/reports/ID       the verdict; a confirmed one carries its PoC
    GET  /                    a web form for the same three calls
    GET  /health

Every /v1 call needs `Authorization: Bearer <key>`. Keys are stored as hashes, a revoked key stops at once,
and a client sees only what its own key submitted. The gateway writes files into the intake directory and
reads verdicts; it never runs submitted code and holds no wallet. It speaks plain HTTP and listens on
loopback by default: put a TLS proxy in front of it (docs/GATEWAY.md).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import check
from . import protocol as P

MAX_BODY_BYTES = P.MAX_REQUEST_BYTES
MAX_CONCURRENT = 16
DRAIN_BYTES, DRAIN_S = 4 * MAX_BODY_BYTES, 10.0        # how much of a refused body is read and thrown away
DAY_S = 86400.0
FIELDS = ("domain", "snapshot", "report_md", "spec", "restricted")    # all a client decides; nothing else is queued
HIDDEN = ("source",)                                          # verdict fields that stay on this machine
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "submit.html")
_REPORT_PATH = re.compile(r"/v1/reports/([a-z0-9-]{1,60})")


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _write_private(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        fh.write(text)
    os.replace(tmp, path)


class KeyStore:
    """API keys `rpf_<id>_<secret>`; the file holds a SHA-256 of each secret. Read on every call, so adding
    or revoking a key needs no restart."""

    def __init__(self, path: str):
        self.path = path

    def load(self) -> dict[str, dict]:
        if not os.path.exists(self.path):
            return {}
        with open(self.path) as fh:
            return json.load(fh)

    def add(self, name: str, daily_limit: int = 50) -> str:
        keys, kid, secret = self.load(), secrets.token_hex(4), secrets.token_urlsafe(32)
        keys[kid] = {"name": name, "sha256": hashlib.sha256(secret.encode()).hexdigest(),
                     "daily_limit": daily_limit, "created": round(time.time()), "revoked": False}
        _write_private(self.path, json.dumps(keys, indent=1))
        return f"rpf_{kid}_{secret}"

    def revoke(self, kid: str) -> bool:
        keys = self.load()
        if kid not in keys:
            return False
        keys[kid]["revoked"] = True
        _write_private(self.path, json.dumps(keys, indent=1))
        return True

    def find(self, token: str) -> dict | None:
        parts = token.split("_", 2)
        if len(parts) != 3 or parts[0] != "rpf":
            return None
        row = self.load().get(parts[1])
        digest = hashlib.sha256(parts[2].encode()).hexdigest()
        if row is None or row["revoked"] or not hmac.compare_digest(digest, row["sha256"]):
            return None
        return {"id": parts[1], **row}


class Gateway:
    """What the HTTP handler calls. Holds who submitted what; everything else lives in the validator's files."""

    def __init__(self, intake: str, state: str, data: str, *, domains: tuple[str, ...] = ("evm",),
                 max_queue: int = 100, restricted: bool = False, log=print):
        self.restricted = restricted                   # the validator has trusted miners for such reports
        self.intake, self.state, self.domains, self.max_queue, self.log = intake, state, domains, max_queue, log
        self.keys = KeyStore(os.path.join(data, "keys.json"))
        self.ledger = os.path.join(data, "submissions.jsonl")
        self.owner: dict[str, dict] = {}
        self._lock = threading.Lock()
        os.makedirs(data, mode=0o700, exist_ok=True)
        if os.path.exists(self.ledger):
            with open(self.ledger) as fh:
                for line in fh:
                    if line.strip():
                        row = json.loads(line)
                        self.owner[row["id"]] = row

    def authenticate(self, header: str | None) -> dict:
        scheme, _, token = (header or "").partition(" ")
        key = self.keys.find(token.strip()) if scheme.lower() == "bearer" else None
        if key is None:
            raise Refused(401, "a valid API key is required: Authorization: Bearer rpf_...")
        return key

    def submit(self, key: dict, body: dict) -> dict:
        item = {f: body[f] for f in FIELDS if f in body}
        item.setdefault("domain", "evm")
        if item["domain"] not in self.domains:
            raise Refused(400, f"this intake takes the domain {' or '.join(self.domains)}, not {str(item['domain'])[:20]!r}")
        try:
            check.validate(item)
        except check.CheckError as e:
            raise Refused(400, str(e)) from None
        if item.get("restricted") and not self.restricted:
            raise Refused(400, "this intake takes no restricted reports: its validator has no trusted miners")
        name = body.get("name") if isinstance(body.get("name"), str) else "report"
        with self._lock:                        # the limits and the write are one step
            now = time.time()
            recent = sum(r["key"] == key["id"] and now - r["at"] < DAY_S for r in self.owner.values())
            if recent >= key["daily_limit"]:
                raise Refused(429, f"this key has used its {key['daily_limit']} reports for the last 24 hours")
            waiting = [n for n in os.listdir(self.intake) if n.endswith(".json")] if os.path.isdir(self.intake) else []
            if len(waiting) >= self.max_queue:
                raise Refused(503, "the queue is full; try again later")
            sid = check.submit(self.intake, item, name)
            row = {"id": sid, "key": key["id"], "at": round(now, 1)}
            with os.fdopen(os.open(self.ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a") as fh:
                fh.write(json.dumps(row) + "\n")
            self.owner[sid] = row
        self.log(f"gateway: {sid} queued by {key['name']} ({key['id']})")
        return {"id": sid, "status": "queued"}

    def report(self, key: dict, sid: str) -> dict:
        row = self.owner.get(sid)
        if row is None or row["key"] != key["id"]:             # the same answer for "not yours" and "no such id"
            raise Refused(404, "no such report")
        verdict = check.status(self.intake, self.state, sid)
        return {"id": sid, "submitted_at": row["at"], **{k: v for k, v in verdict.items() if k not in HIDDEN}}

    def reports(self, key: dict) -> dict:
        mine = sorted((r for r in self.owner.values() if r["key"] == key["id"]), key=lambda r: -r["at"])[:100]
        return {"reports": [{"id": r["id"], "submitted_at": r["at"],
                             "status": check.status(self.intake, self.state, r["id"])["status"]} for r in mine]}


def _handler(gw: Gateway):
    slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    class Handler(BaseHTTPRequestHandler):
        protocol_version, server_version, sys_version, timeout = "HTTP/1.1", "reproof-gateway", "", 20
        body_read = False

        def log_message(self, fmt, *args):
            pass

        def _send(self, status: int, body: bytes, kind: str, extra: dict | None = None) -> None:
            self.send_response(status)
            for name, value in {"Content-Type": kind, "Content-Length": str(len(body)), "Connection": "close",
                                "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                "Referrer-Policy": "no-referrer", **(extra or {})}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def _json(self, status: int, obj: dict) -> None:
            self._send(status, json.dumps(obj).encode(), "application/json")

        def _page(self) -> None:
            nonce = secrets.token_urlsafe(16)
            with open(PAGE, encoding="utf-8") as fh:
                page = fh.read().replace("__NONCE__", nonce)
            self._send(200, page.encode(), "text/html; charset=utf-8", {
                "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                                           "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})

        def _drain(self) -> None:
            """Reads the rest of a refused body, within limits. Closing on unread data resets the connection,
            and the client would see that instead of the reason."""
            try:
                left = min(int(self.headers.get("Content-Length", "0")), DRAIN_BYTES) if not self.body_read else 0
                end = time.monotonic() + DRAIN_S
                while left > 0 and time.monotonic() < end:
                    chunk = self.rfile.read1(min(left, 65536))
                    if not chunk:
                        break
                    left -= len(chunk)
            except (OSError, ValueError):
                pass

        def _guarded(self, work) -> None:
            if not slots.acquire(blocking=False):
                return self._json(503, {"error": "busy; try again in a moment"})
            try:
                status, answer = work()
            except Refused as e:
                status, answer = e.status, {"error": str(e)}
            except Exception as e:                             # says nothing about this machine to the client
                gw.log(f"gateway: error on {self.command}: {type(e).__name__}: {e}")
                status, answer = 500, {"error": "internal error"}
            finally:
                slots.release()                                # before a slow caller is waited for
            if status >= 400:
                self._drain()
            self._json(status, answer)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/":
                return self._page()
            if path == "/health":
                return self._json(200, {"ok": True, "domains": list(gw.domains), "restricted": gw.restricted})
            match = _REPORT_PATH.fullmatch(path)
            if path != "/v1/reports" and not match:
                return self._json(404, {"error": "not found"})

            def work():
                key = gw.authenticate(self.headers.get("Authorization"))
                return 200, gw.report(key, match.group(1)) if match else gw.reports(key)
            self._guarded(work)

        def do_POST(self):
            if self.path != "/v1/reports":
                return self._json(404, {"error": "not found"})

            def work():
                key = gw.authenticate(self.headers.get("Authorization"))      # before a byte of the body is read
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    raise Refused(411, "Content-Length required") from None
                if not 0 < length <= MAX_BODY_BYTES:
                    raise Refused(413, f"the body must be 1 to {MAX_BODY_BYTES} bytes")
                raw, self.body_read = self.rfile.read(length), True
                try:
                    body = json.loads(raw)
                except (ValueError, RecursionError):
                    raise Refused(400, "the body is not JSON") from None
                if not isinstance(body, dict):
                    raise Refused(400, "the body must be a JSON object")
                return 202, gw.submit(key, body)
            self._guarded(work)

    return Handler


def serve(gw: Gateway, host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), _handler(gw))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="reproof-gateway", daemon=True).start()
    return httpd


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reproof gateway", description="An authenticated HTTP intake for a validator.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="accept reports over HTTP")
    s.add_argument("--intake", required=True, help="the validator's --intake directory")
    s.add_argument("--state", required=True, help="the validator's --state-dir")
    s.add_argument("--data", required=True, help="where keys and submission records are kept")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8090)
    s.add_argument("--domains", default="evm", help="comma-separated: evm, c (default: evm)")
    s.add_argument("--max-queue", type=int, default=100)
    s.add_argument("--restricted", action="store_true",
                   help="take restricted reports; the validator must run with --trusted-miners")
    k = sub.add_parser("key", help="manage API keys").add_subparsers(dest="key_cmd", required=True)
    for name in ("add", "list", "revoke"):
        p = k.add_parser(name)
        p.add_argument("--data", required=True)
        if name == "add":
            p.add_argument("name")
            p.add_argument("--daily-limit", type=int, default=50)
        if name == "revoke":
            p.add_argument("id")
    args = ap.parse_args(argv)
    if args.cmd == "key":
        store = KeyStore(os.path.join(args.data, "keys.json"))
        if args.key_cmd == "add":
            key = store.add(args.name, args.daily_limit)
            print("This key is shown once and only its hash is kept:", file=sys.stderr)
            print(key)
        elif args.key_cmd == "revoke":
            if not store.revoke(args.id):
                print(f"reproof gateway: no key {args.id}", file=sys.stderr)
                return 1
        else:
            for kid, row in store.load().items():
                print(f"{kid}  {row['name']:<24} {row['daily_limit']}/day  {'revoked' if row['revoked'] else 'active'}")
        return 0
    domains = tuple(d.strip() for d in args.domains.split(",") if d.strip())
    if not domains or set(domains) - {"evm", "c"}:
        ap.error("--domains takes evm, c or both")

    def log(msg: str) -> None:
        print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)
    httpd = serve(Gateway(args.intake, args.state, args.data, domains=domains, max_queue=args.max_queue,
                          restricted=args.restricted, log=log),
                  args.host, args.port)
    log(f"gateway on http://{args.host}:{httpd.server_address[1]} for {', '.join(domains)}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
