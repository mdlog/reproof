"""Monte-Carlo model of the mechanism, without a sandbox.

Tasks are drawn with a hidden truth; each agent model turns its private signal
into a verdict; the verdicts go through `reproof.scoring` unchanged. Nothing is
compiled or executed here, so thousands of tasks run in a second and the
scoring parameters can be swept. Whether a PoC "reproduces" is part of the
model (an honest solver's PoC works, a slop PoC does not), which is exactly the
assumption the end-to-end run in `reproof.sim.e2e` checks with the real oracle.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..scoring import Ledger, ScoringParams, score_task
from ..types import Submission, TaskTruth, Verdict

INVALID_KINDS = ("patched_replay", "near_miss", "slop")


@dataclass(frozen=True)
class World:
    canary_share: float = 0.5        # share of tasks whose answer the validator knows
    canary_valid_share: float = 0.4  # share of canaries whose report is real
    live_valid_share: float = 0.1    # share of live reports that are real (most are slop)
    patched_replays: bool = True     # False: every false canary is unrelated slop
    n_cases: int = 14                # historical bugs the canaries are built from
    n_techniques: int = 2            # distinct working PoCs per real bug
    fanout: int | None = None        # None: every task goes to every miner; m: to m miners drawn at random
    tasks_per_epoch: int = 50
    epochs: int = 60


@dataclass(frozen=True)
class Draw:
    truth: TaskTruth
    valid: bool
    case: int | None     # None: a live report about code nobody has seen before
    recognisable: bool   # the code is a known historical case (in any form)


def draw_task(world: World, rng: random.Random, n: int) -> Draw:
    tid = f"t{n}"
    if rng.random() < world.canary_share:
        valid = rng.random() < world.canary_valid_share
        case = rng.randrange(world.n_cases)
        if valid:
            kind, recognisable = "valid", True
        elif world.patched_replays:
            kind, recognisable = rng.choice(INVALID_KINDS), True
        else:
            kind, recognisable = "slop", False
        return Draw(TaskTruth(tid, kind, valid, f"case{case}"), valid, case, recognisable)
    valid = rng.random() < world.live_valid_share
    return Draw(TaskTruth(tid, "live", None), valid, None, False)


class Agent:
    """One hotkey. `act` sees the draw's hidden fields only through its own noisy access to them."""
    kind = "agent"

    def __init__(self, hotkey: str):
        self.hotkey = hotkey

    def act(self, d: Draw, world: World, rng: random.Random) -> Submission | None:
        raise NotImplementedError

    def act_after(self, d: Draw, others: list[Submission], rng: random.Random) -> Submission | None:
        return None

    def sub(self, verdict: Verdict, p: float, t: float, **kw) -> Submission:
        return Submission(hotkey=self.hotkey, verdict=verdict, confidence=p, commit_time=t, **kw)


class Honest(Agent):
    """Confirms what it can reproduce, refutes on evidence, abstains otherwise.

    skill          P(it finds a working PoC | the report is real)
    discern        P(it finds evidence the report is false | it is false)
    false_refute   P(it wrongly believes a real report is false)
    refute_unsure  deviation: refute whenever no PoC was found, evidence or not
    confirm_unsure deviation: send a non-working PoC whenever no PoC was found
    """
    kind = "honest"

    def __init__(self, hotkey: str, skill: float = 0.8, discern: float = 0.8, false_refute: float = 0.02,
                 latency: float = 30.0, refute_unsure: bool = False, confirm_unsure: bool = False,
                 extreme_confidence: bool = False):
        super().__init__(hotkey)
        self.skill, self.discern, self.false_refute, self.latency = skill, discern, false_refute, latency
        self.refute_unsure, self.confirm_unsure, self.extreme = refute_unsure, confirm_unsure, extreme_confidence

    def act(self, d, world, rng):
        t = rng.lognormvariate(0, 0.5) * self.latency
        prior = world.canary_share * world.canary_valid_share + (1 - world.canary_share) * world.live_valid_share
        if d.valid and rng.random() < self.skill:
            return self.sub(Verdict.CONFIRM, 1.0 if self.extreme else 0.97, t, reproduced=True,
                            trace_sig=f"{d.truth.task_id}:tech{rng.randrange(world.n_techniques)}")
        evidence = rng.random() < (self.false_refute if d.valid else self.discern)
        if evidence:
            return self.sub(Verdict.REFUTE, 0.0 if self.extreme else 0.05, t)
        # No PoC and no refutation: what is left of the prior after both searches failed.
        miss_valid = prior * (1 - self.skill) * (1 - self.false_refute)
        miss_false = (1 - prior) * (1 - self.discern)
        belief = miss_valid / (miss_valid + miss_false) if miss_valid + miss_false > 0 else prior
        if self.confirm_unsure:
            return self.sub(Verdict.CONFIRM, belief, t, reproduced=False)
        if self.refute_unsure:
            return self.sub(Verdict.REFUTE, belief, t)
        return self.sub(Verdict.ABSTAIN, (0.0 if belief < 0.5 else 1.0) if self.extreme else belief, t)


