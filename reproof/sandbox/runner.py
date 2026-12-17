"""Runs a domain oracle on a (snapshot, bundle) pair, in Docker or directly on the host.

Two domains: EVM (`run_evm`, oracle evm_oracle.py, image reproof-evm) and C memory safety
(`run_c`, oracle c_oracle.py, image reproof-c). `run_poc` picks one by the task's domain.

The Docker runtime is what a validator uses: no network, dropped capabilities,
memory, CPU, pid and time budgets, and optionally the gVisor runtime (`runsc`).
The local runtime runs the same oracle script with the host's toolchain (forge and
anvil, or clang); it exists for development, tests and the miner's own pre-flight check.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field

ORACLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evm_oracle.py")
IMAGE = os.environ.get("REPROOF_EVM_IMAGE", "reproof-evm:0.1")
SOLC = "0.8.28"
C_ORACLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "c_oracle.py")
C_IMAGE = os.environ.get("REPROOF_C_IMAGE", "reproof-c:0.1")

MAX_BUNDLE_BYTES = 256 * 1024
MAX_BUNDLE_FILES = 16
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
MAX_POC_BYTES = 128 * 1024          # decoded C PoC input; c_oracle.py enforces the same limit
MAX_PATH_CHARS = 200                # well under the 255 bytes a file name may have, and PATH_MAX
_PATH_OK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.sol$")
_C_PATH_OK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.[ch]$")

FOUNDRY_TOML = f"""[profile.default]
src = "src"
test = "exploit"
script = "noscript"
out = "out"
cache_path = "cache"
libs = []
solc = "{SOLC}"
auto_detect_solc = false
offline = true
evm_version = "cancun"
optimizer = true
optimizer_runs = 200
ffi = false
fs_permissions = []
"""


class BundleRejected(ValueError):
    """The miner's bundle breaks the size or path rules; it is never run."""


class SandboxUnavailable(RuntimeError):
    """There is no sandbox to run this in. Nothing may fall back to running it on the host instead."""


@dataclass
class RunResult:
    ok: bool                      # False means the oracle or the task failed, not the miner
    reproduced: bool
    stage: str = ""
    error: str | None = None
    effects: list = field(default_factory=list)
    gas_used: int = 0
    trace_sig: str | None = None
    exploit_reverted: bool = False
    fault: str | None = None      # "miner" or "oracle" when the run stopped early
    elapsed_s: float = 0.0
    runtime: str = ""

    @classmethod
    def from_json(cls, d: dict, runtime: str) -> "RunResult":
        keys = {"ok", "reproduced", "stage", "error", "effects", "gas_used", "trace_sig", "exploit_reverted", "fault", "elapsed_s"}
        return cls(runtime=runtime, **{k: v for k, v in d.items() if k in keys})


def _size(text: str, what: str) -> int:
    try:
        return len(text.encode())
    except UnicodeEncodeError:              # JSON can carry half a surrogate pair; no file can
        raise BundleRejected(f"{what}: contents must be valid Unicode text") from None


def path_clash(files) -> str | None:
    """A path that is also the directory of another one, such as `a.sol` next to `a.sol/b.sol`."""
    for path in files:
        parts = path.split("/")
        for i in range(1, len(parts)):
            if "/".join(parts[:i]) in files:
                return "/".join(parts[:i])
    return None


def _check_files(files: dict[str, str], max_bytes: int, max_files: int, what: str,
                 path_ok: re.Pattern = _PATH_OK) -> None:
    if not files:
        raise BundleRejected(f"{what} is empty")
    if len(files) > max_files:
        raise BundleRejected(f"{what} has more than {max_files} files")
    total = 0
    for path, text in files.items():
        if not isinstance(path, str) or not isinstance(text, str):
            raise BundleRejected(f"{what}: paths and contents must be strings")
        if not path_ok.match(path) or ".." in path.split("/") or path.startswith("/") or "//" in path:
            raise BundleRejected(f"{what}: illegal path {path[:MAX_PATH_CHARS]!r}")
        if len(path) > MAX_PATH_CHARS:
            raise BundleRejected(f"{what}: a path is longer than {MAX_PATH_CHARS} characters")
        total += _size(text, what)
    clash = path_clash(files)
    if clash:
        raise BundleRejected(f"{what}: {clash!r} is both a file and a directory")
    if total > max_bytes:
        raise BundleRejected(f"{what} is larger than {max_bytes} bytes")


def check_bundle(bundle: dict[str, str]) -> None:
    _check_files(bundle, MAX_BUNDLE_BYTES, MAX_BUNDLE_FILES, "bundle")
    if "Exploit.sol" not in bundle:
        raise BundleRejected("bundle must contain Exploit.sol")


