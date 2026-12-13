"""The adversarial experiments behind docs/SIMULATION.md.

    python -m reproof.sim.experiments [--seeds 8] [--only N]

Every number comes from `reproof.sim.abstract`, which scores with the same
`reproof.scoring` code the validator runs.
"""
from __future__ import annotations

import argparse
from dataclasses import replace

from ..scoring import PROPOSAL_V0, ScoringParams
from .abstract import (Abstainer, Honest, LazyRefuter, Memorizer, RandomMiner, SlopConfirmer, Sybil, SybilBrain,
                       Thief, World, averaged)

TUNED = ScoringParams()
DEDUP = replace(TUNED, dedup_traces=True)     # tuned values, but with the proposal's trace de-duplication


def honest_four():
    return [Honest("honest_90", 0.9, 0.9), Honest("honest_70", 0.7, 0.7),
            Honest("honest_50", 0.5, 0.5), Honest("honest_30", 0.3, 0.3)]


def table(header: list[str], rows: list[list]) -> str:
    def cell(v):
        return f"{v:.3f}" if isinstance(v, float) else str(v)
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def e1_baseline(seeds: int) -> str:
    def pop():
        return honest_four() + [LazyRefuter("lazy_refuter"), SlopConfirmer("slop_confirmer"), Abstainer("abstainer"),
                                RandomMiner("random"), Memorizer("memorizer"), Thief("poc_thief")]
    rows = []
    cols = {}
    for name, params in (("proposal", PROPOSAL_V0), ("tuned", TUNED)):
        score, weight, agents = averaged(World(), pop, params, seeds)
        cols[name] = (score, weight)
    for a in agents:
        rows.append([a.hotkey, cols["proposal"][0][a.hotkey], cols["proposal"][1][a.hotkey],
                     cols["tuned"][0][a.hotkey], cols["tuned"][1][a.hotkey]])
    return table(["miner", "mean task score (proposal)", "weight share (proposal)",
                  "mean task score (tuned)", "weight share (tuned)"], rows)


def e2_lazy_refuter(seeds: int) -> str:
    """Blanket REFUTE across regimes: how many canaries, how many live reports are real, how good the honest miners are."""
    rows = []
    for strength, honest in (("strong (90/70/50/30)", honest_four),
                             ("weak (30/20)", lambda: [Honest("honest_30", 0.3, 0.3), Honest("honest_20", 0.2, 0.2)])):
        for canary_share in (0.5, 0.2, 0.1):
            for live_valid in (0.10, 0.02):
                world = World(canary_share=canary_share, live_valid_share=live_valid)
                cells = []
                for params in (PROPOSAL_V0, TUNED):
                    score, weight, _ = averaged(world, lambda: honest() + [LazyRefuter("lazy_refuter")], params, seeds)
                    cells += [score["lazy_refuter"], weight["lazy_refuter"]]
                rows.append([strength, f"{canary_share:.0%}", f"{live_valid:.0%}", *cells])
    return table(["honest miners", "canary share", "live reports that are real", "score (proposal)",
                  "weight (proposal)", "score (tuned)", "weight (tuned)"], rows)


def e3_valid_share(seeds: int) -> str:
    """Canaries only: the share of real reports below which blanket REFUTE breaks even."""
    rows = []
    for share in (0.10, 0.20, 0.23, 0.30, 0.40, 0.50):
        world = World(canary_share=1.0, canary_valid_share=share)
        score, weight, _ = averaged(world, lambda: honest_four() + [LazyRefuter("lazy_refuter")], TUNED, seeds)
        p = TUNED
        analytic = (1 - share) * p.refute_invalid + share * p.refute_valid
        rows.append([f"{share:.0%}", analytic, score["lazy_refuter"], weight["lazy_refuter"]])
    return table(["real reports among canaries", "expected verdict score (closed form)",
                  "simulated score incl. calibration", "weight share"], rows)


def _sybil_pop(k: int, mutate: bool, honest: int):
    def pop():
        brain = SybilBrain(0.7, 0.7)
        return [Honest(f"honest_{i}", 0.7, 0.7) for i in range(honest)] + [Sybil(f"sybil_{i}", brain, i, mutate) for i in range(k)]
    return pop


def e4_sybil_schedules(seeds: int) -> str:
    """Eight hotkeys behind one solver, every task sent to every miner: does a steeper speed schedule help?"""
    schedules = {
        "proposal (1.0, 0.6, 0.4, then 0.25)": DEDUP,
        "steep (1.0, 0.3, 0.1, then 0)": replace(DEDUP, speed_tiers=(1.0, 0.3, 0.1), speed_floor=0.0),
        "winner takes all": replace(DEDUP, speed_tiers=(1.0,), speed_floor=0.0),
    }
    rows = []
    for label, params in schedules.items():
        for mutate in (False, True):
            _, one, _ = averaged(World(), _sybil_pop(1, mutate, 9), params, seeds)
            _, eight, _ = averaged(World(), _sybil_pop(8, mutate, 9), params, seeds)
            share1 = one["sybil_0"]
            share8 = sum(v for hk, v in eight.items() if hk.startswith("sybil_"))
            rows.append([label, "changed trace" if mutate else "same PoC", share1, share8, share8 / share1])
    return table(["speed schedule", "Sybil's PoCs", "weight with 1 hotkey", "weight with 8 hotkeys", "gain"], rows)


