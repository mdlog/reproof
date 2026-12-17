"""The validator's round logic, independent of how miners are reached.

`run_task` is the whole protocol for one task: route it to a few miners,
collect commitments, then reveals, re-run every revealed PoC in the sandbox,
score, and update the ledger. The Bittensor neuron and the simulations both
drive this class; only the `MinerClient` differs.
"""
from __future__ import annotations

import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Protocol

from ..commit import bundle_digest, reveal_matches, seal
from ..sandbox.runner import RunResult, run_poc
from ..scoring import Ledger, ScoringParams, score_task
from ..types import Commit, Reveal, Submission, Task, TaskScore, TaskTruth, Verdict


class MinerClient(Protocol):
    hotkey: str

    def commit(self, task: Task) -> Commit | None: ...

    def reveal(self, task_id: str, leaked: list[Reveal]) -> Reveal | None: ...


class LocalClient:
    """An in-process miner: a policy plus honest commit-reveal bookkeeping."""

    def __init__(self, hotkey: str, policy):
        self.hotkey, self.policy = hotkey, policy
        self._pending: dict[str, Reveal] = {}

    def commit(self, task: Task) -> Commit | None:
        commit, reveal = seal(self.hotkey, task.task_id, self.policy.solve(task))
        self._pending[task.task_id] = reveal
        return commit

    def reveal(self, task_id: str, leaked: list[Reveal]) -> Reveal | None:
        return self._pending.pop(task_id, None)


class ThiefClient:
    """Commits to a decoy, then reveals the best PoC it was leaked. Models a validator that leaks every reveal."""

    def __init__(self, hotkey: str):
        self.hotkey = hotkey
        self._pending: dict[str, Reveal] = {}

    def commit(self, task: Task) -> Commit | None:
        from ..miners.policies import SLOP_POC
        from ..types import Answer
        commit, reveal = seal(self.hotkey, task.task_id, Answer(Verdict.CONFIRM, 0.97, {"Exploit.sol": SLOP_POC}))
        self._pending[task.task_id] = reveal
        return commit

    def reveal(self, task_id: str, leaked: list[Reveal]) -> Reveal | None:
        mine = self._pending.pop(task_id, None)
        stolen = next((r for r in leaked if r.bundle and r.hotkey != self.hotkey), None)
        if mine and stolen:
            return Reveal(task_id, self.hotkey, mine.salt, stolen.bundle, stolen.root_cause, stolen.rationale)
        return mine


@dataclass
class TaskRecord:
    task_id: str
    kind: str
    case_id: str | None
    label: bool | None
    asked: list[str]
    scores: dict[str, TaskScore]
    submissions: dict[str, Submission]
    oracle_seconds: float = 0.0
    oracle_runs: int = 0
    proof: dict | None = None        # the first PoC the oracle reproduced: hotkey, bundle, root_cause
    benched: list[str] = field(default_factory=list)     # drawn, but silent for so long that they were not contacted

    def triage(self, skills: dict[str, float], refute_quorum: float = 0.9) -> dict:
        """What the subnet says about the report. This is the output a bounty program consumes.

        confirmed       a PoC reproduced the claimed effect in the validator's sandbox; the PoC is attached.
                        This is a proof, not an opinion, and one miner is enough.
        likely_invalid  nobody produced a working PoC and the miners that refuted have, together, at least
                        `refute_quorum` of canary skill. An opinion, weighted by measured track record.
        undecided       anything else. The report goes to a human as it would have without the subnet.

        Skill is informedness on canaries, at most 1.0 per miner. The quorum sits below that maximum so that
        one miner with a near-perfect record is enough: at 1.0, the testnet reference miner (0.999 after
        13,000 canaries, four real ones missed) could never mark a report likely_invalid on its own.
        """
        if self.proof is not None:
            return {"status": "confirmed", "by": self.proof["hotkey"], "root_cause": self.proof["root_cause"],
                    "poc": self.proof["bundle"]}
        refuters = [hk for hk, ts in self.scores.items() if ts.verdict is Verdict.REFUTE]
        support = sum(skills.get(hk, 0.0) for hk in refuters)
        status = "likely_invalid" if support >= refute_quorum else "undecided"
        return {"status": status, "refuted_by": refuters, "refute_skill": round(support, 3),
                "failed_pocs": [hk for hk, ts in self.scores.items() if ts.outcome == "confirm_failed"]}

    def to_json(self) -> dict:
        return {"task_id": self.task_id, "kind": self.kind, "case_id": self.case_id, "label": self.label,
                "asked": self.asked, "oracle_seconds": round(self.oracle_seconds, 2), "oracle_runs": self.oracle_runs,
                "proved_by": self.proof["hotkey"] if self.proof else None, "benched": self.benched,
                "results": {hk: {"verdict": ts.verdict.value, "outcome": ts.outcome,
                                 "verdict_score": round(ts.verdict_score, 4),
                                 "calibration": None if ts.calibration is None else round(ts.calibration, 4),
                                 "confidence": self.submissions[hk].confidence,
                                 "commit_time": round(self.submissions[hk].commit_time, 3),
                                 "trace_sig": (self.submissions[hk].trace_sig or "")[:16],
                                 **({"error": self.submissions[hk].note[:300]} if ts.outcome == "oracle_fault" else {}),
                                 **ts.extra}
                            for hk, ts in self.scores.items()}}