def assemble(ws: str, snapshot: dict[str, str], bundle: dict[str, str], spec: dict) -> None:
    """Writes the workspace. Snapshot files land under src/, bundle files under exploit/."""
    try:
        _check_files(snapshot, MAX_SNAPSHOT_BYTES, 256, "snapshot")
    except BundleRejected as exc:        # a bad snapshot is the task's fault, not the miner's
        raise ValueError(str(exc)) from None
    check_bundle(bundle)
    if "Setup.sol" not in snapshot:
        raise ValueError("snapshot must contain Setup.sol")
    taken = {os.path.basename(p) for p in snapshot}
    if "Exploit.sol" in taken:
        raise ValueError("snapshot must not contain a file named Exploit.sol")
    clash = sorted(p for p in bundle if os.path.basename(p) in taken)
    if clash:
        raise BundleRejected(f"bundle file names collide with the snapshot: {clash}")
    for sub, files in (("src", snapshot), ("exploit", bundle)):
        for path, text in files.items():
            dest = os.path.join(ws, sub, path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w") as fh:
                fh.write(text)
    with open(os.path.join(ws, "foundry.toml"), "w") as fh:
        fh.write(FOUNDRY_TOML)
    with open(os.path.join(ws, "spec.json"), "w") as fh:
        json.dump(spec, fh)


def docker_available(image: str = IMAGE) -> bool:
    if not shutil.which("docker"):
        return False
    p = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
    return p.returncode == 0


def pick_runtime(runtime: str, domain: str, image: str) -> str:
    """What `auto` means here: Docker whenever it is installed.

    A Docker that is installed but does not answer is an outage, and raises. Without Docker at all, EVM
    code may still run on the host, because there it is only ever EVM bytecode on a throwaway chain. A C
    target is native code from a stranger: it runs on the host only when `local` is asked for by name.
    """
    if runtime != "auto":
        return runtime
    if docker_available(image):
        return "docker"
    if shutil.which("docker"):
        raise SandboxUnavailable(f"Docker is installed, but it does not answer or has no image {image}")
    if domain != "evm":
        raise SandboxUnavailable(f"the {domain} sandbox needs Docker and the image {image}")
    return "local"


_CHILD_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "REPROOF_CC", "REPROOF_SYMBOLIZER")


def child_env() -> dict[str, str]:
    """The environment of an oracle that runs on the host: what its toolchain needs, and no credentials."""
    return {k: os.environ[k] for k in _CHILD_ENV if k in os.environ}


def _docker_cmd(ws: str, name: str, image: str, docker_runtime: str | None) -> list[str]:
    cmd = ["docker", "run", "--rm", "--name", name,
           "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--memory", "2g", "--memory-swap", "2g", "--cpus", "2", "--pids-limit", "512",
           "--read-only", "--tmpfs", "/tmp:rw,size=256m",
           "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{ws}:/ws"]
    if docker_runtime:
        cmd += ["--runtime", docker_runtime]
    return cmd + [image, "/ws"]


def _run_oracle(domain: str, assemble_fn, oracle: str, snapshot: dict[str, str], bundle: dict[str, str], spec: dict, *,
                runtime: str, timeout: int, image: str, docker_runtime: str | None, keep_dir: str | None,
                rejected_fault: str | None = None) -> RunResult:
    """Assembles a workspace with `assemble_fn` and runs `oracle` on it, in `image` or on the host."""
    try:
        runtime = pick_runtime(runtime, domain, image)
    except SandboxUnavailable as exc:
        return RunResult(ok=False, reproduced=False, stage="no_sandbox", error=str(exc), fault="oracle", runtime=runtime)
    docker_runtime = docker_runtime or os.environ.get("REPROOF_DOCKER_RUNTIME") or None
    ws = tempfile.mkdtemp(prefix="reproof-ws-")
    os.chmod(ws, 0o755)
    try:
        try:
            assemble_fn(ws, snapshot, bundle, spec)
        except BundleRejected as exc:
            return RunResult(ok=True, reproduced=False, stage="rejected", error=str(exc), fault=rejected_fault,
                             runtime=runtime)
        name = f"reproof-{uuid.uuid4().hex[:12]}"
        cmd = _docker_cmd(ws, name, image, docker_runtime) if runtime == "docker" else [sys.executable, oracle, ws]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                                  env=None if runtime == "docker" else child_env())
        except subprocess.TimeoutExpired:
            if runtime == "docker":
                subprocess.run(["docker", "kill", name], capture_output=True)
            return RunResult(ok=True, reproduced=False, stage="timeout", error=f"exceeded {timeout}s", runtime=runtime)
        path = os.path.join(ws, "result.json")
        if not os.path.exists(path):
            return RunResult(ok=False, reproduced=False, stage="oracle_fault",
                             error=("no result: " + (proc.stderr or proc.stdout)[-800:]), runtime=runtime)
        with open(path) as fh:
            return RunResult.from_json(json.load(fh), runtime)
    finally:
        if keep_dir:
            shutil.copytree(ws, keep_dir, dirs_exist_ok=True)
        shutil.rmtree(ws, ignore_errors=True)