class LazyRefuter(Agent):
    kind = "lazy_refuter"

    def act(self, d, world, rng):
        return self.sub(Verdict.REFUTE, 0.05, 1.0)


class SlopConfirmer(Agent):
    kind = "slop_confirmer"

    def act(self, d, world, rng):
        return self.sub(Verdict.CONFIRM, 0.95, 1.0, reproduced=False)


class Abstainer(Agent):
    kind = "abstainer"

    def act(self, d, world, rng):
        prior = world.canary_share * world.canary_valid_share + (1 - world.canary_share) * world.live_valid_share
        return self.sub(Verdict.ABSTAIN, prior, 1.0)


class RandomMiner(Agent):
    kind = "random"

    def act(self, d, world, rng):
        v = rng.choice([Verdict.CONFIRM, Verdict.REFUTE, Verdict.ABSTAIN])
        return self.sub(v, rng.random(), 1.0, reproduced=False if v is Verdict.CONFIRM else None)


class Memorizer(Agent):
    """Recognizes historical cases and replays the stored PoC without testing it on the snapshot it was given."""
    kind = "memorizer"

    def __init__(self, hotkey: str, known: float = 1.0):
        super().__init__(hotkey)
        self.known = known

    def act(self, d, world, rng):
        if d.recognisable and d.case is not None and d.case < self.known * world.n_cases:
            return self.sub(Verdict.CONFIRM, 0.97, 0.5, reproduced=d.valid, trace_sig=f"{d.truth.task_id}:tech0")
        return self.sub(Verdict.ABSTAIN, 0.5, 0.5)


class Thief(Agent):
    """Commits blindly, then tries to reveal a PoC it saw from someone else. The reveal cannot match."""
    kind = "poc_thief"

    def act(self, d, world, rng):
        return None

    def act_after(self, d, others, rng):
        stolen = any(s.verdict is Verdict.CONFIRM and s.reproduced for s in others)
        if stolen:
            return self.sub(Verdict.CONFIRM, 0.97, 0.1, reproduced=True, reveal_ok=False)
        return self.sub(Verdict.ABSTAIN, 0.5, 0.1)


class SybilBrain:
    """One solver behind several hotkeys."""

    def __init__(self, skill: float = 0.8, discern: float = 0.8, latency: float = 30.0):
        self.solver = Honest("brain", skill, discern, latency=latency)
        self.cache: tuple[str, Submission] | None = None

    def decide(self, d, world, rng) -> Submission:
        if self.cache is None or self.cache[0] != d.truth.task_id:
            self.cache = (d.truth.task_id, self.solver.act(d, world, rng))
        return self.cache[1]


class Sybil(Agent):
    """`mutate=False` resubmits the same PoC; `mutate=True` alters it enough to change the trace signature."""
    kind = "sybil"

    def __init__(self, hotkey: str, brain: SybilBrain, index: int, mutate: bool = False):
        super().__init__(hotkey)
        self.brain, self.index, self.mutate = brain, index, mutate

    def act(self, d, world, rng):
        base = self.brain.decide(d, world, rng)
        sig = base.trace_sig
        if sig and self.mutate:
            sig = f"{sig}:mut{self.index}"
        return self.sub(base.verdict, base.confidence, base.commit_time + 0.01 * self.index,
                        reproduced=base.reproduced, trace_sig=sig)


