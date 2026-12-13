"""End-to-end adversarial run: real corpus, real PoCs, the real oracle.

    python -m reproof.sim.e2e [--tasks 40] [--runtime docker] [--seed 1] [--log runs/e2e.json]

One validator core, the reference miner, and the bad miners that ship with it.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import time

from ..corpus import load_corpus
from ..miners.policies import Cached, LazyRefuter, Memorizer, ReferenceMiner, SlopConfirmer
from ..scoring import ScoringParams
from ..tasks import CanarySampler, live_task
from ..validator.engine import LocalClient, ThiefClient, ValidatorCore


def population(cases, runtime: str = "local"):
    shared = Cached(ReferenceMiner.from_corpus(cases, runtime=runtime))
    return [
        LocalClient("reference", ReferenceMiner.from_corpus(cases, runtime=runtime)),
        LocalClient("reference_partial", ReferenceMiner.from_corpus(cases, known={cases[0].id}, runtime=runtime)),
        LocalClient("lazy_refuter", LazyRefuter()),
        LocalClient("slop_confirmer", SlopConfirmer()),
        LocalClient("memorizer", Memorizer(cases)),
        ThiefClient("poc_thief"),
        LocalClient("sybil_a", shared),
        LocalClient("sybil_b", shared),
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", type=int, default=40)
    ap.add_argument("--epoch", type=int, default=10, help="tasks per epoch")
    ap.add_argument("--fanout", type=int, default=4)
    ap.add_argument("--live-share", type=float, default=0.25)
    ap.add_argument("--runtime", default="auto", choices=["auto", "local", "docker"])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--log", default="")
    args = ap.parse_args(argv)

    rng = random.Random(args.seed)
    cases = load_corpus()
    clients = population(cases)
    hotkeys = [c.hotkey for c in clients]
    core = ValidatorCore(params=ScoringParams(newcomer_tasks=5), runtime=args.runtime, fanout=args.fanout,
                         leak_reveals=True, rng=rng)
    sampler = CanarySampler(cases, rng)
    records = []
    t0 = time.time()
    print(f"corpus: {len(cases)} cases; miners: {len(clients)}; fanout {args.fanout}; sandbox runtime {args.runtime}")
    for n in range(1, args.tasks + 1):
        if rng.random() < args.live_share:
            # A live report: the validator has no label. Here it is drawn from the corpus so the run is reproducible.
            case = rng.choice(cases)
            real = rng.random() < 0.3
            task, truth = live_task(case.vulnerable if real else case.patched,
                                    case.reports["valid" if real else "slop"], case.spec, rng)
        else:
            task, truth = sampler.sample()
        rec = core.run_task(task, truth, clients)
        records.append(rec.to_json())
        line = "  ".join(f"{hk}:{ts.verdict.value[:3]}{ts.total:+.2f}" for hk, ts in rec.scores.items())
        print(f"{n:>3} {truth.kind:<18} {truth.case_id or '-':<24} {line}")
        if n % args.epoch == 0:
            w = core.close_epoch(hotkeys)
            print("    epoch weights: " + "  ".join(f"{hk}={w[hk]:.3f}" for hk in hotkeys))
    weights = core.close_epoch(hotkeys)
    print()
    print(f"{'miner':<20}{'tasks':>6}{'avg score':>11}{'canary skill':>14}{'weight':>9}")
    summary = {}
    for hk in hotkeys:
        st = core.ledger.state(hk)
        skill = st.canary.skill(core.params)
        summary[hk] = {"tasks": st.tasks, "ema": round(st.ema, 4), "skill": round(skill, 3), "weight": round(weights[hk], 4)}
        print(f"{hk:<20}{st.tasks:>6}{st.ema:>11.3f}{skill:>14.2f}{weights[hk]:>9.3f}")
    print(f"\noracle: {core.oracle_runs} sandbox runs, {core.oracle_seconds:.1f}s in total, "
          f"{core.oracle_seconds / max(1, core.oracle_runs):.2f}s per run; wall time {time.time() - t0:.1f}s")
    if args.log:
        os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
        with open(args.log, "w") as fh:
            json.dump({"args": vars(args), "summary": summary, "oracle_runs": core.oracle_runs,
                       "oracle_seconds": round(core.oracle_seconds, 2), "tasks": records}, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
