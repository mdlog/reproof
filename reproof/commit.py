"""Commit-reveal for verdicts.

A miner first sends a hash that binds its hotkey, the task, its verdict and the
exact PoC bundle. The validator asks for the bundle only after every commitment
for the task is in. A miner that sees someone else's PoC afterwards cannot use
it: the hash it already sent does not match, and a hash copied from the other
miner does not match either, because the hotkey is part of the preimage.
"""
from __future__ import annotations

import hashlib
import json
import secrets

from .types import Answer, Commit, Reveal, Verdict

DOMAIN_TAG = "reproof-commit-v1"


def bundle_digest(bundle: dict[str, str] | None) -> str:
    h = hashlib.sha256()
    for path in sorted(bundle or {}):
        h.update(json.dumps([path, bundle[path]]).encode())
    return h.hexdigest()


def artifact_hash(hotkey: str, task_id: str, verdict: Verdict | str, salt: str, bundle: dict[str, str] | None) -> str:
    verdict = verdict.value if isinstance(verdict, Verdict) else str(verdict)
    preimage = json.dumps([DOMAIN_TAG, task_id, hotkey, verdict, salt, bundle_digest(bundle)])
    return hashlib.sha256(preimage.encode()).hexdigest()


def seal(hotkey: str, task_id: str, answer: Answer) -> tuple[Commit, Reveal]:
    """Miner side: split an answer into the commitment to send now and the reveal to send later."""
    salt = secrets.token_hex(16)
    bundle = answer.bundle if answer.verdict is Verdict.CONFIRM else None
    commit = Commit(task_id=task_id, hotkey=hotkey, verdict=answer.verdict,
                    confidence=min(1.0, max(0.0, float(answer.confidence))),
                    artifact_hash=artifact_hash(hotkey, task_id, answer.verdict, salt, bundle))
    reveal = Reveal(task_id=task_id, hotkey=hotkey, salt=salt, bundle=bundle,
                    root_cause=answer.root_cause, rationale=answer.rationale)
    return commit, reveal


def reveal_matches(commit: Commit, reveal: Reveal | None) -> bool:
    """Validator side."""
    if reveal is None or reveal.task_id != commit.task_id or reveal.hotkey != commit.hotkey:
        return False
    return artifact_hash(commit.hotkey, commit.task_id, commit.verdict, reveal.salt, reveal.bundle) == commit.artifact_hash
