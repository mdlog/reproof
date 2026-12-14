#!/usr/bin/env python3
"""Validator-owned C memory-safety oracle. Standard library only; runs inside the sandbox.

    c_oracle.py WORKSPACE

    WORKSPACE/
      src/           pinned target snapshot: .c and .h files. src/harness.c defines the entry point
                     `int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)`; no file defines main
      exploit/       miner bundle: exploit/poc.b64, the PoC input as base64 of its raw bytes
      spec.json      validator-owned run parameters and the effects to check
      build/         written by this script: the driver, the binary, decoded inputs, sanitizer logs
      result.json    written by this script

Harness or bundle. The harness is part of the snapshot and the bundle is data only: a miner sends
the bytes of one input and nothing else. The oracle compiles the snapshot with its own driver
(the `main` below, which hands the file to LLVMFuzzerTestOneInput the way libFuzzer and OSS-Fuzz
reproducers do) and runs that input through it. A miner-supplied harness would let the PoC stage
the crash it claims: call an internal function with arguments no real caller passes, free a
pointer twice itself, or overflow a buffer from a helper named after the target. The sanitizer
report alone cannot tell such a crash from a real one. With the entry point pinned by whoever
filed the task, a matching crash means the bytes reach the bug through the interface that task
declares. As in the EVM domain, where the miner's code only ever runs as EVM bytecode, nothing
the miner sends is compiled or executed here.

Reproduction is decided from the sanitizer report, never from anything the input claims: the
input must make the harness die with an ASan or UBSan report of the type the spec names, with
the named function (and file) among the top frames that lie in the snapshot, in every one of
`runs` (default 3) separate runs. Sanitizer output goes to a log file the program never writes
to, and the program's own stdout and stderr are discarded, so an input that makes the target
print text cannot forge a report.
"""
from __future__ import annotations

import base64
import binascii
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

CFLAGS = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-g", "-O1",
          "-fno-omit-frame-pointer", "-fdiagnostics-color=never"]
CRASH_EXIT = 77                 # exit code the sanitizers use on a report; the harness never returns it
MAX_POC_BYTES = 128 * 1024
MAX_LOG_BYTES = 512 * 1024
HARNESS = "harness.c"
DRIVER = "reproof_driver.c"

DRIVER_SRC = r"""/* Validator-owned driver: reads one input file and hands it to the snapshot's harness. */
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
__attribute__((weak)) int LLVMFuzzerInitialize(int *argc, char ***argv);

int main(int argc, char **argv)
{
    static uint8_t empty[1];
    if (argc != 2)
        return 2;
    FILE *fh = fopen(argv[1], "rb");
    if (!fh || fseek(fh, 0, SEEK_END) != 0)
        return 3;
    long n = ftell(fh);
    if (n < 0 || fseek(fh, 0, SEEK_SET) != 0)
        return 3;
    /* An exactly sized heap copy, as libFuzzer makes: one byte past the input is out of bounds.
       (For an empty input ASan's malloc(0) still hands out one addressable byte, as under libFuzzer.) */
    uint8_t *buf = (uint8_t *)malloc((size_t)n);
    if (!buf && n)
        return 3;
    if (!buf)
        buf = empty;
    if (n && fread(buf, 1, (size_t)n, fh) != (size_t)n)
        return 3;
    fclose(fh);
    if (LLVMFuzzerInitialize)
        LLVMFuzzerInitialize(&argc, &argv);
    LLVMFuzzerTestOneInput(buf, (size_t)n);
    if (buf != empty)
        free(buf);
    return 0;
}
"""


class OracleError(Exception):
    """Infrastructure or task fault: not the miner's doing."""


class MinerFault(Exception):
    """The submitted bundle is malformed (missing, not base64, too large)."""


# ---------------------------------------------------------------- sanitizer reports

_ASAN_ERROR = re.compile(r"ERROR: (AddressSanitizer|LeakSanitizer|MemorySanitizer|ThreadSanitizer): (.*)$")
_UBSAN_ERROR = re.compile(r"^(?P<file>\S+?):(?P<line>\d+):(?P<col>\d+): runtime error: (?P<msg>.*)$")
_SUMMARY = re.compile(r"SUMMARY: (AddressSanitizer|UndefinedBehaviorSanitizer|LeakSanitizer): (\S+)")
_FRAME = re.compile(r"^\s*#(\d+)\s+0x[0-9a-fA-F]+\s*(.*)$")
_BUILD_ID = re.compile(r"\s*\(BuildId: [0-9a-fA-F]+\)\s*$")
_MODULE = re.compile(r"\s*\(([^()]*)\+0x[0-9a-fA-F]+\)\s*$")
_LOCATION = re.compile(r"^(.*?):(\d+)(?::(\d+))?$")

