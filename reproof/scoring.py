"""Scoring: one task, one epoch, and the weights that go on chain.

The validator and the simulation both call the functions in this file, so the
mechanism that is simulated is the mechanism that is deployed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from .types import Submission, TaskScore, TaskTruth, Verdict


@dataclass(frozen=True)
class ScoringParams:
    # --- per-task verdict scores
    confirm_ok: float = 1.0                 # multiplied by the speed tier
    confirm_fail: float = -0.5              # CONFIRM whose PoC does not reproduce
    refute_invalid: float = 0.6             # REFUTE on a canary whose report is false
    refute_valid: float = -2.0              # REFUTE on a report that is real
    refute_live: float = 0.3                # provisional, multiplied by the miner's canary skill
    speed_tiers: tuple[float, ...] = (1.0, 0.6, 0.4)
    speed_floor: float = 0.25               # every verified PoC after the listed tiers
    dedup_traces: bool = False              # True: PoCs with the same normalized trace share one speed slot
    # --- calibration (canaries only)
    calibration_weight: float = 0.2
    calibration_eps: float = 1.0 / 64.0     # forecasts are clamped to [eps, 1 - eps]
    abstain_void_rate: float = 0.5          # above this, the epoch's calibration bonus is void
    # --- canary skill, used for live REFUTEs
    skill_measure: str = "informedness"     # "accuracy" (v0 of the proposal) or "informedness"
    skill_prior_n: float = 4.0              # pseudo-observations pulling a new miner towards no skill
    # --- aggregation
    ema_alpha: float = 0.01                 # memory of roughly the last hundred tasks
    sharpen: float = 2.0
    newcomer_tasks: int = 20                # below this many scored tasks a miner counts as new
    newcomer_floor: float = 0.002           # share of total weight reserved per new miner

    def speed(self, rank: int) -> float:
        return self.speed_tiers[rank] if rank < len(self.speed_tiers) else self.speed_floor


PROPOSAL_V0 = ScoringParams(skill_measure="accuracy", dedup_traces=True)
"""The values written in the Checkpoint #1 proposal, kept for comparison in the simulation."""


def calibration_score(p: float, label: bool, params: ScoringParams) -> float:
    """Log score of the stated probability, clamped so it is bounded and still proper.

    0 for p = 0.5, +weight for a confident correct forecast, down to
    weight * (1 + log2(eps)) for a confident wrong one.
    """
    eps = params.calibration_eps
    q = p if label else 1.0 - p
    q = min(1.0 - eps, max(eps, q))
    return params.calibration_weight * (1.0 + math.log2(q))


@dataclass
class CanaryStats:
    """Confusion counts over a miner's non-abstain verdicts on canaries."""
    tp: float = 0.0   # valid report, miner confirmed with a working PoC
    fn: float = 0.0   # valid report, miner refuted or sent a failing PoC
    tn: float = 0.0   # false report, miner refuted
    fp: float = 0.0   # false report, miner confirmed (PoC failed)

    def add(self, label: bool, correct: bool) -> None:
        if label:
            if correct:
                self.tp += 1
            else:
                self.fn += 1
        elif correct:
            self.tn += 1
        else:
            self.fp += 1

    def to_json(self) -> list[float]:
        return [self.tp, self.fn, self.tn, self.fp]

    def skill(self, params: ScoringParams) -> float:
        """A number in [0, 1] that scales the provisional reward for live REFUTEs.

        "accuracy" is the plain share of correct verdicts. A miner that refutes
        everything scores the share of false reports on it, which is most of them.
        "informedness" is recall on real reports plus recall on false reports minus
        one (Youden's J). Any strategy that ignores the task scores zero on it.
        """
        n = params.skill_prior_n
        if params.skill_measure == "accuracy":
            return (self.tp + self.tn + 0.5 * n) / (self.tp + self.tn + self.fp + self.fn + n) if n else (
                (self.tp + self.tn) / max(1.0, self.tp + self.tn + self.fp + self.fn))
        tpr = (self.tp + 0.25 * n) / (self.tp + self.fn + 0.5 * n)
        tnr = (self.tn + 0.25 * n) / (self.tn + self.fp + 0.5 * n)
        return max(0.0, tpr + tnr - 1.0)


