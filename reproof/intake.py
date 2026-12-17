"""Live reports waiting for triage.

The prototype's intake is a directory. Each `*.json` file is one report:

    {"snapshot": {"Setup.sol": "...", "Vault.sol": "..."},
     "report_md": "the report as the reporter wrote it",
     "spec": {"effects": [...]}}

The spec says which on-chain effect would make the report true; it comes from
the program's scope, not from the reporter. A file is moved to `done/` once
the round that judged it is logged, and to `failed/` when the validator cannot
run it, so that one broken file never blocks the reports behind it. A report
that comes back undecided stays in the queue for one more attempt, recorded in
the file's `attempt` field. `"restricted": true` sends a report only to the miners the
operator trusts (`reproof validator --trusted-miners`).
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
        paths = [os.path.join(self.directory, n) for n in os.listdir(self.directory)
                 if n.endswith(".json") and not n.startswith(".")]
        return sorted(paths, key=lambda p: (os.path.getmtime(p), p))        # first come, first served

    @staticmethod
    def attempt(path: str) -> int:
        with open(path) as fh:
            return int(json.load(fh).get("attempt", 1))

    @staticmethod
    def restricted(path: str) -> bool:
        with open(path) as fh:
            return bool(json.load(fh).get("restricted"))        # anything but an explicit no restricts it

    def requeue(self, path: str, attempt: int) -> None:
        """Leaves the report in the queue for another attempt, with its place and submission time unchanged."""
        st = os.stat(path)
        with open(path) as fh:
            item = json.load(fh)
        item["attempt"] = attempt
        tmp = os.path.join(self.directory, "." + os.path.basename(path) + ".tmp")
        with open(tmp, "w") as fh:
            json.dump(item, fh, indent=1)
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, path)

    def load(self, path: str, rng) -> tuple[Task, TaskTruth]:
        with open(path) as fh:
            item = json.load(fh)
        snap = salt_snapshot(item["snapshot"], rng)
        tid = new_task_id()
        task = Task(task_id=tid, domain=item.get("domain", "evm"), snapshot=snap, snapshot_hash=snapshot_hash(snap),
                    report_md=item["report_md"], spec=item["spec"])
        return task, TaskTruth(task_id=tid, kind="live", label=None, domain=task.domain)

    def done(self, path: str) -> None:
        self._move(path, "done")

    def failed(self, path: str) -> None:
        self._move(path, "failed")

    def _move(self, path: str, folder: str) -> None:
        target = os.path.join(self.directory, folder)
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
