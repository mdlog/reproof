"""Loads the canary corpus and checks that every case behaves as labelled."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .sandbox.runner import RunResult, run_evm

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "corpus")

NOOP_EXPLOIT = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Exploit {
    function run(address) external payable {}

    receive() external payable {}
}
"""


def _read_dir(path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for base, _, names in os.walk(path):
        for name in sorted(names):
            if name.endswith(".sol"):
                full = os.path.join(base, name)
                with open(full) as fh:
                    out[os.path.relpath(full, path)] = fh.read()
    return out


@dataclass
class Case:
    id: str
    domain: str
    cls: str
    title: str
    spec: dict
    root_cause: dict
    reports: dict
    vulnerable: dict[str, str]
    patched: dict[str, str]
    exploit: dict[str, str]


def load_case(domain: str, case_id: str, root: str = ROOT) -> Case:
    base = os.path.join(root, domain, case_id)
    with open(os.path.join(base, "case.json")) as fh:
        meta = json.load(fh)
    if meta["id"] != case_id:
        raise ValueError(f"{case_id}: case.json id is {meta['id']}")
    for kind in ("valid", "near_miss", "slop"):
        rep = meta["reports"][kind]
        missing = {"component", "function", "bug_class", "summary", "impact", "steps"} - set(rep)
        if missing:
            raise ValueError(f"{case_id}: report {kind} lacks {sorted(missing)}")
    return Case(id=case_id, domain=domain, cls=meta["class"], title=meta["title"], spec=meta["spec"],
                root_cause=meta["root_cause"], reports=meta["reports"],
                vulnerable=_read_dir(os.path.join(base, "vulnerable")),
                patched=_read_dir(os.path.join(base, "patched")),
                exploit=_read_dir(os.path.join(base, "exploit")))


def load_corpus(domain: str = "evm", root: str = ROOT) -> list[Case]:
    base = os.path.join(root, domain)
    ids = sorted(d for d in os.listdir(base) if os.path.exists(os.path.join(base, d, "case.json")))
    return [load_case(domain, i, root) for i in ids]


def verify_case(case: Case, runtime: str = "auto") -> dict[str, RunResult]:
    """Every case must pass three checks before it is used as a canary.

    1. the reference exploit reproduces on the vulnerable snapshot;
    2. the same exploit does not reproduce on the patched snapshot;
    3. an exploit that does nothing does not reproduce on the vulnerable snapshot.
    """
    return {
        "vulnerable+exploit": run_evm(case.vulnerable, case.exploit, case.spec, runtime=runtime),
        "patched+exploit": run_evm(case.patched, case.exploit, case.spec, runtime=runtime),
        "vulnerable+noop": run_evm(case.vulnerable, {"Exploit.sol": NOOP_EXPLOIT}, case.spec, runtime=runtime),
    }


EXPECTED = {"vulnerable+exploit": True, "patched+exploit": False, "vulnerable+noop": False}


def case_ok(results: dict[str, RunResult]) -> bool:
    return all(r.ok and r.reproduced == EXPECTED[k] for k, r in results.items())


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Check that every corpus case behaves as labelled.")
    ap.add_argument("--case", action="append", help="case id (repeatable); default: all")
    ap.add_argument("--runtime", default="auto", choices=["auto", "local", "docker"])
    args = ap.parse_args(argv)
    cases = load_corpus()
    if args.case:
        cases = [c for c in cases if c.id in args.case]
    bad = 0
    for case in cases:
        results = verify_case(case, args.runtime)
        good = case_ok(results)
        bad += not good
        print(f"{'PASS' if good else 'FAIL'}  {case.id}")
        for name, r in results.items():
            mark = "ok " if (r.ok and r.reproduced == EXPECTED[name]) else "BAD"
            print(f"   {mark} {name:<20} reproduced={r.reproduced!s:<5} stage={r.stage:<12} "
                  f"{r.elapsed_s:>5}s {r.runtime}  {r.error or ''}"[:230])
    print(f"{len(cases) - bad}/{len(cases)} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