# UBSan's own check names (what report_error_type=1 prints), recovered from the message when the
# summary line is missing or generic. Order matters: the first pattern that matches wins.
_UBSAN_KINDS = [
    (r"signed integer overflow|^negation of", "signed-integer-overflow"),
    (r"unsigned integer overflow", "unsigned-integer-overflow"),
    (r"^shift exponent", "invalid-shift-exponent"),
    (r"^left shift of", "invalid-shift-base"),
    (r"division by zero", "integer-divide-by-zero"),
    (r"^index .* out of bounds", "out-of-bounds-index"),
    (r"^applying zero offset to null pointer", "nullptr-with-offset"),
    (r"^applying non-zero offset .*to null pointer", "nullptr-with-nonzero-offset"),
    (r"^applying non-zero offset to non-null pointer .* produced null pointer", "nullptr-after-nonzero-offset"),
    (r"^pointer index expression|^addition of unsigned offset|^subtraction of unsigned offset", "pointer-overflow"),
    (r"^(load of|store to|member access within|member call on|reference binding to) null pointer", "null-pointer-use"),
    (r"misaligned address", "misaligned-pointer-use"),
    (r"outside the range of representable values", "float-cast-overflow"),
    (r"not a valid value for type '(_Bool|bool)'", "invalid-bool-load"),
    (r"not a valid value for type", "invalid-enum-load"),
    (r"variable length array bound", "non-positive-vla-index"),
    (r"unreachable program point", "unreachable-call"),
    (r"null pointer passed as argument", "invalid-null-argument"),
    (r"passing zero to", "invalid-builtin-use"),
    (r"call to function .* through pointer to incorrect function type", "function-type-mismatch"),
]
_ASAN_HEADLINES = [
    ("attempting double-free", "double-free"),
    ("attempting free on address which was not malloc", "bad-free"),
    ("requested allocation size", "allocation-size-too-big"),
    ("out of memory", "out-of-memory"),
    ("detected memory leaks", "memory-leak"),
]
# Spellings a task author may use for the same check (the -fsanitize= group names).
ALIASES = {
    "shift-exponent": "invalid-shift-exponent", "shift-base": "invalid-shift-base",
    "bounds": "out-of-bounds-index", "array-bounds": "out-of-bounds-index", "null": "null-pointer-use",
    "alignment": "misaligned-pointer-use", "bool": "invalid-bool-load", "enum": "invalid-enum-load",
    "vla-bound": "non-positive-vla-index", "unreachable": "unreachable-call",
    "attempting-double-free": "double-free", "use-after-free": "heap-use-after-free",
}


def normalize_type(t: str) -> str:
    t = (t or "").strip().lower().rstrip(":")
    return ALIASES.get(t, t)


def parse_frame(line: str) -> dict | None:
    """One `#N 0xPC in function file:line:col` line of a sanitizer stack, or None."""
    m = _FRAME.match(line)
    if not m:
        return None
    rest = _BUILD_ID.sub("", m.group(2)).strip()
    frame = {"n": int(m.group(1)), "function": None, "file": None, "line": None, "module": None}
    mod = _MODULE.search(rest)
    if mod:
        frame["module"] = mod.group(1)
        rest = rest[:mod.start()].strip()
        if rest.startswith("in "):
            frame["function"] = rest[3:].strip() or None
        return frame
    if rest.startswith("in "):
        rest = rest[3:].strip()
    func, _, loc = rest.rpartition(" ")
    if not func:
        func, loc = loc, ""
    frame["function"] = func or None
    lm = _LOCATION.match(loc)
    if lm:
        frame["file"], frame["line"] = lm.group(1), int(lm.group(2))
    elif loc:
        frame["file"] = loc
    return frame


def _ubsan_kind(message: str) -> str:
    for pattern, kind in _UBSAN_KINDS:
        if re.search(pattern, message):
            return kind
    return "undefined-behavior"


