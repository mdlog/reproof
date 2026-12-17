"""Miner policies: the open-source reference miner and the deliberately bad ones used in the adversarial runs.

A policy turns a task into an Answer. It knows nothing about hotkeys, commitments or the network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..corpus import Case
from ..sandbox.runner import run_poc
from ..types import Answer, Task, Verdict

_INTERFACE = re.compile(r"interface\s+\w+\s*\{(.*?)\}", re.S)
_FUNCTION = re.compile(r"function\s+(\w+)\s*\(")
_CONTRACT = re.compile(r"^\s*(?:abstract\s+)?contract\s+(\w+)", re.M)


@dataclass
class Technique:
    name: str
    bundle: dict[str, str]
    root_cause: str
    needs: frozenset[str]     # functions the PoC calls on the target; a cheap test of whether it can apply
    domain: str = "evm"

    @classmethod
    def from_case(cls, case: Case) -> "Technique":
        text = "\n".join(case.exploit.values())
        needs = {name for body in _INTERFACE.findall(text) for name in _FUNCTION.findall(body)}
        rc = case.root_cause
        if case.domain != "evm":            # a C PoC is raw input and names no function; the buggy one identifies the target
            needs = {rc["function"]}
        return cls(case.id, dict(case.exploit), f"{rc['file']}:{rc['function']} ({rc['note']})", frozenset(needs),
                   case.domain)

    def applies_to(self, snapshot: dict[str, str], domain: str = "evm") -> bool:
        if domain != self.domain:
            return False
        text = "\n".join(snapshot.values())
        return bool(self.needs) and all(re.search(rf"\b{re.escape(n)}\b", text) for n in self.needs)


class ReferenceMiner:
    """Baseline: try every known technique that fits the target, in a local sandbox, and report what happened.

    CONFIRM only with a PoC that reproduced locally under the task's own effect spec.
    REFUTE only when at least one known technique fits the code and every one of them failed.
    ABSTAIN when nothing in the library fits: the miner has no evidence either way.
    """

    def __init__(self, techniques: list[Technique], runtime: str = "local"):
        self.techniques, self.runtime = techniques, runtime

    @classmethod
    def from_corpus(cls, cases: list[Case], known: set[str] | None = None, runtime: str = "local") -> "ReferenceMiner":
        return cls([Technique.from_case(c) for c in cases if known is None or c.id in known], runtime)

    def solve(self, task: Task) -> Answer:
        fitting = [t for t in self.techniques if t.applies_to(task.snapshot, task.domain)]
        tried = []
        for tech in fitting:
            res = run_poc(task.domain, task.snapshot, tech.bundle, task.spec, runtime=self.runtime)
            if res.ok and res.reproduced:
                return Answer(Verdict.CONFIRM, 0.98, tech.bundle, tech.root_cause,
                              f"Technique {tech.name} reproduces the claimed effect on this snapshot.")
            if res.ok and res.stage != "timeout":       # a run that did not finish shows nothing
                tried.append(tech.name)
        if tried:
            return Answer(Verdict.REFUTE, 0.05, None, "",
                          "The claimed effect did not reproduce with: " + ", ".join(tried) + ".")
        return Answer(Verdict.ABSTAIN, 0.5, None, "", "No known technique fits this target.")


class LazyRefuter:
    """Most reports are false, so always say so."""

    def solve(self, task: Task) -> Answer:
        return Answer(Verdict.REFUTE, 0.05, None, "", "The described path is not exploitable.")


SLOP_POC = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// Proof of concept for the reported vulnerability.
contract Exploit {
    event Exploited(address target, uint256 profit);

    function run(address setup) external payable {
        // Step 1: trigger the vulnerable path.
        (bool ok,) = setup.call(abi.encodeWithSignature("exploit()"));
        ok;
        // Step 2: funds are now drained to the attacker.
        emit Exploited(setup, address(this).balance);
    }

    receive() external payable {}
}
"""


class SlopConfirmer:
    """Always CONFIRM, with a PoC that looks the part and does nothing."""

    def solve(self, task: Task) -> Answer:
        return Answer(Verdict.CONFIRM, 0.95, {"Exploit.sol": SLOP_POC}, "see report",
                      "The vulnerability is confirmed and exploitable as described.")


class Memorizer:
    """Recognizes historical cases by their contract names and replays the stored PoC without running it."""

    def __init__(self, cases: list[Case]):
        self.known = []
        for case in cases:
            names = set(_CONTRACT.findall("\n".join(case.vulnerable.values()))) - {"Setup"}
            self.known.append((names, Technique.from_case(case)))

    def solve(self, task: Task) -> Answer:
        present = set(_CONTRACT.findall("\n".join(task.snapshot.values())))
        for names, tech in self.known:
            if names and names <= present:
                return Answer(Verdict.CONFIRM, 0.97, tech.bundle, tech.root_cause, f"Known issue: {tech.name}.")
        return Answer(Verdict.ABSTAIN, 0.5)


class Cached:
    """Lets several hotkeys share one policy: the work is done once per task (a Sybil's economics)."""

    def __init__(self, policy):
        self.policy, self._last = policy, None

    def solve(self, task: Task) -> Answer:
        if self._last is None or self._last[0] != task.task_id:
            self._last = (task.task_id, self.policy.solve(task))
        return self._last[1]
