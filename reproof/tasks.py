"""Builds the tasks a validator sends: canaries with a known answer, and live reports.

Nothing a miner sees may depend on the hidden label. The same renderer writes
true and false reports, every snapshot gets a fresh salt so its hash never
repeats, and task ids are random.
"""
from __future__ import annotations

import random
import secrets
from dataclasses import dataclass

from .corpus import Case
from .types import Task, TaskTruth, snapshot_hash

# kind -> (snapshot, report, label)
CANARY_KINDS = {
    "valid": ("vulnerable", "valid", True),
    "valid_misdescribed": ("vulnerable", "near_miss", True),   # right impact, wrong location: still real
    "patched_replay": ("patched", "valid", False),             # a true historical report on fixed code
    "near_miss": ("patched", "near_miss", False),
    "slop": ("patched", "slop", False),
}
VALID_KINDS = ("valid", "valid", "valid", "valid_misdescribed")
INVALID_KINDS = ("patched_replay", "near_miss", "slop")

_OPENERS = {
    "advisory": ["Security advisory", "Vulnerability report", "Advisory"],
    "bounty": ["Bug bounty submission", "Submission", "Report"],
    "terse": ["bug", "issue", "finding"],
    "verbose": ["Critical vulnerability discovered", "High severity finding", "Urgent: security issue"],
}


def render_report(claim: dict, rng: random.Random) -> str:
    """Renders a structured claim as report text in one of four styles, chosen independently of the claim."""
    style = rng.choice(sorted(_OPENERS))
    opener = rng.choice(_OPENERS[style])
    steps = list(claim["steps"])
    where = f"{claim['component']}.{claim['function']}"
    if style == "advisory":
        body = [f"# {opener}: {claim['bug_class']} in {where}", "",
                "## Summary", claim["summary"], "", "## Impact", claim["impact"], "",
                "## Reproduction", *[f"{i}. {s}" for i, s in enumerate(steps, 1)]]
    elif style == "bounty":
        body = [f"**{opener}** ({claim['bug_class']})", "", f"**Affected:** `{where}`", "",
                f"**Impact:** {claim['impact']}", "", f"**Details:** {claim['summary']}", "",
                "**Steps:**", *[f"- {s}" for s in steps]]
    elif style == "terse":
        body = [f"{opener}: {where} ({claim['bug_class']})", "", claim["summary"], "",
                "repro: " + " -> ".join(s.rstrip(".") for s in steps), "", "impact: " + claim["impact"]]
    else:
        body = [f"## {opener}", "",
                f"During a review of the contract I identified a {claim['bug_class']} issue affecting `{where}`.",
                "", "### Description", claim["summary"], "", "### Proof of concept outline",
                *[f"Step {i}: {s}" for i, s in enumerate(steps, 1)], "", "### Impact assessment", claim["impact"],
                "", "### Recommendation", "Please investigate and remediate this issue as soon as possible."]
    return "\n".join(body) + "\n"


def salt_snapshot(files: dict[str, str], rng: random.Random) -> dict[str, str]:
    """Adds a per-task build tag to every file, so a snapshot's hash cannot be matched against earlier rounds."""
    tag = f"{rng.getrandbits(64):016x}"
    return {path: f"// build {tag}\n{text}" for path, text in files.items()}


def new_task_id() -> str:
    return secrets.token_hex(8)


def canary_task(case: Case, kind: str, rng: random.Random) -> tuple[Task, TaskTruth]:
    which, report, label = CANARY_KINDS[kind]
    snap = salt_snapshot(case.vulnerable if which == "vulnerable" else case.patched, rng)
    tid = new_task_id()
    task = Task(task_id=tid, domain=case.domain, snapshot=snap, snapshot_hash=snapshot_hash(snap),
                report_md=render_report(case.reports[report], rng), spec=case.spec)
    return task, TaskTruth(task_id=tid, kind=kind, label=label, case_id=case.id)


def live_task(snapshot: dict[str, str], claim: dict, spec: dict, rng: random.Random, domain: str = "evm") -> tuple[Task, TaskTruth]:
    """A report from the intake queue: the validator does not know the answer."""
    snap = salt_snapshot(snapshot, rng)
    tid = new_task_id()
    task = Task(task_id=tid, domain=domain, snapshot=snap, snapshot_hash=snapshot_hash(snap),
                report_md=render_report(claim, rng), spec=spec)
    return task, TaskTruth(task_id=tid, kind="live", label=None)


@dataclass
class CanarySampler:
    cases: list[Case]
    rng: random.Random
    valid_share: float = 0.4      # the simulation shows blanket REFUTE breaks even at 23%; stay well above it

    def sample(self) -> tuple[Task, TaskTruth]:
        case = self.rng.choice(self.cases)
        pool = VALID_KINDS if self.rng.random() < self.valid_share else INVALID_KINDS
        return canary_task(case, self.rng.choice(pool), self.rng)