def _asan_kind(headline: str) -> str:
    h = headline.strip()
    for prefix, kind in _ASAN_HEADLINES:
        if h.startswith(prefix):
            return kind
    return h.split()[0].rstrip(":") if h else "unknown-crash"


def _relative(path: str | None, roots: list[str]) -> str | None:
    """The path relative to the snapshot root, or None when the file is not part of the snapshot."""
    if not path:
        return None
    p = os.path.normpath(path)
    for root in roots:
        r = os.path.normpath(root)
        if p.startswith(r + os.sep):
            return p[len(r) + 1:]
    return None


def parse_report(text: str, src_dir: str | None = None) -> dict | None:
    """Parses the first sanitizer report in `text`.

    Returns {"sanitizer", "type", "headline", "frames", "top"} or None when there is no report.
    `frames` is the crash stack as printed (the allocation and free stacks that ASan prints after it
    are not included); `top` keeps the frames whose source file lies under `src_dir`, with paths made
    relative to it, so sanitizer runtime, libc and driver frames drop out.
    """
    lines = text.splitlines()
    start = sanitizer = headline = kind = None
    ub_loc = None
    for i, ln in enumerate(lines):
        m = _ASAN_ERROR.search(ln)
        if m:
            start, sanitizer, headline = i, ("lsan" if m.group(1) == "LeakSanitizer" else "asan"), m.group(2).strip()
            kind = _asan_kind(headline)
            break
        m = _UBSAN_ERROR.match(ln.strip())
        if m:
            start, sanitizer, headline = i, "ubsan", m.group("msg").strip()
            kind = _ubsan_kind(headline)
            ub_loc = (m.group("file"), int(m.group("line")))
            break
    if start is None:
        return None
    frames: list[dict] = []
    for ln in lines[start + 1:]:
        fr = parse_frame(ln)
        if fr is None:
            if frames or ln.lstrip().startswith(("SUMMARY:", "allocated by", "freed by", "previously allocated")):
                break
            continue
        if fr["n"] != len(frames):
            break
        frames.append(fr)
    for ln in lines[start:]:
        m = _SUMMARY.search(ln)
        if m:
            reported = m.group(2)
            if reported != "undefined-behavior":
                kind = reported
            break
    if not frames and ub_loc:
        frames = [{"n": 0, "function": None, "file": ub_loc[0], "line": ub_loc[1], "module": None}]
    roots = []
    if src_dir:
        roots = [src_dir, os.path.realpath(src_dir)]
    top = []
    for fr in frames:
        rel = _relative(fr["file"], roots)
        if rel is not None:
            top.append({"function": fr["function"], "file": rel, "line": fr["line"]})
    return {"sanitizer": sanitizer, "type": normalize_type(kind), "headline": headline[:300],
            "frames": frames, "top": top}


def _function_matches(have: str | None, want: str) -> bool:
    if not have:
        return False
    if have == want:
        return True
    # Compiler-made clones (foo.cold, foo.constprop.0) and C++ argument lists belong to the same function.
    return re.split(r"[.(]", have, maxsplit=1)[0] == want


def _file_matches(have: str | None, want: str) -> bool:
    if not have:
        return False
    want = want.lstrip("./")
    return have == want or have.endswith("/" + want)


def match_effect(effect: dict, report: dict | None, frames: int = 3) -> bool:
    """True when `report` is the crash `effect` describes.

    effect = {"kind": "sanitizer_crash", "type": "<asan/ubsan type>", "in_function": ..., "in_file": ...};
    in_function and in_file are optional and, when given, must both hold for one of the top `frames`
    snapshot frames of the crash stack.
    """
    if effect.get("kind") != "sanitizer_crash":
        raise OracleError(f"unknown effect kind {effect.get('kind')}")
    if not effect.get("type"):
        raise OracleError("sanitizer_crash effect has no type")
    if report is None:
        return False
    if report["type"] != normalize_type(effect["type"]):
        return False
    fn, fl = effect.get("in_function"), effect.get("in_file")
    if not fn and not fl:
        return True
    for fr in report["top"][:max(1, frames)]:
        if fn and not _function_matches(fr["function"], fn):
            continue
        if fl and not _file_matches(fr["file"], fl):
            continue
        return True
    return False


