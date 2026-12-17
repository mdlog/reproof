"""Plain data types shared by the validator, the miners and the simulation."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    CONFIRM = "CONFIRM"   # the claimed effect is reproducible; a PoC bundle is attached
    REFUTE = "REFUTE"     # the claimed effect is not achievable on this snapshot
    ABSTAIN = "ABSTAIN"   # no opinion


def snapshot_hash(files: dict[str, str]) -> str:
    """Content address of a snapshot: independent of dict order, sensitive to every byte."""
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(json.dumps([path, files[path]]).encode())
    return h.hexdigest()


@dataclass(frozen=True)
class Task:
    """What a miner sees. Nothing here depends on whether the report is true."""
    task_id: str
    domain: str
    snapshot: dict[str, str]
    snapshot_hash: str
    report_md: str
    spec: dict                 # run parameters and the effects a PoC must produce
    deadline_s: float = 120.0


@dataclass(frozen=True)
class TaskTruth:
    """Validator-private. `label` is None for live tasks."""
    task_id: str
    kind: str                  # valid | patched_replay | near_miss | slop | live
    label: bool | None
    case_id: str | None = None
    domain: str = "evm"
    held_out: bool = False     # a canary that is not in the public corpus: no miner was shipped its answer

    @property
    def is_canary(self) -> bool:
        return self.label is not None


@dataclass
class Answer:
    """A miner's full answer, before it is split into a commitment and a reveal."""
    verdict: Verdict
    confidence: float                       # P(report is valid), in [0, 1]
    bundle: dict[str, str] | None = None    # required for CONFIRM
    root_cause: str = ""
    rationale: str = ""


@dataclass
class Commit:
    task_id: str
    hotkey: str
    verdict: Verdict
    confidence: float
    artifact_hash: str
    received_at: float = 0.0   # stamped by the validator when the commitment arrives


@dataclass
class Reveal:
    task_id: str
    hotkey: str
    salt: str
    bundle: dict[str, str] | None = None
    root_cause: str = ""
    rationale: str = ""


@dataclass
class Submission:
    """One miner's verified result on one task, as the scorer sees it."""
    hotkey: str
    verdict: Verdict
    confidence: float
    commit_time: float
    reveal_ok: bool = True         # the reveal matched the commitment
    reproduced: bool | None = None  # CONFIRM only: what the oracle decided
    oracle_ok: bool = True         # False: the sandbox failed; nobody is scored on it
    trace_sig: str | None = None
    note: str = ""


@dataclass
class TaskScore:
    hotkey: str
    verdict: Verdict
    outcome: str               # short machine-readable reason
    verdict_score: float = 0.0
    calibration: float | None = None
    canary_correct: bool | None = None   # None when the task says nothing about accuracy
    extra: dict = field(default_factory=dict)

    @property
    def total(self) -> float:
        return self.verdict_score + (self.calibration or 0.0)
