"""Live reports waiting for triage.

The prototype's intake is a directory. Each `*.json` file is one report:

    {"snapshot": {"Setup.sol": "...", "Vault.sol": "..."},
     "report_md": "the report as the reporter wrote it",
     "spec": {"effects": [...]}}

The spec says which on-chain effect would make the report true; it comes from
the program's scope, not from the reporter. A file is moved to `done/` once
the round that judged it is logged.
"""
from __future__ import annotations

import json
import os

from .tasks import new_task_id, salt_snapshot
from .types import Task, TaskTruth, snapshot_hash


class Intake:
    def __init__(self, directory: str | None):
        self.directory = directory

    def pending(self) -> list[str]:
        if not self.directory or not os.path.isdir(self.directory):
            return []
        return sorted(os.path.join(self.directory, n) for n in os.listdir(self.directory) if n.endswith(".json"))

    def load(self, path: str, rng) -> tuple[Task, TaskTruth]:
        with open(path) as fh:
            item = json.load(fh)
        snap = salt_snapshot(item["snapshot"], rng)
        tid = new_task_id()
        task = Task(task_id=tid, domain=item.get("domain", "evm"), snapshot=snap, snapshot_hash=snapshot_hash(snap),
                    report_md=item["report_md"], spec=item["spec"])
        return task, TaskTruth(task_id=tid, kind="live", label=None)

    def done(self, path: str) -> None:
        target = os.path.join(self.directory, "done")
        os.makedirs(target, exist_ok=True)
        os.replace(path, os.path.join(target, os.path.basename(path)))


def write_examples(directory: str, rng) -> list[str]:
    """Writes sample live reports built from the corpus: for each case, a true report on the vulnerable
    code and a plausible false one on the fixed code. The validator is not told which is which."""
    from .corpus import load_all
    from .tasks import render_report

    os.makedirs(directory, exist_ok=True)
    items = []
    for case in load_all():
        items.append((case.domain, case.vulnerable, case.reports["valid"], case.spec))
        items.append((case.domain, case.patched, case.reports["slop"], case.spec))
    rng.shuffle(items)
    paths = []
    for n, (domain, snapshot, claim, spec) in enumerate(items, 1):
        path = os.path.join(directory, f"report-{n:03d}.json")
        with open(path, "w") as fh:
            json.dump({"domain": domain, "snapshot": snapshot, "report_md": render_report(claim, rng), "spec": spec},
                      fh, indent=1)
        paths.append(path)
    return paths
