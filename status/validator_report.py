#!/usr/bin/env python3
"""What a validator measured, signed with its hotkey, for the public status page.

    python status/validator_report.py --state runs/testnet-709/state --wallet reproof/validator \
        --network test --netuid 709 --out validator-report.json

The chain shows weights and incentive. It does not show why: which miners proved what, which refuted
correctly, how often a PoC failed. Only the validator knows that, from its own task log. This script
condenses the log into per-miner canary accuracy and live-report counts. It never includes case ids,
snapshots, reports or PoCs, so private canaries stay private.

The report is self-reported, and the page says so. The signature lets anyone check that it came from
the validator's hotkey, the one that sets weights on chain. It does not prove the numbers are true.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import statistics
import time

DOMAIN = b"reproof-validator-report/v1:"
WINDOW = 2000


def canonical(body: dict) -> bytes:
    return DOMAIN + json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def _miner_row() -> dict:
    return {"asked": 0, "unreachable": 0, "confirm_verified": 0, "confirm_failed": 0, "refute_correct": 0,
            "refute_missed_real": 0, "abstain": 0, "valid_asked": 0, "invalid_asked": 0, "score": 0.0,
            "live_answers": 0}


def _summarize(rows: list[dict]) -> dict:
    miners: dict[str, dict] = collections.defaultdict(_miner_row)
    uid_of: dict[str, int] = {}
    kinds = collections.Counter()
    oracle_s = oracle_runs = faults = 0
    for r in rows:
        kinds[r["kind"]] += 1
        oracle_s += r.get("oracle_seconds", 0) or 0
        oracle_runs += r.get("oracle_runs", 0) or 0
        uid_of.update({hk: u for hk, u in (r.get("uids") or {}).items() if u is not None})
        canary = r.get("label") is not None
        for hk in r.get("asked", []):
            m = miners[hk]
            m["asked"] += 1
            if hk in (r.get("unreachable") or []):
                m["unreachable"] += 1
            if canary:
                m["valid_asked" if r["label"] else "invalid_asked"] += 1
        for hk, x in (r.get("results") or {}).items():
            m, out = miners[hk], x.get("outcome", "")
            m["score"] += x.get("verdict_score", 0.0) or 0.0
            if out == "oracle_fault":
                faults += 1
            elif not canary:
                m["live_answers"] += 1
            elif out in ("confirm_verified", "confirm_failed", "refute_correct", "refute_missed_real", "abstain"):
                m[out] += 1
    table = []
    for hk, m in miners.items():
        confirms = m["confirm_verified"] + m["confirm_failed"]
        refutes = m["refute_correct"] + m["refute_missed_real"]
        table.append({
            "uid": uid_of.get(hk), "hotkey": hk, **m, "score": round(m["score"], 3),
            "confirm_precision": round(m["confirm_verified"] / confirms, 4) if confirms else None,
            "refute_precision": round(m["refute_correct"] / refutes, 4) if refutes else None,
            "valid_recall": round(m["confirm_verified"] / m["valid_asked"], 4) if m["valid_asked"] else None,
            "mean_score": round(m["score"] / m["asked"], 4) if m["asked"] else None,
        })
    table.sort(key=lambda x: (x["uid"] is None, x["uid"] if x["uid"] is not None else 0))
    ts = [r["t"] for r in rows if "t" in r]
    return {"tasks": len(rows), "canary": sum(v for k, v in kinds.items() if k != "live"), "live": kinds.get("live", 0),
            "by_kind": dict(sorted(kinds.items())), "oracle_runs": oracle_runs, "oracle_seconds": round(oracle_s, 1),
            "oracle_faults": faults, "from_t": min(ts) if ts else None, "to_t": max(ts) if ts else None,
            "miners": table}


def live_verdicts(state: str) -> dict:
    counts, waits = collections.Counter(), []
    for path in glob.glob(os.path.join(state, "verdicts", "*.json")):
        with open(path) as fh:
            v = json.load(fh)
        counts[v.get("status", "unknown")] += 1
        if "judged_at" in v and "queued_at" in v:
            waits.append(v["judged_at"] - v["queued_at"])
    return {"by_status": dict(sorted(counts.items())), "total": sum(counts.values()),
            "median_time_to_verdict_s": round(statistics.median(waits), 1) if waits else None}


def build(state: str, *, network: str, netuid: int, window: int = WINDOW) -> dict:
    recent: collections.deque = collections.deque(maxlen=window)
    everything: list[dict] = []
    path = os.path.join(state, "tasks.jsonl")
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            slim = {k: row.get(k) for k in ("kind", "label", "asked", "unreachable", "uids", "oracle_seconds",
                                            "oracle_runs", "t")}
            slim["results"] = {hk: {"outcome": x.get("outcome"), "verdict_score": x.get("verdict_score")}
                               for hk, x in (row.get("results") or {}).items()}
            if slim["t"] is None:
                slim.pop("t")
            recent.append(slim)
            everything.append(slim)
    return {"kind": "reproof-validator-report", "version": 1, "network": network, "netuid": netuid,
            "generated_at": int(time.time()), "window": _summarize(list(recent)), "all_time": _summarize(everything),
            "live_verdicts": live_verdicts(state)}


def sign(body: dict, keypair) -> dict:
    return {"body": body, "signer": keypair.ss58_address, "signature": "0x" + keypair.sign(canonical(body)).hex()}


def verify(doc: dict) -> bool:
    """True when `doc` was signed by the hotkey it names. Says nothing about which UID that hotkey has."""
    try:
        from bittensor.keyfiles import Keypair
        sig = bytes.fromhex(doc["signature"].removeprefix("0x"))
        return bool(Keypair(ss58_address=doc["signer"]).verify(canonical(doc["body"]), sig))
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state", required=True, help="the validator's --state-dir")
    ap.add_argument("--wallet", required=True, help="COLDKEY/HOTKEY of the validator")
    ap.add_argument("--wallet-path", default=None)
    ap.add_argument("--network", default="test")
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--window", type=int, default=WINDOW, help="recent tasks in the 'window' section")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    import bittensor as bt
    cold, hot = args.wallet.split("/", 1)
    wallet = bt.Wallet(cold, hot, path=args.wallet_path) if args.wallet_path else bt.Wallet(cold, hot)
    doc = sign(build(args.state, network=args.network, netuid=args.netuid, window=args.window), wallet.hotkey)
    tmp = args.out + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(doc, fh)
    os.replace(tmp, args.out)
    w = doc["body"]["window"]
    print(f"report: {w['tasks']} recent tasks, {len(w['miners'])} miners, signed by {doc['signer'][:10]}... -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