@dataclass
class ValidatorCore:
    params: ScoringParams = field(default_factory=ScoringParams)
    runtime: str = "auto"            # sandbox runtime: docker for a real validator
    fanout: int = 4                  # miners asked per task; random routing is the Sybil defence
    leak_reveals: bool = False       # adversarial test only: show every reveal to every miner before it reveals
    parallel: bool = False           # ask the routed miners at the same time (network validators do)
    bench_after: int = 5             # tasks in a row without an answer before a miner is benched
    probe_rate: float = 0.1          # how often a benched miner is contacted anyway, to see if it is back
    rng: random.Random = field(default_factory=random.Random)
    ledger: Ledger | None = None
    oracle_seconds: float = 0.0      # verification cost, reported per epoch
    oracle_runs: int = 0

    def __post_init__(self):
        self.ledger = self.ledger or Ledger(self.params)
        self._cache: dict[tuple[str, str], RunResult] = {}
        self._silent: dict[str, int] = {}       # hotkey -> tasks in a row it did not answer

    def verify(self, task: Task, bundle: dict[str, str]) -> RunResult:
        key = (task.snapshot_hash, bundle_digest(bundle))
        if key not in self._cache:
            t0 = time.time()
            res = run_poc(task.domain, task.snapshot, bundle, task.spec, runtime=self.runtime)
            self._cache = {k: r for k, r in self._cache.items() if k[0] == task.snapshot_hash}    # this task's runs only
            self._cache[key] = res
            self.oracle_seconds += time.time() - t0
            self.oracle_runs += 1
        return self._cache[key]

    def route(self, clients: list[MinerClient], fanout: int | None = None) -> list[MinerClient]:
        n = self.fanout if fanout is None else fanout
        return list(clients) if n >= len(clients) else self.rng.sample(clients, n)

    def draw(self, clients: list[MinerClient], fanout: int | None = None) -> tuple[list[MinerClient], list[str]]:
        """Who gets a task, and who was drawn but is benched for not answering.

        A miner that accepts a connection and never replies holds a round open for the whole deadline. After
        `bench_after` silent tasks in a row it is mostly passed over: the draw counts as one more silence, and
        another miner takes the place, so the task still reaches `fanout` miners.
        """
        if not any(self._silent.get(c.hotkey, 0) >= self.bench_after for c in clients):
            return self.route(clients, fanout), []
        n = self.fanout if fanout is None else fanout
        asked, benched = [], []
        for c in self.rng.sample(clients, len(clients)):
            if len(asked) >= n:
                break
            if self._silent.get(c.hotkey, 0) >= self.bench_after and self.rng.random() >= self.probe_rate:
                benched.append(c.hotkey)
            else:
                asked.append(c)
        return asked, benched

    def _judge(self, task: Task, bundle: dict[str, str]) -> RunResult:
        """`verify`, except that a run which raises is a fault of this one run. The other miners' answers on
        the task are still scored, and one bundle cannot stop the round."""
        try:
            return self.verify(task, bundle)
        except Exception as e:
            return RunResult(ok=False, reproduced=False, stage="oracle_fault", error=f"{type(e).__name__}: {e}",
                             fault="oracle", runtime=self.runtime)

    def run_task(self, task: Task, truth: TaskTruth, clients: list[MinerClient],
                 fanout: int | None = None) -> TaskRecord:
        asked, benched = self.draw(clients, fanout)
        secs0, runs0 = self.oracle_seconds, self.oracle_runs

        # Phase 1: commitments. Arrival time, counted from the moment the task went out, decides the speed tier.
        def ask_commit(c: MinerClient) -> Commit | None:
            t0 = time.time()
            try:
                commit = c.commit(task)
            except Exception:
                return None
            if commit is None or commit.task_id != task.task_id or commit.hotkey != c.hotkey:
                return None
            commit.received_at = time.time() - t0
            return commit

        def ask_reveal(c: MinerClient) -> Reveal | None:
            try:
                return c.reveal(task.task_id, [])
            except Exception:
                return None

        concurrent = self.parallel and len(asked) > 1 and not self.leak_reveals
        if concurrent:
            with ThreadPoolExecutor(max_workers=len(asked)) as pool:
                answers = list(pool.map(ask_commit, asked))
        else:
            answers = [ask_commit(c) for c in asked]
        commits: dict[str, Commit] = {c.hotkey: a for c, a in zip(asked, answers) if a is not None}

        # Phase 2: reveals, requested only after the commitment phase is closed.
        committed = [c for c in asked if c.hotkey in commits]
        reveals: dict[str, Reveal | None] = {}
        if concurrent:
            with ThreadPoolExecutor(max_workers=max(1, len(committed))) as pool:
                reveals = dict(zip((c.hotkey for c in committed), pool.map(ask_reveal, committed)))
        else:
            leaked: list[Reveal] = []
            for c in committed:
                try:
                    reveals[c.hotkey] = c.reveal(task.task_id, list(leaked) if self.leak_reveals else [])
                except Exception:
                    reveals[c.hotkey] = None
                if reveals[c.hotkey] is not None:
                    leaked.append(reveals[c.hotkey])

        # Phase 3: the oracle decides every CONFIRM.
        subs: list[Submission] = []
        proof: dict | None = None
        for hk, commit in sorted(commits.items(), key=lambda kv: kv[1].received_at):
            reveal = reveals.get(hk)
            sub = Submission(hotkey=hk, verdict=commit.verdict, confidence=commit.confidence,
                             commit_time=commit.received_at, reveal_ok=reveal_matches(commit, reveal))
            if commit.verdict is Verdict.CONFIRM and sub.reveal_ok:
                if not reveal.bundle:
                    sub.reproduced, sub.note = False, "CONFIRM without a bundle"
                else:
                    res = self._judge(task, reveal.bundle)
                    sub.reproduced, sub.oracle_ok, sub.trace_sig = res.reproduced, res.ok, res.trace_sig
                    sub.note = res.error or res.stage
                    if res.ok and res.reproduced and proof is None:
                        proof = {"hotkey": hk, "bundle": reveal.bundle, "root_cause": reveal.root_cause}
            subs.append(sub)

        # Phase 4: score and remember.
        scores = score_task(truth, subs, self.ledger.skills(), self.params)
        self.ledger.record(truth, scores)
        silent = [c.hotkey for c in asked if c.hotkey not in commits]
        self.ledger.record_silence(silent + benched)
        for hk in commits:
            self._silent.pop(hk, None)
        for hk in silent:
            self._silent[hk] = self._silent.get(hk, 0) + 1
        return TaskRecord(task.task_id, truth.kind, truth.case_id, truth.label, [c.hotkey for c in asked], scores,
                          {s.hotkey: s for s in subs}, self.oracle_seconds - secs0, self.oracle_runs - runs0, proof, benched)

    def close_epoch(self, hotkeys: list[str] | None = None) -> dict[str, float]:
        self.ledger.close_epoch()
        return self.ledger.weights(hotkeys)