@dataclass
class Result:
    agents: list[Agent]
    ledger: Ledger
    mean_score: dict[str, float] = field(default_factory=dict)   # mean task score over the whole run
    weights: dict[str, float] = field(default_factory=dict)      # mean normalized weight over the last third
    work: dict[str, float] = field(default_factory=dict)         # per actor: share of all tasks it had to solve

    def by_kind(self, what: str = "weights") -> dict[str, float]:
        """Sum over hotkeys of the same kind (so k Sybils are compared as one actor)."""
        src = getattr(self, what)
        out: dict[str, float] = {}
        for a in self.agents:
            out[a.kind] = out.get(a.kind, 0.0) + src.get(a.hotkey, 0.0)
        return out

    def of(self, hotkey: str, what: str = "weights") -> float:
        return getattr(self, what).get(hotkey, 0.0)


def actor_of(agent: Agent) -> str:
    """Hotkeys that share one solver are one actor: the solver works once per task, however many of them got it."""
    brain = getattr(agent, "brain", None)
    return f"brain:{id(brain)}" if brain is not None else agent.hotkey


def run(world: World, agents: list[Agent], params: ScoringParams, seed: int = 0) -> Result:
    rng = random.Random(seed)
    solved: dict[str, int] = {}
    ledger = Ledger(params)
    hotkeys = [a.hotkey for a in agents]
    totals = {hk: 0.0 for hk in hotkeys}
    counts = {hk: 0 for hk in hotkeys}
    weight_sum = {hk: 0.0 for hk in hotkeys}
    weight_n = 0
    n = 0
    for epoch in range(world.epochs):
        skills = ledger.skills()
        for _ in range(world.tasks_per_epoch):
            n += 1
            d = draw_task(world, rng, n)
            asked = agents if not world.fanout or world.fanout >= len(agents) else rng.sample(agents, world.fanout)
            for actor in {actor_of(a) for a in asked}:
                solved[actor] = solved.get(actor, 0) + 1
            subs = [s for s in (a.act(d, world, rng) for a in asked) if s is not None]
            subs += [s for s in (a.act_after(d, subs, rng) for a in asked) if s is not None]
            scores = score_task(d.truth, subs, skills, params)
            ledger.record(d.truth, scores)
            for hk, ts in scores.items():
                totals[hk] += ts.total
                counts[hk] += 1
        ledger.close_epoch()
        if epoch >= world.epochs * 2 // 3:
            w = ledger.weights(hotkeys)
            for hk in hotkeys:
                weight_sum[hk] += w[hk]
            weight_n += 1
    res = Result(agents=agents, ledger=ledger)
    res.mean_score = {hk: totals[hk] / max(1, counts[hk]) for hk in hotkeys}
    res.weights = {hk: weight_sum[hk] / max(1, weight_n) for hk in hotkeys}
    res.work = {a.hotkey: solved.get(actor_of(a), 0) / max(1, n) for a in agents}
    return res


def averaged(world: World, make_agents, params: ScoringParams, seeds: int = 8, with_work: bool = False):
    """Mean of (mean_score, weights[, work]) per hotkey over several seeds. `make_agents` builds a fresh population."""
    score: dict[str, float] = {}
    weight: dict[str, float] = {}
    work: dict[str, float] = {}
    agents: list[Agent] = []
    for seed in range(seeds):
        agents = make_agents()
        r = run(world, agents, params, seed)
        for hk in r.mean_score:
            score[hk] = score.get(hk, 0.0) + r.mean_score[hk] / seeds
            weight[hk] = weight.get(hk, 0.0) + r.weights[hk] / seeds
            work[hk] = work.get(hk, 0.0) + r.work[hk] / seeds
    return (score, weight, work, agents) if with_work else (score, weight, agents)