def _sybil_return(world: World, k: int, mutate: bool, honest: int, params: ScoringParams, seeds: int):
    _, weight, work, _ = averaged(world, _sybil_pop(k, mutate, honest), params, seeds, with_work=True)
    actor_w = sum(v for hk, v in weight.items() if hk.startswith("sybil_"))
    ref = weight["honest_0"] / work["honest_0"]
    return actor_w, work["sybil_0"], (actor_w / work["sybil_0"]) / ref


def e4_sybil_fanout(seeds: int) -> str:
    """One solver behind k hotkeys among honest miners of the same skill.

    "Return per unit of work" divides the actor's weight share by the share of
    tasks its solver had to work on, relative to the same ratio for one honest
    miner. 1.0 means k hotkeys are paid like k miners doing k miners' work.
    """
    rows = []
    for honest in (9, 60):
        for label, fanout in (("every miner gets every task", None), ("each task goes to 4 random miners", 4)):
            for k in (2, 8):
                actor_w, actor_work, ret = _sybil_return(World(fanout=fanout), k, False, honest, DEDUP, seeds)
                rows.append([honest, label, k, actor_w, actor_work, ret])
    return table(["honest miners", "task routing", "Sybil hotkeys", "actor's weight share",
                  "tasks its solver worked on", "return per unit of work vs an honest miner"], rows)


def e4_dedup(seeds: int) -> str:
    """Random routing (4 of 17 miners). What trace de-duplication and the speed schedule do to three actors:
    a Sybil resubmitting one PoC, a Sybil that alters each copy's trace, and a single miner that alters
    its trace only to avoid sharing a slot with miners who found the same technique."""
    variants = {
        "trace de-duplication on, proposal schedule": DEDUP,
        "trace de-duplication off, proposal schedule": TUNED,
        "trace de-duplication off, winner takes all": replace(TUNED, speed_tiers=(1.0,), speed_floor=0.0),
        "trace de-duplication on, winner takes all": replace(DEDUP, speed_tiers=(1.0,), speed_floor=0.0),
    }
    rows = []
    world = World(fanout=4)
    for label, params in variants.items():
        same = _sybil_return(world, 8, False, 9, params, seeds)[2]
        changed = _sybil_return(world, 8, True, 9, params, seeds)[2]
        lone = _sybil_return(world, 1, True, 9, params, seeds)[2]
        rows.append([label, same, changed, lone])
    return table(["scoring variant", "8 hotkeys, same PoC", "8 hotkeys, changed traces",
                  "1 hotkey that changes its trace"], rows)


def e5_memorizer(seeds: int) -> str:
    rows = []
    for replays in (False, True):
        world = World(patched_replays=replays)
        score, weight, _ = averaged(world, lambda: honest_four() + [Memorizer("memorizer")], TUNED, seeds)
        rows.append(["historical bugs replayed on patched code" if replays else "false canaries are unrelated slop only",
                     score["memorizer"], weight["memorizer"], score["honest_90"], weight["honest_90"]])
    return table(["false canaries", "memorizer score", "memorizer weight", "honest_90 score", "honest_90 weight"], rows)


def e6_deviations(seeds: int) -> str:
    """One miner of skill 0.6 deviates from the honest policy; three others (skill 0.6) do not."""
    variants = {
        "honest: confirm what reproduces, refute on evidence, else abstain": {},
        "refutes whenever it found no PoC": {"refute_unsure": True},
        "sends a non-working PoC whenever it found none": {"confirm_unsure": True},
        "honest verdicts, confidence forced to 0 or 1": {"extreme_confidence": True},
    }
    rows = []
    for label, kw in variants.items():
        def pop(kw=kw):
            return [Honest(f"honest_{i}", 0.6, 0.6) for i in range(3)] + [Honest("subject", 0.6, 0.6, **kw)]
        score, weight, _ = averaged(World(), pop, TUNED, seeds)
        rows.append([label, score["subject"], weight["subject"]])
    return table(["policy of the fourth miner", "mean task score", "weight share (fair share 0.250)"], rows)


SECTIONS = [
    ("1. Baseline population", e1_baseline),
    ("2. Blanket REFUTE across regimes", e2_lazy_refuter),
    ("3. How many canaries must be real", e3_valid_share),
    ("4a. Sybil hotkeys: does the speed schedule matter", e4_sybil_schedules),
    ("4b. Sybil hotkeys: broadcast against random routing", e4_sybil_fanout),
    ("4c. Sybil hotkeys: trace de-duplication and the speed schedule under random routing", e4_dedup),
    ("5. Memorizing historical bugs", e5_memorizer),
    ("6. Deviations from the honest policy", e6_deviations),
]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--only", type=int, action="append", help="section number (repeatable)")
    args = ap.parse_args(argv)
    for title, fn in SECTIONS:
        if args.only and int(title[0]) not in args.only:
            continue
        print(f"### {title}\n\n{fn(args.seeds)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
