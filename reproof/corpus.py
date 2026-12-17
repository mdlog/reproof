"""Loads the canary corpus and checks that every case behaves as labelled."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .sandbox.runner import RunResult, run_poc

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "corpus")

NOOP_EXPLOIT = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Exploit {
    function run(address) external payable {}

    receive() external payable {}
}
"""

DOMAINS = ("evm", "c")
# File suffixes read from a case's snapshot directories (vulnerable/, patched/) and from exploit/.
_SNAPSHOT_SUFFIXES = {"evm": (".sol",), "c": (".c", ".h")}
_EXPLOIT_SUFFIXES = {"evm": (".sol",), "c": (".b64",)}
# A PoC that must not reproduce anything: an exploit that does nothing, or an empty input.
NOOP_BUNDLES = {"evm": {"Exploit.sol": NOOP_EXPLOIT}, "c": {"poc.b64": ""}}


def _read_dir(path: str, suffixes: tuple[str, ...] = (".sol",)) -> dict[str, str]:
    out: dict[str, str] = {}
    for base, _, names in os.walk(path):
        for name in sorted(names):
            if name.endswith(suffixes):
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
    held_out: bool = False     # kept on the validator's machine; see TaskTruth.held_out


def load_case(domain: str, case_id: str, root: str = ROOT) -> Case:
    base = os.path.join(root, domain, case_id)
    with open(os.path.join(base, "case.json")) as fh:
        meta = json.load(fh)
    if meta["id"] != case_id:
        raise ValueError(f"{case_id}: case.json id is {meta['id']}")
    if meta.get("domain", domain) != domain:
        raise ValueError(f"{case_id}: case.json domain is {meta['domain']}, but the case sits under {domain}/")
    for kind in ("valid", "near_miss", "slop"):
        rep = meta["reports"][kind]
        missing = {"component", "function", "bug_class", "summary", "impact", "steps"} - set(rep)
        if missing:
            raise ValueError(f"{case_id}: report {kind} lacks {sorted(missing)}")
    snap, expl = _SNAPSHOT_SUFFIXES[domain], _EXPLOIT_SUFFIXES[domain]
    return Case(id=case_id, domain=domain, cls=meta["class"], title=meta["title"], spec=meta["spec"],
                root_cause=meta["root_cause"], reports=meta["reports"],
                vulnerable=_read_dir(os.path.join(base, "vulnerable"), snap),
                patched=_read_dir(os.path.join(base, "patched"), snap),
                exploit=_read_dir(os.path.join(base, "exploit"), expl))


def load_corpus(domain: str = "evm", root: str = ROOT) -> list[Case]:
    base = os.path.join(root, domain)
    ids = sorted(d for d in os.listdir(base) if os.path.exists(os.path.join(base, d, "case.json")))
    return [load_case(domain, i, root) for i in ids]


DOMAINS = ("evm", "c")


def load_all(root: str = ROOT) -> list[Case]:
    """Every domain's cases under `root`; a domain without a directory contributes none."""
    return [c for d in DOMAINS if os.path.isdir(os.path.join(root, d)) for c in load_corpus(d, root)]


def verify_case(case: Case, runtime: str = "auto") -> dict[str, RunResult]:
    """Every case must pass three checks before it is used as a canary.

    1. the reference exploit reproduces on the vulnerable snapshot;
    2. the same exploit does not reproduce on the patched snapshot;
    3. an exploit that does nothing (for C: an empty input) does not reproduce on the vulnerable snapshot.
    """
    d = case.domain
    return {
        "vulnerable+exploit": run_poc(d, case.vulnerable, case.exploit, case.spec, runtime=runtime),
        "patched+exploit": run_poc(d, case.patched, case.exploit, case.spec, runtime=runtime),
        "vulnerable+noop": run_poc(d, case.vulnerable, NOOP_BUNDLES[d], case.spec, runtime=runtime),
    }


EXPECTED = {"vulnerable+exploit": True, "patched+exploit": False, "vulnerable+noop": False}


def case_ok(results: dict[str, RunResult]) -> bool:
    return all(r.ok and r.reproduced == EXPECTED[k] for k, r in results.items())


def _note(r: RunResult) -> str:
    if r.error:
        return r.error
    seen = [e["observed"][0] for e in r.effects if isinstance(e, dict) and e.get("observed")]
    return seen[0] if seen else ""


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Check that every corpus case behaves as labelled.")
    ap.add_argument("--domain", default="evm", choices=list(DOMAINS), help="corpus domain (default: evm)")
    ap.add_argument("--case", action="append", help="case id (repeatable); default: all")
    ap.add_argument("--runtime", default="auto", choices=["auto", "local", "docker"])
    args = ap.parse_args(argv)
    cases = load_corpus(args.domain)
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
                  f"{r.elapsed_s:>5}s {r.runtime}  {_note(r)}"[:230])
    print(f"{len(cases) - bad}/{len(cases)} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