def score_task(truth: TaskTruth, subs: list[Submission], skill: dict[str, float],
               params: ScoringParams = ScoringParams()) -> dict[str, TaskScore]:
    """Scores every submission on one task.

    The oracle outranks the label: if any miner's PoC reproduces, the report is
    real for everyone on this task, whatever the canary sheet says. That is how
    a wrong canary label and a live report are handled by the same rule.
    """
    verified = [s for s in subs if s.verdict is Verdict.CONFIRM and s.reveal_ok and s.oracle_ok and s.reproduced]
    label = True if verified else truth.label          # None: live task nobody confirmed

    # Duplicate PoCs (same normalized trace) share one speed slot.
    groups: dict[str, list[Submission]] = {}
    for s in sorted(verified, key=lambda s: s.commit_time):
        key = s.trace_sig if (params.dedup_traces and s.trace_sig) else f"unique:{s.hotkey}"
        groups.setdefault(key, []).append(s)
    confirm_reward: dict[str, tuple[float, int, int]] = {}
    for rank, members in enumerate(groups.values()):
        for s in members:
            confirm_reward[s.hotkey] = (params.confirm_ok * params.speed(rank) / len(members), rank, len(members))

    out: dict[str, TaskScore] = {}
    for s in subs:
        ts = TaskScore(hotkey=s.hotkey, verdict=s.verdict, outcome="")
        if s.verdict is Verdict.CONFIRM:
            if not s.reveal_ok:
                ts.outcome, ts.verdict_score = "confirm_reveal_mismatch", params.confirm_fail
                ts.canary_correct = False if truth.is_canary else None
            elif not s.oracle_ok:
                ts.outcome = "oracle_fault"            # not the miner's doing: no score either way
            elif s.reproduced:
                reward, rank, dup = confirm_reward[s.hotkey]
                ts.outcome, ts.verdict_score = "confirm_verified", reward
                ts.extra = {"rank": rank, "duplicates": dup}
                ts.canary_correct = True if truth.is_canary else None
            else:
                ts.outcome, ts.verdict_score = "confirm_failed", params.confirm_fail
                ts.canary_correct = False if truth.is_canary else None
        elif s.verdict is Verdict.REFUTE:
            if label is True:
                ts.outcome, ts.verdict_score = ("refute_missed_real" if truth.is_canary else "refute_reversed"), params.refute_valid
                ts.canary_correct = False if truth.is_canary else None
            elif label is False:
                ts.outcome, ts.verdict_score = "refute_correct", params.refute_invalid
                ts.canary_correct = True
            else:
                ts.outcome = "refute_live_provisional"
                ts.verdict_score = params.refute_live * skill.get(s.hotkey, 0.0)
        else:
            ts.outcome = "abstain"
        if truth.is_canary and label is not None and ts.outcome != "oracle_fault":
            ts.calibration = calibration_score(s.confidence, label, params)
        out[s.hotkey] = ts
    if truth.label is False and verified:
        for ts in out.values():
            ts.extra["canary_label_overturned"] = True
    return out


@dataclass
class MinerState:
    ema: float = 0.0
    tasks: int = 0
    canary: CanaryStats = field(default_factory=CanaryStats)
    held_out: dict[str, CanaryStats] = field(default_factory=dict)    # domain -> the same, on held-out cases only
    # running epoch counters, reset by close_epoch()
    epoch_tasks: int = 0
    epoch_abstains: int = 0
    epoch_verdict: float = 0.0
    epoch_calibration: float = 0.0


