"""The validator neuron.

    reproof validator --network test --netuid N --wallet COLD/HOT --runtime docker

Each round: read the metagraph, send a few tasks (hidden canaries mixed with
live reports from the intake directory) to randomly chosen miners, verify every
revealed PoC in the sandbox, update the ledger, and put the weights on chain.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import random
import threading
import time

from ..chain import Chain, ChainError
from ..chain_math import weights_by_uid
from ..corpus import NOOP_BUNDLES, load_all, load_corpus
from ..intake import Intake
from ..net import HttpMinerClient, endpoint_is_public
from ..sandbox.runner import IMAGES, docker_available
from ..scoring import ScoringParams
from ..tasks import CanarySampler
from ..validator.engine import ValidatorCore


LIVE_ATTEMPTS = 2            # an undecided report is asked once more before the verdict is final
RETRY_DEADLINE_S = 300.0     # the second time every serving miner is asked, and gets this long


class CannotRun(Exception):
    """This report can never be judged as submitted; the message goes back to whoever sent it."""


def case_digest(case) -> str:
    """sha256 over a case's files and metadata: published at start so a private canary set can be revealed later
    and checked against what the validator actually used."""
    h = hashlib.sha256()
    for part in (case.vulnerable, case.patched, case.exploit):
        for path in sorted(part):
            h.update(path.encode() + b"\0" + part[path].encode() + b"\0")
    h.update(json.dumps({"spec": case.spec, "reports": case.reports}, sort_keys=True).encode())
    return h.hexdigest()


def canary_cases(private_dir: str | None, log=print) -> list:
    """The public corpus in the repository, plus the validator's private canaries if it has any.

    Private canaries have the same layout (`<dir>/<domain>/<case id>/`) and never leave the validator's
    machine: no miner can have stored their answers, so they measure whether a miner can solve a report
    it has not seen. Their digests are logged so the set can be published and checked after the fact.
    """
    cases = load_all()
    if private_dir:
        for domain in sorted(d for d in os.listdir(private_dir) if os.path.isdir(os.path.join(private_dir, d))):
            private = load_corpus(domain, root=private_dir)
            for c in private:
                c.held_out = True
                log(f"private canary {domain}/{c.id} sha256 {case_digest(c)}")
            cases += private
    return cases


class ValidatorNeuron:
    def __init__(self, *, network: str, netuid: int, wallet, runtime: str = "docker", fanout: int = 4,
                 tasks_per_round: int = 6, canary_share: float = 0.75, state_dir: str = "state",
                 intake_dir: str | None = None, weights_every_blocks: int = 0, wait_for_weights: bool = False,
                 allow_private_endpoints: bool | None = None, params: ScoringParams | None = None,
                 private_corpus: str | None = None, trusted_miners: tuple[str, ...] = (), log=print):
        self.chain = Chain(network, persistent=True)
        self.netuid, self.wallet, self.log = netuid, wallet, log
        self.hotkey = wallet.hotkey.ss58_address
        self.tasks_per_round, self.canary_share = tasks_per_round, canary_share
        self.weights_every_blocks = weights_every_blocks     # extra spacing on top of the subnet's rate limit
        self.wait_for_weights = wait_for_weights             # block until the rate limit allows (short demos)
        # Miners on loopback or a private network are contacted only on a local chain, or when asked to.
        local = network == "local" or network.startswith(("ws://127.", "ws://localhost"))
        self.allow_private = local if allow_private_endpoints is None else allow_private_endpoints
        self.trusted = frozenset(trusted_miners)             # the only miners that see a restricted report
        self._skipped: set[str] = set()
        self._last_weights_error = ""
        self.rng = random.SystemRandom()       # routing and canary choice must not be predictable
        self.core = ValidatorCore(params=params or ScoringParams(), runtime=runtime, fanout=fanout, parallel=True,
                                  rng=self.rng)
        cases = canary_cases(private_corpus, log)
        self.held_out = any(c.held_out for c in cases)
        if not self.held_out:
            log("no private canaries: a miner's skill is measured on public cases only, so likely_invalid says "
                "little about code nobody has seen (--private-corpus, docs/VALIDATING.md)")
        self.sampler = CanarySampler(cases, self.rng)
        self.intake = Intake(intake_dir)
        self.state_dir = state_dir
        os.makedirs(os.path.join(state_dir, "verdicts"), exist_ok=True)
        self._ledger_path = os.path.join(state_dir, "ledger.json")
        if os.path.exists(self._ledger_path):
            with open(self._ledger_path) as fh:
                self.core.ledger.load_json(json.load(fh))
            log(f"ledger restored: {len(self.core.ledger.miners)} miner(s)")
        self.rounds = 0

    # --- one round -------------------------------------------------------------

    def round(self) -> dict:
        peers, owner_hotkey = self.chain.peers(self.netuid)
        me = next((p for p in peers if p.hotkey == self.hotkey), None)
        if me is None:
            raise ChainError(f"validator hotkey {self.hotkey} is not registered on subnet {self.netuid}")
        clients = []
        for p in peers:
            if not p.endpoint or p.hotkey == self.hotkey:
                continue
            if not self.allow_private and not endpoint_is_public(p.endpoint):
                if p.hotkey not in self._skipped:
                    self._skipped.add(p.hotkey)
                    self.log(f"uid {p.uid} publishes {p.endpoint}, which is not a public address; skipped "
                             f"(--allow-private-endpoints to contact it)")
                continue
            clients.append(HttpMinerClient(p.hotkey, p.endpoint, self.wallet, uid=p.uid))
        uid_of = {p.hotkey: p.uid for p in peers}
        summary = {"round": self.rounds + 1, "block": self.chain.block, "miners": len(clients), "tasks": []}
        if not clients:
            self.log("no miner is serving yet")
            return summary

        queue = self.intake.pending()
        for _ in range(self.tasks_per_round):
            live = self._next_live(queue, clients) if queue and self.rng.random() >= self.canary_share else None
            source, attempt = (live[0], live[1]) if live else (None, 1)
            if live:
                try:
                    rec = self.core.run_task(*live[2:])
                    task, truth = live[2], live[3]
                except Exception as e:          # a report nobody can run must not stop the ones behind it
                    self._set_aside(source, e)
                    continue
            else:
                task, truth = self.sampler.sample()
                rec = self.core.run_task(task, truth, clients)
            row = rec.to_json()
            row["t"] = round(time.time(), 1)
            row["uids"] = {hk: uid_of.get(hk) for hk in rec.asked}
            row["unreachable"] = [hk for hk in rec.asked if hk not in rec.scores]
            self._append("tasks.jsonl", row)
            if source is not None:                       # a live report: publish the triage result
                verdict = {"task_id": task.task_id, "source": os.path.basename(source),
                           "queued_at": round(os.path.getmtime(source), 1), "judged_at": round(time.time(), 1),
                           "block": self.chain.block, "miners_asked": len(rec.asked),
                           "answers": {v: sum(ts.verdict.value == v for ts in rec.scores.values())
                                       for v in ("CONFIRM", "REFUTE", "ABSTAIN")},
                           "oracle_seconds": round(rec.oracle_seconds, 2), "attempts": attempt,
                           **({"restricted": True} if self.intake.restricted(source) else {}),
                           **rec.triage(self.core.ledger.triage_skills(task.domain, self.held_out))}
                if verdict["status"] == "undecided" and attempt < LIVE_ATTEMPTS:
                    self.intake.requeue(source, attempt + 1)
                    self.log(f"live report {os.path.basename(source)}: undecided, asking again "
                             f"with {RETRY_DEADLINE_S:.0f} s")
                else:
                    self._write_verdict(task.task_id, verdict)
                    self.intake.done(source)
                    self.log(f"live report {os.path.basename(source)}: {verdict['status']}")
            line = "  ".join(f"uid{uid_of.get(hk)}:{ts.verdict.value[:3]}{ts.total:+.2f}" for hk, ts in rec.scores.items())
            self.log(f"task {task.task_id} {truth.kind:<18} {line or 'no answers'}")
            summary["tasks"].append(row)

        scores = self.core.close_epoch([c.hotkey for c in clients])
        self._save_ledger()
        summary["weights"] = {str(uid_of[hk]): round(w, 5) for hk, w in scores.items()}
        summary["set_weights"] = self._maybe_set_weights(scores, peers, owner_hotkey, me)
        self.rounds += 1
        self._append("rounds.jsonl", {k: v for k, v in summary.items() if k != "tasks"})
        return summary

    def _next_live(self, queue: list[str], clients: list):
        """The first waiting report that can go out now, as (source, attempt, task, truth, miners, fanout).

        A report that can never run is set aside. One that only has to wait (its trusted miners are offline, or
        the sandbox is down) keeps its place, and the reports behind it go first.
        """
        while queue:
            source = queue.pop(0)
            try:
                attempt, pool, fanout = self.intake.attempt(source), clients, None
                task, truth = self.intake.load(source, self.rng)
                if self.intake.restricted(source):
                    if not self.trusted:
                        raise CannotRun("the report is restricted and this validator has no trusted miners")
                    pool = [c for c in clients if c.hotkey in self.trusted]
                if not pool or (attempt == 1 and not self._sandbox_accepts(task)):
                    self.log(f"live report {os.path.basename(source)}: waiting for "
                             f"{'the sandbox' if pool else 'a trusted miner'}")
                    continue
                if attempt > 1:
                    task, fanout = dataclasses.replace(task, deadline_s=RETRY_DEADLINE_S), len(pool)
                return source, attempt, task, truth, pool, fanout
            except Exception as e:
                self._set_aside(source, e)
        return None

    def _sandbox_accepts(self, task) -> bool:
        """Runs a PoC that does nothing. Without this, code that does not build looks to a miner like a false
        report: no PoC can reproduce on it, so it could come back likely_invalid. False: try again later."""
        try:
            res, error = self.core.verify(task, NOOP_BUNDLES[task.domain]), None
        except Exception as e:
            res, error = None, f"{type(e).__name__}: {e}"
        if res is not None and res.ok and res.stage != "timeout":
            if res.reproduced:
                raise CannotRun("the spec's effect already holds before any PoC runs, so it cannot prove anything")
            return True
        if self.core.runtime == "docker" and not docker_available(IMAGES[task.domain]):
            return False
        raise CannotRun(error or f"the sandbox stopped at {res.stage}: {res.error or 'no reason given'}")

    def _maybe_set_weights(self, scores: dict[str, float], peers, owner_hotkey: str, me) -> dict:
        # The chain knows when this hotkey last set weights, so the spacing survives a restart.
        limit = int(self.chain.hyperparameters(self.netuid).get("weights_rate_limit", 0))
        due = me.last_update + max(limit, self.weights_every_blocks) + 1
        block = self.chain.block
        if block < due:
            if not self.wait_for_weights:
                return {"sent": False, "reason": f"rate limit: {due - block} block(s) to go"}
            self.chain.client.wait_for_block(due, timeout=600)
        by_uid = weights_by_uid(scores, {p.hotkey: p.uid for p in peers}, owner_hotkey)
        try:
            result = self.chain.set_weights(self.netuid, self.wallet, by_uid)
        except Exception as e:                           # no permit yet, RPC trouble: try again next round
            reason = f"{type(e).__name__}: {e}"
            if reason != self._last_weights_error:       # say it once, not every round
                self.log(f"set_weights failed: {reason}")
                self._last_weights_error = reason
            return {"sent": False, "reason": reason[:300]}
        self._last_weights_error = ""
        block = self.chain.block
        self.log("weights on chain at block %d (%s): %s" % (
            block, result.extrinsic_id, "  ".join(f"uid{u}={w:.3f}" for u, w in sorted(by_uid.items()))))
        return {"sent": True, "block": block, "extrinsic": result.extrinsic_id,
                "weights": {str(u): round(w, 5) for u, w in by_uid.items()}, **(result.data or {})}

    # --- state -----------------------------------------------------------------

    def _set_aside(self, source: str, error: Exception) -> None:
        name = os.path.basename(source)
        reason = (str(error) if isinstance(error, CannotRun) else f"{type(error).__name__}: {error}")[:2000]
        self._write_verdict("failed-" + name[:-5], {"source": name, "status": "failed", "error": reason,
                                                    "judged_at": round(time.time(), 1)})
        self.intake.failed(source)
        self.log(f"live report {name}: cannot be run, set aside ({reason[:200]!r})")

    def _write_verdict(self, name: str, verdict: dict) -> None:
        path = os.path.join(self.state_dir, "verdicts", name + ".json")
        with open(path + ".tmp", "w") as fh:
            json.dump(verdict, fh, indent=1)
        os.replace(path + ".tmp", path)                      # a reader never sees half a verdict

    def _append(self, name: str, row: dict) -> None:
        with open(os.path.join(self.state_dir, name), "a") as fh:
            fh.write(json.dumps(row, default=str) + "\n")

    def _save_ledger(self) -> None:
        tmp = self._ledger_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.core.ledger.to_json(), fh)
        os.replace(tmp, self._ledger_path)

    def run(self, *, pause_s: float = 30.0, max_rounds: int = 0, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        failures = 0
        try:
            while not stop.is_set() and (max_rounds == 0 or self.rounds < max_rounds):
                t0 = time.time()
                try:
                    self.round()
                    failures = 0
                except ChainError:
                    raise
                except Exception as e:                   # keep validating through transient failures
                    failures += 1
                    self.log(f"round failed ({failures} in a row): {type(e).__name__}: {e}")
                    if failures >= 5:
                        raise
                if max_rounds and self.rounds >= max_rounds:
                    break
                stop.wait(max(0.0, pause_s - (time.time() - t0)))
        except KeyboardInterrupt:
            pass
        finally:
            self.chain.close()