def crash_signature(report: dict, frames: int = 3) -> str:
    """Crash type plus the top snapshot frames (function and file, no addresses or line numbers).

    Inputs that differ byte for byte but crash the same way share one signature. Like the EVM
    trace signature, it is a duplicate detector, not a proof of independence.
    """
    parts = [report["type"]] + [f"{f['function'] or '?'}@{f['file']}" for f in report["top"][:max(1, frames)]]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def describe(run: dict) -> str:
    if run.get("timed_out"):
        return "timeout"
    rep = run.get("report")
    if rep is None:
        return f"no sanitizer report (exit {run.get('exit')})"
    where = rep["top"][0] if rep["top"] else None
    at = f" in {where['function'] or '?'} ({where['file']}:{where['line']})" if where else ""
    return f"{rep['type']}{at}"


# ---------------------------------------------------------------- bundle

def decode_poc(text: str) -> bytes:
    """Decodes poc.b64. Whitespace and line breaks are allowed; anything else that is not base64 is not."""
    if not isinstance(text, str):
        raise MinerFault("poc.b64 is not text")
    compact = "".join(text.split())
    if len(compact) > (MAX_POC_BYTES * 4) // 3 + 4:
        raise MinerFault(f"PoC input is larger than {MAX_POC_BYTES} bytes")
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MinerFault(f"poc.b64 is not valid base64: {exc}")
    if len(raw) > MAX_POC_BYTES:
        raise MinerFault(f"PoC input is larger than {MAX_POC_BYTES} bytes")
    return raw


def load_poc(ws: str) -> bytes:
    exploit = os.path.join(ws, "exploit")
    names = sorted(os.listdir(exploit)) if os.path.isdir(exploit) else []
    if names != ["poc.b64"]:
        raise MinerFault(f"bundle must hold exactly exploit/poc.b64, found {names}")
    with open(os.path.join(exploit, "poc.b64"), encoding="utf-8", errors="strict") as fh:
        try:
            return decode_poc(fh.read())
        except UnicodeDecodeError:
            raise MinerFault("poc.b64 is not text")


# ---------------------------------------------------------------- build and run

def toolchain() -> tuple[str, str]:
    cc = os.environ.get("REPROOF_CC") or shutil.which("clang")
    for v in range(22, 13, -1):
        cc = cc or shutil.which(f"clang-{v}")
    if not cc:
        raise OracleError("clang not found")
    sym = os.environ.get("REPROOF_SYMBOLIZER") or shutil.which("llvm-symbolizer")
    if not sym:
        beside = os.path.join(os.path.dirname(os.path.realpath(cc)), "llvm-symbolizer")
        sym = beside if os.access(beside, os.X_OK) else None
    for v in range(22, 13, -1):
        sym = sym or shutil.which(f"llvm-symbolizer-{v}")
    if not sym:
        raise OracleError("llvm-symbolizer not found; crash stacks cannot be symbolized")
    return cc, sym


def build(ws: str, cc: str, timeout: int) -> str:
    src = os.path.join(ws, "src")
    sources, dirs = [], set()
    for base, _, names in os.walk(src):
        for name in sorted(names):
            if name.endswith((".c", ".h")):
                dirs.add(base)
            if name.endswith(".c"):
                sources.append(os.path.join(base, name))
    if not os.path.exists(os.path.join(src, HARNESS)):
        raise OracleError(f"snapshot has no {HARNESS}")
    bdir = os.path.join(ws, "build")
    os.makedirs(bdir, exist_ok=True)
    driver = os.path.join(bdir, DRIVER)
    with open(driver, "w") as fh:
        fh.write(DRIVER_SRC)
    out = os.path.join(bdir, "target")
    cmd = [cc, *CFLAGS, *[f"-I{d}" for d in sorted(dirs)], "-o", out, *sorted(sources), driver]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=bdir)
    except subprocess.TimeoutExpired:
        raise OracleError("target build timed out")
    if p.returncode != 0 or not os.path.exists(out):
        raise OracleError("target does not build: " + (p.stdout + p.stderr)[-1500:])
    return out


