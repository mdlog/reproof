#!/usr/bin/env python3
"""Builds the public status page of a Reproof subnet: one chain snapshot plus its history.

    python status/snapshot.py --out _site [--previous https://mdlog.github.io/reproof/history.json]

Everything the page shows about the subnet is read here from the chain, with the same code as
`reproof subnet status`. The only other inputs are status/subnet.json (network, netuid and the
operator's role label for each hotkey) and the previous history, fetched from the live page so the
history needs no commits. When the previous history cannot be read, it restarts from the snapshots
saved in the repository (`seed`). A failed chain read fails the run and leaves the live page as it was.

One section is not read from the chain: the validator's own report (status/validator_report.py), fetched
from `validator_report_url`. It is kept only if its signature checks out, and the page shows which UID
signed it and labels it as self-reported.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
MAX_POINTS = 4000                       # about 80 days at one snapshot every 30 minutes


def point(snap: dict) -> dict:
    """The part of a snapshot the history keeps."""
    by_uid = {str(n["uid"]): n for n in snap["neurons"]}
    return {"t": snap["time"], "b": snap["block"],
            "inc": {u: n["incentive"] for u, n in by_uid.items()},
            "div": {u: n["dividends"] for u, n in by_uid.items()},
            "lu": {u: n["last_update"] for u, n in by_uid.items()}}


def previous_history(url: str | None, netuid: int) -> list[dict] | None:
    if not url:
        return None
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r)
    except Exception as e:                # first deployment, or the page is down: start from the seed
        print(f"previous history not read ({e}); starting from the seed", file=sys.stderr)
        return None
    if data.get("netuid") != netuid or not isinstance(data.get("points"), list):
        return None
    return data["points"]


def seed_history(path: pathlib.Path, netuid: int) -> list[dict]:
    points = []
    if path.exists():
        for line in path.read_text().splitlines():
            snap = json.loads(line)
            if snap.get("netuid") == netuid:
                points.append(point(snap))
    return points


def validator_report(url: str | None, neurons: list[dict]) -> dict | None:
    """The signed report, with who signed it. None when there is no URL or the fetch fails."""
    if not url:
        return None
    sys.path.insert(0, str(HERE))
    from validator_report import verify
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            doc = json.load(r)
    except Exception as e:
        print(f"validator report not read ({e})", file=sys.stderr)
        return None
    ok = verify(doc)
    signer = next((n for n in neurons if n["hotkey"] == doc.get("signer")), None)
    body = doc.get("body") if ok else None
    return {"url": url, "signature_ok": ok, "signer": doc.get("signer"),
            "signer_uid": signer["uid"] if signer else None,
            "signer_has_permit": bool(signer and signer.get("validator_permit")),
            "age_s": int(time.time() - body["generated_at"]) if body else None, "body": body}


def read_chain(network: str, netuid: int) -> tuple[dict, str, int | None]:
    """The snapshot that `reproof subnet status --log` writes, its printed output, and the subnet's tempo."""
    from reproof import subnet
    from reproof.chain import Chain

    with tempfile.TemporaryDirectory() as tmp:
        log = pathlib.Path(tmp) / "status.jsonl"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = subnet.status(argparse.Namespace(network=network, netuid=netuid, log=str(log)))
        if rc != 0 or not log.exists():
            raise SystemExit(f"chain read failed (exit {rc})")
        snap = json.loads(log.read_text().splitlines()[-1])
    tempo = None
    chain = Chain(network)
    try:
        tempo = int(chain.hyperparameters(netuid).get("tempo"))
    except Exception as e:
        print(f"tempo not read: {e}", file=sys.stderr)
    finally:
        chain.close()
    return snap, out.getvalue(), tempo


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(HERE / "subnet.json"))
    ap.add_argument("--out", required=True, help="directory to write the site into")
    ap.add_argument("--previous", default=None, help="URL of the live history.json")
    args = ap.parse_args()

    cfg = json.loads(pathlib.Path(args.config).read_text())
    network, netuid = cfg["network"], int(cfg["netuid"])
    snap, text, tempo = read_chain(network, netuid)

    first = text.splitlines()[0] if text else ""
    burn = re.search(r"burn (\S+)", first)
    server, repo, run = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    status = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "snapshot_at": snap["time"],
        "network": network, "netuid": netuid, "rpc": cfg.get("rpc"),
        "block": snap["block"], "tempo": tempo, "burn": burn.group(1) if burn else None,
        "registered": cfg.get("registered"), "activated": cfg.get("activated"),
        "neurons": [dict(n, role=cfg["roles"].get(n["hotkey"])) for n in snap["neurons"]],
        "status_command": f"reproof subnet status --network {network} --netuid {netuid}",
        "status_text": text,
        "run_url": f"{server}/{repo}/actions/runs/{run}" if server and repo and run else None,
        "repo_url": f"{server}/{repo}" if server and repo else None,
        "commit": os.environ.get("GITHUB_SHA"),
        "validator_report": validator_report(cfg.get("validator_report_url"), snap["neurons"]),
    }

    points = previous_history(args.previous, netuid)
    if points is None:
        points = seed_history(ROOT / cfg["seed"], netuid) if cfg.get("seed") else []
    if not points or snap["block"] > points[-1]["b"]:
        points.append(point(snap))
    points = points[-MAX_POINTS:]

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "index.html", out / "index.html")
    (out / "status.json").write_text(json.dumps(status, indent=1) + "\n")
    (out / "history.json").write_text(json.dumps({"netuid": netuid, "network": network, "points": points}) + "\n")
    (out / ".nojekyll").write_text("")
    print(f"{network} subnet {netuid} at block {snap['block']}: {len(snap['neurons'])} neurons; "
          f"history {len(points)} points -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
