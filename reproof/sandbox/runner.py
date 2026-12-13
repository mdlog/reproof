"""Runs the EVM oracle on a (snapshot, bundle) pair, in Docker or directly on the host.

The Docker runtime is what a validator uses: no network, dropped capabilities,
memory, CPU, pid and time budgets, and optionally the gVisor runtime (`runsc`).
The local runtime runs the same oracle script with the host's forge and anvil;
it exists for development, tests and the miner's own pre-flight check.
"""
from __future__ import annotations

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

MAX_BUNDLE_BYTES = 256 * 1024
MAX_BUNDLE_FILES = 16
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
_PATH_OK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.sol$")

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


def _check_files(files: dict[str, str], max_bytes: int, max_files: int, what: str) -> None:
    if not files:
        raise BundleRejected(f"{what} is empty")
    if len(files) > max_files:
        raise BundleRejected(f"{what} has more than {max_files} files")
    total = 0
    for path, text in files.items():
        if not isinstance(path, str) or not isinstance(text, str):
            raise BundleRejected(f"{what}: paths and contents must be strings")
        if not _PATH_OK.match(path) or ".." in path.split("/") or path.startswith("/") or "//" in path:
            raise BundleRejected(f"{what}: illegal path {path!r}")
        total += len(text.encode())
    if total > max_bytes:
        raise BundleRejected(f"{what} is larger than {max_bytes} bytes")


def check_bundle(bundle: dict[str, str]) -> None:
    _check_files(bundle, MAX_BUNDLE_BYTES, MAX_BUNDLE_FILES, "bundle")
    if "Exploit.sol" not in bundle:
        raise BundleRejected("bundle must contain Exploit.sol")


def assemble(ws: str, snapshot: dict[str, str], bundle: dict[str, str], spec: dict) -> None:
    """Writes the workspace. Snapshot files land under src/, bundle files under exploit/."""
    _check_files(snapshot, MAX_SNAPSHOT_BYTES, 256, "snapshot")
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


def _docker_cmd(ws: str, name: str, image: str, docker_runtime: str | None) -> list[str]:
    cmd = ["docker", "run", "--rm", "--name", name,
           "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--memory", "2g", "--memory-swap", "2g", "--cpus", "2", "--pids-limit", "512",
           "--read-only", "--tmpfs", "/tmp:rw,size=256m",
           "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{ws}:/ws"]
    if docker_runtime:
        cmd += ["--runtime", docker_runtime]
    return cmd + [image, "/ws"]


def run_evm(snapshot: dict[str, str], bundle: dict[str, str], spec: dict, *, runtime: str = "auto",
            timeout: int = 240, image: str = IMAGE, docker_runtime: str | None = None,
            keep_dir: str | None = None) -> RunResult:
    """Re-runs `bundle` against `snapshot` and reports whether the effects in `spec` were reproduced."""
    if runtime == "auto":
        runtime = "docker" if docker_available(image) else "local"
    docker_runtime = docker_runtime or os.environ.get("REPROOF_DOCKER_RUNTIME") or None
    ws = tempfile.mkdtemp(prefix="reproof-ws-")
    os.chmod(ws, 0o755)
    try:
        try:
            assemble(ws, snapshot, bundle, spec)
        except BundleRejected as exc:
            return RunResult(ok=True, reproduced=False, stage="rejected", error=str(exc), runtime=runtime)
        name = f"reproof-{uuid.uuid4().hex[:12]}"
        cmd = _docker_cmd(ws, name, image, docker_runtime) if runtime == "docker" else [sys.executable, ORACLE, ws]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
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