class Ledger:
    """Per-miner running state held by one validator."""

    def __init__(self, params: ScoringParams = ScoringParams()):
        self.params = params
        self.miners: dict[str, MinerState] = {}

    def state(self, hotkey: str) -> MinerState:
        return self.miners.setdefault(hotkey, MinerState())

    def skills(self) -> dict[str, float]:
        return {hk: st.canary.skill(self.params) for hk, st in self.miners.items()}

    def triage_skills(self, domain: str, held_out: bool) -> dict[str, float]:
        """How much each miner's REFUTE counts towards `likely_invalid` on a live report in `domain`.

        Skill on the public corpus only shows that a miner has the public answers, and a live report is by
        definition not in it. So a validator with held-out cases (`held_out`) takes the lower of the two
        skills: a miner that has never been right on a case it was not shipped cannot dismiss a report.
        """
        overall = self.skills()
        if not held_out:
            return overall
        none = CanaryStats()
        return {hk: min(s, self.miners[hk].held_out.get(domain, none).skill(self.params)) if hk in self.miners else 0.0
                for hk, s in overall.items()}

    def record_silence(self, hotkeys: list[str]) -> None:
        """Tasks a miner was drawn for and did not answer. Each counts as a task worth nothing, so an absent
        miner's average decays and it stops being a newcomer. Not answering never beats an honest ABSTAIN."""
        for hk in hotkeys:
            st = self.state(hk)
            st.epoch_tasks += 1
            st.epoch_abstains += 1

    def record(self, truth: TaskTruth, scores: dict[str, TaskScore]) -> None:
        for hk, ts in scores.items():
            st = self.state(hk)
            if ts.outcome == "oracle_fault":
                continue
            st.epoch_tasks += 1
            st.epoch_abstains += ts.verdict is Verdict.ABSTAIN
            st.epoch_verdict += ts.verdict_score
            st.epoch_calibration += ts.calibration or 0.0
            if ts.canary_correct is not None:
                overturned = ts.extra.get("canary_label_overturned", False)
                label = True if overturned else bool(truth.label)
                st.canary.add(label, ts.canary_correct)
                if truth.held_out:
                    st.held_out.setdefault(truth.domain, CanaryStats()).add(label, ts.canary_correct)

    def close_epoch(self) -> dict[str, float]:
        """Folds the epoch into each miner's moving average and returns the epoch's mean task score."""
        p = self.params
        out: dict[str, float] = {}
        for hk, st in self.miners.items():
            if st.epoch_tasks == 0:
                continue
            calibration = st.epoch_calibration
            if st.epoch_abstains / st.epoch_tasks > p.abstain_void_rate:
                calibration = min(0.0, calibration)      # the bonus is void; a penalty is not
            mean = (st.epoch_verdict + calibration) / st.epoch_tasks
            # Equivalent to applying the per-task EMA epoch_tasks times with the epoch mean.
            keep = (1.0 - p.ema_alpha) ** st.epoch_tasks
            st.ema = keep * st.ema + (1.0 - keep) * mean
            st.tasks += st.epoch_tasks
            out[hk] = mean
            st.epoch_tasks = st.epoch_abstains = 0
            st.epoch_verdict = st.epoch_calibration = 0.0
        return out

    def weights(self, hotkeys: list[str] | None = None) -> dict[str, float]:
        """Normalized weights: sharpened positive averages, plus a small floor for miners without a history."""
        p = self.params
        hotkeys = list(self.miners) if hotkeys is None else hotkeys
        raw = {hk: max(0.0, self.state(hk).ema) ** p.sharpen for hk in hotkeys}
        total = sum(raw.values())
        new = [hk for hk in hotkeys if self.state(hk).tasks < p.newcomer_tasks]
        reserve = min(0.5, p.newcomer_floor * len(new))
        if total <= 0.0:
            return {hk: (1.0 / len(new) if hk in new else 0.0) for hk in hotkeys} if new else {hk: 0.0 for hk in hotkeys}
        w = {hk: (1.0 - reserve) * raw[hk] / total for hk in hotkeys}
        for hk in new:
            w[hk] += reserve / len(new)
        return w

    def with_params(self, **changes) -> "Ledger":
        return Ledger(replace(self.params, **changes))

    # A validator keeps its ledger across restarts; the format is plain JSON.

    def to_json(self) -> dict:
        return {"version": 1, "miners": {hk: {"ema": st.ema, "tasks": st.tasks,
                                               "canary": st.canary.to_json(),
                                               "held_out": {d: c.to_json() for d, c in st.held_out.items()}}
                                         for hk, st in self.miners.items()}}

    def load_json(self, data: dict) -> "Ledger":
        if data.get("version") != 1:
            raise ValueError(f"unknown ledger version {data.get('version')!r}")
        for hk, row in data["miners"].items():
            self.miners[hk] = MinerState(ema=float(row["ema"]), tasks=int(row["tasks"]),
                                         canary=CanaryStats(*row["canary"]),
                                         held_out={d: CanaryStats(*c) for d, c in row.get("held_out", {}).items()})
        return self