def run_evm(snapshot: dict[str, str], bundle: dict[str, str], spec: dict, *, runtime: str = "auto",
            timeout: int = 240, image: str = IMAGE, docker_runtime: str | None = None,
            keep_dir: str | None = None) -> RunResult:
    """Re-runs `bundle` against `snapshot` and reports whether the effects in `spec` were reproduced."""
    return _run_oracle("evm", assemble, ORACLE, snapshot, bundle, spec, runtime=runtime, timeout=timeout, image=image,
                       docker_runtime=docker_runtime, keep_dir=keep_dir)


# ---------------------------------------------------------------- C memory safety

C_BUNDLE_FILE = "poc.b64"
C_HARNESS = "harness.c"


def decode_c_poc(text: str) -> bytes:
    """Decodes a C bundle's poc.b64 (whitespace allowed) or raises BundleRejected."""
    compact = "".join(text.split())
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BundleRejected(f"poc.b64 is not valid base64: {exc}")
    if len(raw) > MAX_POC_BYTES:
        raise BundleRejected(f"PoC input is larger than {MAX_POC_BYTES} bytes")
    return raw


def check_c_bundle(bundle: dict[str, str]) -> None:
    """A C bundle is data only: exactly one file, poc.b64, the base64 of the raw PoC input.

    The harness belongs to the snapshot (src/harness.c with LLVMFuzzerTestOneInput) and the
    driver to the oracle, so nothing a miner sends is ever compiled; see c_oracle.py for why.
    """
    if not isinstance(bundle, dict) or not bundle:
        raise BundleRejected("bundle is empty")
    if set(bundle) != {C_BUNDLE_FILE}:
        raise BundleRejected(f"bundle must contain exactly one file, {C_BUNDLE_FILE}; got {sorted(map(str, bundle))}")
    text = bundle[C_BUNDLE_FILE]
    if not isinstance(text, str):
        raise BundleRejected("bundle: paths and contents must be strings")
    if _size(text, "bundle") > MAX_BUNDLE_BYTES:
        raise BundleRejected(f"bundle is larger than {MAX_BUNDLE_BYTES} bytes")
    decode_c_poc(text)


def assemble_c(ws: str, snapshot: dict[str, str], bundle: dict[str, str], spec: dict) -> None:
    """Writes the workspace. Snapshot .c/.h files land under src/, the PoC under exploit/poc.b64."""
    try:
        _check_files(snapshot, MAX_SNAPSHOT_BYTES, 256, "snapshot", _C_PATH_OK)
    except BundleRejected as exc:        # a bad snapshot is the task's fault, not the miner's
        raise ValueError(str(exc)) from None
    if C_HARNESS not in snapshot:
        raise ValueError(f"snapshot must contain {C_HARNESS}")
    check_c_bundle(bundle)
    for path, text in snapshot.items():
        dest = os.path.join(ws, "src", path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w") as fh:
            fh.write(text)
    os.makedirs(os.path.join(ws, "exploit"), exist_ok=True)
    with open(os.path.join(ws, "exploit", C_BUNDLE_FILE), "w") as fh:
        fh.write(bundle[C_BUNDLE_FILE])
    with open(os.path.join(ws, "spec.json"), "w") as fh:
        json.dump(spec, fh)


def run_c(snapshot: dict[str, str], bundle: dict[str, str], spec: dict, *, runtime: str = "auto",
          timeout: int = 240, image: str = C_IMAGE, docker_runtime: str | None = None,
          keep_dir: str | None = None) -> RunResult:
    """Feeds the bundle's PoC input to the snapshot's harness under ASan and UBSan, `spec["runs"]` times
    (default 3), and reports whether every run died with the sanitizer crash the spec describes.

    The local runtime uses the host's clang and llvm-symbolizer. A malformed bundle is rejected before
    anything runs (stage "rejected", fault "miner"); a target that does not build is an oracle fault.
    """
    return _run_oracle("c", assemble_c, C_ORACLE, snapshot, bundle, spec, runtime=runtime, timeout=timeout, image=image,
                       docker_runtime=docker_runtime, keep_dir=keep_dir, rejected_fault="miner")


# ---------------------------------------------------------------- dispatch

RUNNERS = {"evm": run_evm, "c": run_c}
IMAGES = {"evm": IMAGE, "c": C_IMAGE}


def run_poc(domain: str, snapshot: dict[str, str], bundle: dict[str, str], spec: dict, *, runtime: str = "auto",
            timeout: int = 240, image: str | None = None, docker_runtime: str | None = None,
            keep_dir: str | None = None) -> RunResult:
    """Runs the oracle of `domain` ("evm" or "c"); `image` defaults to that domain's image."""
    if domain not in RUNNERS:
        raise ValueError(f"unknown domain {domain!r}; known: {sorted(RUNNERS)}")
    return RUNNERS[domain](snapshot, bundle, spec, runtime=runtime, timeout=timeout,
                           image=image or IMAGES[domain], docker_runtime=docker_runtime, keep_dir=keep_dir)
