"""Client side of a hosted intake (reproof/gateway.py), used by `reproof check --gateway URL`."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

MAX_ANSWER_BYTES = 4 * 1024 * 1024
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class RemoteError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                     # urllib would send the API key along to wherever it is pointed


class Remote:
    def __init__(self, url: str):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOOPBACK):
            raise RemoteError(f"{url}: use https, so that the API key and the report are not sent in clear text")
        self.url, self.key = url.rstrip("/"), os.environ.get("REPROOF_API_KEY", "").strip()
        if not self.key:
            raise RemoteError("set REPROOF_API_KEY to the key the intake's operator gave you")
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _call(self, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=60) as r:
                answer = json.loads(r.read(MAX_ANSWER_BYTES))
        except urllib.error.HTTPError as e:
            try:
                reason = json.loads(e.read(65536))["error"]
            except (ValueError, KeyError, TypeError):
                reason = "no reason given"
            raise RemoteError(f"the intake answered {e.code}: {reason}") from None
        except ValueError:
            raise RemoteError("the intake's answer is not JSON") from None
        if not isinstance(answer, dict):
            raise RemoteError("the intake's answer is not a JSON object")
        return answer

    def submit(self, item: dict, name: str) -> str:
        return str(self._call("/v1/reports", {**item, "name": name}).get("id", ""))

    def status(self, sid: str) -> dict:
        return {"status": "unknown", **self._call("/v1/reports/" + urllib.parse.quote(sid, safe=""))}