def sanitizer_env(log_prefix: str, symbolizer: str) -> dict:
    common = [f"log_path={log_prefix}", f"exitcode={CRASH_EXIT}", "symbolize=1", "color=never",
              f"external_symbolizer_path={symbolizer}", "handle_abort=0", "detect_leaks=0"]
    asan = common + ["halt_on_error=1", "abort_on_error=0", "allocator_may_return_null=0", "detect_odr_violation=0"]
    ubsan = common + ["halt_on_error=1", "print_stacktrace=1", "report_error_type=1"]
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
            "ASAN_OPTIONS": ":".join(asan), "UBSAN_OPTIONS": ":".join(ubsan)}


def run_once(binary: str, input_path: str, run_dir: str, symbolizer: str, timeout: float, src_dir: str) -> dict:
    os.makedirs(run_dir, exist_ok=True)
    prefix = os.path.join(run_dir, "sanitizer")
    out = {"exit": None, "timed_out": False, "report": None}
    try:
        p = subprocess.run([binary, input_path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=timeout, cwd=run_dir,
                           env=sanitizer_env(prefix, symbolizer))
        out["exit"] = p.returncode
    except subprocess.TimeoutExpired:
        out["timed_out"] = True
        return out
    text = ""
    for path in sorted(glob.glob(prefix + ".*")):
        with open(path, errors="replace") as fh:
            text += fh.read(MAX_LOG_BYTES - len(text))
    # A report counts only together with the sanitizers' own exit code.
    if out["exit"] == CRASH_EXIT:
        out["report"] = parse_report(text, src_dir)
    return out


# ---------------------------------------------------------------- main

def run(ws: str, res: dict) -> dict:
    t0 = time.time()
    try:
        with open(os.path.join(ws, "spec.json")) as fh:
            spec = json.load(fh)
        effects = spec.get("effects") or []
        runs = max(1, int(spec.get("runs", 3)))
        run_timeout = float(spec.get("run_timeout_s", 10))
        nframes = max(1, int(spec.get("match_frames", 3)))
        res.update({"ok": True, "reproduced": False, "stage": "build_snapshot", "error": None, "effects": []})
        for e in effects:
            match_effect(e, None)          # validates the effect; a malformed spec is the task's fault

        cc, symbolizer = toolchain()
        binary = build(ws, cc, int(spec.get("build_timeout_s", 120)))
        src_dir = os.path.join(ws, "src")
        bdir = os.path.join(ws, "build")

        res["stage"] = "load_poc"
        poc = load_poc(ws)
        poc_path = os.path.join(bdir, "poc.bin")
        with open(poc_path, "wb") as fh:
            fh.write(poc)

        # The harness must survive an empty input; a crash there means the task itself is broken.
        res["stage"] = "baseline"
        empty = os.path.join(bdir, "empty.bin")
        open(empty, "wb").close()
        base = run_once(binary, empty, os.path.join(bdir, "run-baseline"), symbolizer, run_timeout, src_dir)
        if base["timed_out"] or base["report"] is not None or base["exit"] != 0:
            raise OracleError(f"harness fails on the empty input ({describe(base)}); the task is broken")

        res["stage"] = "run"
        results = [run_once(binary, poc_path, os.path.join(bdir, f"run-{i}"), symbolizer, run_timeout, src_dir)
                   for i in range(runs)]

        res["stage"] = "effects"
        observed = [describe(r) for r in results]
        all_hold = True
        for e in effects:
            hits = [match_effect(e, r["report"], nframes) for r in results]
            held = all(hits)
            res["effects"].append({"kind": e["kind"], "type": normalize_type(e["type"]), "held": held,
                                   "matched_runs": sum(hits), "runs": runs, "observed": observed})
            all_hold = all_hold and held
        res["reproduced"] = bool(effects) and all_hold
        first = results[0]["report"]
        if first is not None:
            res["trace_sig"] = crash_signature(first, nframes)
            res["crash"] = {"type": first["type"], "headline": first["headline"], "top": first["top"][:nframes]}
        res["stage"] = "done"
    finally:
        res["elapsed_s"] = round(time.time() - t0, 2)
    return res


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    ws = os.path.abspath(argv[1])
    res: dict = {"stage": "start"}
    try:
        run(ws, res)
    except MinerFault as exc:
        res.update({"ok": True, "reproduced": False, "fault": "miner", "error": str(exc)})
    except Exception as exc:  # OracleError and anything unexpected: never blame the miner for it
        res.update({"ok": False, "reproduced": False, "fault": "oracle", "error": f"{type(exc).__name__}: {exc}"})
    with open(os.path.join(ws, "result.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
