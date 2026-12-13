"""Wire format between a validator and a miner ("reproof/1").

Two POST routes on the miner, both carrying JSON:

    /v1/commit   body: {"protocol", "task"}            reply: {"commit", "signature"}
    /v1/reveal   body: {"protocol", "task_id"}         reply: {"reveal", "signature"}

Requests are authenticated with Bittensor's btauth/1 headers (hotkey-signed
method, path, body hash, receiver and nonce). Replies carry the miner's own
hotkey signature over the canonical JSON of the commitment or the reveal, so a
validator holds evidence of what each miner said and when.

This module has no network code and no Bittensor import.
"""
from __future__ import annotations

import json

from .types import Commit, Reveal, Task, Verdict, snapshot_hash

PROTOCOL = "reproof/1"
ROUTE_COMMIT = "/v1/commit"
ROUTE_REVEAL = "/v1/reveal"
ROUTE_HEALTH = "/health"

MAX_REQUEST_BYTES = 2 * 1024 * 1024      # a task: snapshot + report
MAX_REPLY_BYTES = 1024 * 1024            # a reveal: PoC bundle + notes
MAX_NOTE_CHARS = 4000


class ProtocolError(ValueError):
    """The peer sent something that is not a valid reproof/1 message."""


def canonical(obj) -> bytes:
    """The byte string that is hashed and signed: sorted keys, no whitespace."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def loads(raw: bytes, limit: int) -> dict:
    if len(raw) > limit:
        raise ProtocolError(f"message is {len(raw)} bytes; the limit is {limit}")
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as e:
        raise ProtocolError(f"not JSON: {e}") from None
    if not isinstance(obj, dict):
        raise ProtocolError("message must be a JSON object")
    if obj.get("protocol") != PROTOCOL:
        raise ProtocolError(f"unsupported protocol {obj.get('protocol')!r}; this node speaks {PROTOCOL}")
    return obj


def _files(value, what: str) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ProtocolError(f"{what} must map file paths to file contents")
    return dict(value)


def _text(value, what: str, limit: int = MAX_NOTE_CHARS) -> str:
    if not isinstance(value, str):
        raise ProtocolError(f"{what} must be a string")
    return value[:limit]


# --- task -----------------------------------------------------------------

def task_to_wire(task: Task) -> dict:
    return {"task_id": task.task_id, "domain": task.domain, "snapshot": task.snapshot,
            "snapshot_hash": task.snapshot_hash, "report_md": task.report_md, "spec": task.spec,
            "deadline_s": task.deadline_s}


def task_from_wire(d) -> Task:
    if not isinstance(d, dict):
        raise ProtocolError("task must be an object")
    try:
        snapshot = _files(d["snapshot"], "snapshot")
        task = Task(task_id=_text(d["task_id"], "task_id", 64), domain=_text(d["domain"], "domain", 32),
                    snapshot=snapshot, snapshot_hash=_text(d["snapshot_hash"], "snapshot_hash", 64),
                    report_md=_text(d["report_md"], "report_md", 200_000), spec=d["spec"],
                    deadline_s=float(d.get("deadline_s", 120.0)))
    except KeyError as e:
        raise ProtocolError(f"task lacks {e.args[0]}") from None
    except (TypeError, ValueError) as e:
        raise ProtocolError(f"bad task field: {e}") from None
    if not isinstance(task.spec, dict):
        raise ProtocolError("spec must be an object")
    if snapshot_hash(snapshot) != task.snapshot_hash:
        raise ProtocolError("snapshot_hash does not match the snapshot")
    return task


# --- commit ---------------------------------------------------------------

def commit_to_wire(commit: Commit) -> dict:
    return {"task_id": commit.task_id, "hotkey": commit.hotkey, "verdict": commit.verdict.value,
            "confidence": commit.confidence, "artifact_hash": commit.artifact_hash}


def commit_from_wire(d) -> Commit:
    if not isinstance(d, dict):
        raise ProtocolError("commit must be an object")
    try:
        confidence = float(d["confidence"])
        if not 0.0 <= confidence <= 1.0:       # also rejects NaN
            raise ProtocolError("confidence must be in [0, 1]")
        return Commit(task_id=_text(d["task_id"], "task_id", 64), hotkey=_text(d["hotkey"], "hotkey", 64),
                      verdict=Verdict(d["verdict"]), confidence=confidence,
                      artifact_hash=_text(d["artifact_hash"], "artifact_hash", 64))
    except KeyError as e:
        raise ProtocolError(f"commit lacks {e.args[0]}") from None
    except (TypeError, ValueError) as e:
        if isinstance(e, ProtocolError):
            raise
        raise ProtocolError(f"bad commit field: {e}") from None


# --- reveal ---------------------------------------------------------------

def reveal_to_wire(reveal: Reveal) -> dict:
    return {"task_id": reveal.task_id, "hotkey": reveal.hotkey, "salt": reveal.salt, "bundle": reveal.bundle,
            "root_cause": reveal.root_cause[:MAX_NOTE_CHARS], "rationale": reveal.rationale[:MAX_NOTE_CHARS]}


def reveal_from_wire(d) -> Reveal:
    if not isinstance(d, dict):
        raise ProtocolError("reveal must be an object")
    try:
        bundle = d.get("bundle")
        return Reveal(task_id=_text(d["task_id"], "task_id", 64), hotkey=_text(d["hotkey"], "hotkey", 64),
                      salt=_text(d["salt"], "salt", 128), bundle=None if bundle is None else _files(bundle, "bundle"),
                      root_cause=_text(d.get("root_cause", ""), "root_cause"),
                      rationale=_text(d.get("rationale", ""), "rationale"))
    except KeyError as e:
        raise ProtocolError(f"reveal lacks {e.args[0]}") from None


def signed_bytes(kind: str, payload: dict) -> bytes:
    """What a miner signs in a reply. The kind is part of it, so a commitment cannot be passed off as a reveal."""
    return canonical([PROTOCOL, kind, payload])
