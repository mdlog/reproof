"""`reproof check`: hand a bug report to a validator's intake and read back what the subnet decided.

    reproof check submit --intake DIR --snapshot DIR --report REPORT.md --spec SPEC.json
    reproof check status ID --intake DIR --state DIR
    reproof check wait   ID --intake DIR --state DIR [--timeout 3600] [--out DIR]
    reproof check replay ID --intake DIR --state DIR      re-run the subnet's PoC in your own sandbox

    With a hosted intake, `--gateway URL` takes the place of both directories and the API key is read from
    REPROOF_API_KEY. `replay` then also needs --snapshot and --spec, so it runs on your files, not the host's.

The intake is a directory the validator reads (`reproof validator --intake DIR`). The verdict lands in
the validator's `<state>/verdicts/`. `replay` is for a program that does not want to trust the
validator: it runs the attached PoC against the submitted snapshot, under the same spec, on this machine.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import secrets
import sys
import time

from . import protocol as P
from . import remote
from .sandbox.runner import MAX_PATH_CHARS, MAX_SNAPSHOT_BYTES, path_clash

TEXT_SUFFIXES = {"evm": (".sol",), "c": (".c", ".h")}        # what the sandbox of each domain can build
MAX_SNAPSHOT_FILES = 256
WIRE_MARGIN_BYTES = 4096                                      # the task's other fields and the build tags
EFFECT_KINDS = {"evm": {"eth_profit", "erc20_profit", "eth_drained", "erc20_drained", "storage_changed", "predicate"},
                "c": {"sanitizer_crash"}}
_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class CheckError(Exception):
    pass


def read_snapshot(path: str, domain: str = "evm") -> dict[str, str]:
    suffixes = TEXT_SUFFIXES.get(domain, (".sol",))
    files: dict[str, str] = {}
    for base, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            if name.startswith(".") or not name.endswith(suffixes):
                continue
            full = os.path.join(base, name)
            with open(full, encoding="utf-8") as fh:
                files[os.path.relpath(full, path).replace(os.sep, "/")] = fh.read()
    return files


def validate(item: dict) -> None:
    """Raises CheckError for anything the validator's sandbox or a miner's server would refuse later."""
    snap, spec, report = item.get("snapshot") or {}, item.get("spec") or {}, item.get("report_md", "")
    domain = item.get("domain", "evm")
    if domain not in ("evm", "c"):
        raise CheckError(f"unknown domain {domain!r}: evm or c")
    if not isinstance(item.get("restricted", False), bool):
        raise CheckError("restricted must be true or false")
    if not isinstance(snap, dict):
        raise CheckError("the snapshot must map file paths to file contents")
    if not snap:
        raise CheckError("the snapshot is empty")
    if len(snap) > MAX_SNAPSHOT_FILES:
        raise CheckError(f"the snapshot has {len(snap)} files; the limit is {MAX_SNAPSHOT_FILES}")
    for path, text in snap.items():
        if not isinstance(path, str) or not isinstance(text, str):
            raise CheckError("snapshot paths and contents must be text")
        if not all(_SEGMENT.fullmatch(part) for part in path.split("/")) or not path.endswith(TEXT_SUFFIXES[domain]):
            raise CheckError(f"illegal path {path[:100]!r}: use relative paths of letters, digits, '_', '-' and '.' "
                             f"that end in {' or '.join(TEXT_SUFFIXES[domain])}")
        if len(path) > MAX_PATH_CHARS:
            raise CheckError(f"the path {path[:60]!r}... is longer than {MAX_PATH_CHARS} characters")
        if domain == "evm" and path.rsplit("/", 1)[-1] == "Exploit.sol":
            raise CheckError("the snapshot must not contain a file named Exploit.sol: miners send that one")
    if domain == "evm" and "Setup.sol" not in snap:
        raise CheckError("an EVM snapshot needs Setup.sol (`contract Setup` with the getters the spec uses)")
    if domain == "c" and "harness.c" not in snap:
        raise CheckError("a C snapshot needs harness.c with LLVMFuzzerTestOneInput and no main()")
    if path_clash(snap):
        raise CheckError(f"{path_clash(snap)!r} is both a file and a directory")
    try:
        size = sum(len(t.encode()) for t in snap.values())
    except UnicodeEncodeError:
        raise CheckError("the snapshot holds text that is not valid Unicode") from None
    if size > MAX_SNAPSHOT_BYTES:
        raise CheckError(f"the snapshot is {size} bytes; the limit is {MAX_SNAPSHOT_BYTES}")
    if not isinstance(spec, dict):
        raise CheckError("the spec must be a JSON object")
    if not spec.get("effects"):
        raise CheckError("the spec lists no effects: say which effect (on-chain, or a sanitizer crash) would make "
                         "the report true")
    for effect in spec["effects"] if isinstance(spec["effects"], list) else [spec["effects"]]:
        kind = effect.get("kind") if isinstance(effect, dict) else None
        if kind not in EFFECT_KINDS[domain]:
            raise CheckError(f"unknown effect {kind if kind is not None else effect!r}; "
                             f"{domain} knows {', '.join(sorted(EFFECT_KINDS[domain]))}")
    if not isinstance(report, str) or not report.strip():
        raise CheckError("the report is empty")
    wire = len(json.dumps({"snapshot": snap, "report_md": report, "spec": spec}).encode()) + WIRE_MARGIN_BYTES
    if wire > P.MAX_REQUEST_BYTES:
        raise CheckError(f"the message to a miner would be {wire} bytes; the limit is {P.MAX_REQUEST_BYTES}")


def submit(intake: str, item: dict, name: str = "report") -> str:
    validate(item)
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:40] or "report"
    sid = f"{slug}-{secrets.token_hex(4)}"
    os.makedirs(intake, exist_ok=True)
    tmp = os.path.join(intake, f".{sid}.tmp")
    with open(tmp, "w") as fh:
        json.dump(item, fh, indent=1)
    os.replace(tmp, os.path.join(intake, sid + ".json"))      # the validator never sees a half-written file
    return sid


def find_verdict(state: str, sid: str) -> dict | None:
    for path in glob.glob(os.path.join(state, "verdicts", "*.json")):
        with open(path) as fh:
            v = json.load(fh)
        if v.get("source") == sid + ".json":
            return v
    return None


def status(intake: str, state: str, sid: str) -> dict:
    v = find_verdict(state, sid)
    if v is not None:
        return v
    if os.path.exists(os.path.join(intake, sid + ".json")):
        return {"status": "queued"}
    if os.path.exists(os.path.join(intake, "done", sid + ".json")) or \
            os.path.exists(os.path.join(intake, "failed", sid + ".json")):
        return {"status": "judged, verdict not written yet"}
    return {"status": "unknown"}


def load_submission(intake: str, sid: str) -> dict:
    for path in (os.path.join(intake, "done", sid + ".json"), os.path.join(intake, sid + ".json")):
        if os.path.exists(path):
            with open(path) as fh:
                return json.load(fh)
    raise CheckError(f"no submission {sid} in {intake}")


def describe(sid: str, v: dict) -> str:
    st = v.get("status", "unknown")
    lines = [f"{sid}: {st}"]
    if "judged_at" in v and "queued_at" in v:
        lines.append(f"  time to verdict  {v['judged_at'] - v['queued_at']:.0f} s (block {v.get('block', '?')})")
    if "answers" in v:
        a = v["answers"]
        lines.append(f"  miners asked     {v.get('miners_asked', '?')}: {a.get('CONFIRM', 0)} confirm, "
                     f"{a.get('REFUTE', 0)} refute, {a.get('ABSTAIN', 0)} abstain")
    if st == "confirmed":
        lines.append(f"  proved by        {v['by'][:12]}...")
        lines.append(f"  root cause       {v.get('root_cause') or '(not given)'}")
        lines.append("  The PoC reproduced the spec's effect in the validator's sandbox. `reproof check replay` "
                     "re-runs it on this machine.")
    elif st == "likely_invalid":
        lines.append(f"  refuted by       {len(v.get('refuted_by', []))} miner(s) with canary skill "
                     f"{v.get('refute_skill', 0)}")
        lines.append("  No PoC reproduced. This is an opinion weighted by measured track record, not a proof.")
    elif st == "failed":
        lines.append(f"  The validator could not run this report: {v.get('error', 'no reason given')}")
    elif st == "undecided":
        lines.append("  No PoC and no confident refutation: triage it by hand, as without the subnet.")
    return "\n".join(lines)


def write_poc(v: dict, out: str) -> list[str]:
    os.makedirs(out, exist_ok=True)
    paths = []
    for rel, text in (v.get("poc") or {}).items():
        dest = os.path.join(out, rel)
        if os.path.commonpath([os.path.abspath(dest), os.path.abspath(out)]) != os.path.abspath(out):
            continue                                           # never write outside the output directory
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w") as fh:
            fh.write(text)
        paths.append(dest)
    return paths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reproof check", description="Submit a bug report to a validator and read the verdict.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit", help="queue a report")
    s.add_argument("--intake")
    s.add_argument("--snapshot", required=True, help="directory with the code under test")
    s.add_argument("--report", required=True, help="the report as the reporter wrote it (markdown)")
    s.add_argument("--spec", required=True, help="JSON with the effects that would make the report true")
    s.add_argument("--domain", default="evm")
    s.add_argument("--name", default=None, help="label for the submission id (default: the snapshot's folder name)")
    s.add_argument("--restricted", action="store_true", help="only the miners the validator's operator trusts see it")
    for name in ("status", "wait", "replay"):
        p = sub.add_parser(name)
        p.add_argument("id")
        p.add_argument("--intake")
        p.add_argument("--state", help="the validator's --state-dir")
        if name == "wait":
            p.add_argument("--timeout", type=float, default=3600)
            p.add_argument("--poll", type=float, default=10)
        if name in ("wait", "status"):
            p.add_argument("--out", default=None, help="write a confirmed report's PoC here")
        if name == "replay":
            p.add_argument("--runtime", default="docker", choices=["docker", "local"])
            p.add_argument("--snapshot", help="with --gateway: the directory you submitted")
            p.add_argument("--spec", help="with --gateway: the spec you submitted")
            p.add_argument("--domain", default="evm")
    for p in sub.choices.values():
        p.add_argument("--gateway", metavar="URL", help="a hosted intake, instead of the validator's directories")
    args = ap.parse_args(argv)
    local = [args.intake] + ([args.state] if args.cmd != "submit" else [])
    if any(local) if args.gateway else not all(local):
        sub.choices[args.cmd].error("give either --gateway or the validator's " +
                                    ("--intake" if args.cmd == "submit" else "--intake and --state"))
    try:
        host = remote.Remote(args.gateway) if args.gateway else None
        if args.cmd == "submit":
            with open(args.spec) as fh:
                spec = json.load(fh)
            with open(args.report) as fh:
                report = fh.read()
            item = {"domain": args.domain, "snapshot": read_snapshot(args.snapshot, args.domain),
                    "report_md": report, "spec": spec, **({"restricted": True} if args.restricted else {})}
            name = args.name or os.path.basename(os.path.normpath(args.snapshot))
            validate(item)
            print(host.submit(item, name) if host else submit(args.intake, item, name))
            return 0
        if args.cmd == "replay":
            if host and not (args.snapshot and args.spec):
                raise CheckError("with --gateway, replay needs --snapshot and --spec: the files you submitted")
            v = host.status(args.id) if host else find_verdict(args.state, args.id)
            if not v or v.get("status") != "confirmed":
                raise CheckError(f"{args.id} has no confirmed verdict with a PoC")
            if host:
                with open(args.spec) as fh:
                    item = {"domain": args.domain, "snapshot": read_snapshot(args.snapshot, args.domain),
                            "spec": json.load(fh)}
            else:
                item = load_submission(args.intake, args.id)
            from .sandbox.runner import run_poc
            res = run_poc(item.get("domain", "evm"), item["snapshot"], v["poc"], item["spec"], runtime=args.runtime)
            print(f"{args.id}: {'REPRODUCED' if res.ok and res.reproduced else 'NOT reproduced'} "
                  f"on this machine ({res.runtime}, stage {res.stage}, {res.elapsed_s:.1f} s)")
            for e in res.effects:
                print("  ", json.dumps(e, default=str))
            return 0 if res.ok and res.reproduced else 1
        deadline = time.time() + (args.timeout if args.cmd == "wait" else 0)
        while True:
            v = host.status(args.id) if host else status(args.intake, args.state, args.id)
            if v["status"] not in ("queued", "judged, verdict not written yet") or time.time() >= deadline:
                break
            time.sleep(args.poll)
        print(describe(args.id, v))
        if v.get("status") == "confirmed" and args.out:
            for p in write_poc(v, args.out):
                print(f"  wrote {p}")
        return 0 if v["status"] in ("confirmed", "likely_invalid", "undecided") else 2      # 2: failed or no verdict
    except (CheckError, remote.RemoteError, OSError, json.JSONDecodeError) as e:
        print(f"reproof check: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
