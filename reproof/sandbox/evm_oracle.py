#!/usr/bin/env python3
"""Validator-owned EVM oracle. Standard library only; runs inside the sandbox.

    evm_oracle.py WORKSPACE

    WORKSPACE/
      foundry.toml   written by the runner (pinned solc, offline, no ffi)
      src/           pinned target snapshot; must define `contract Setup` in src/Setup.sol
      exploit/       miner bundle; must define `contract Exploit` in exploit/Exploit.sol
                     with `function run(address setup) external payable`
      spec.json      validator-owned run parameters and the effects to check
      result.json    written by this script

The miner's code is only ever compiled by solc and executed as EVM bytecode on a
throwaway anvil chain. It never runs as a process, and it cannot reach Foundry
cheatcodes: the exploit runs in ordinary transactions on a node, not inside
`forge test`. Reproduction is decided here from chain state read before and
after the exploit, never from anything the exploit asserts about itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

ZERO = "0x" + "00" * 20
BALANCE_OF = "70a08231"  # balanceOf(address)
RUN_SIG = "run(address)"
MAX_INITCODE_BYTES = 49152  # EIP-3860: no chain deploys a contract with more creation code than this


class OracleError(Exception):
    """Infrastructure or task fault: not the miner's doing."""


class MinerFault(Exception):
    """The submitted bundle failed (does not compile, reverts, wrong shape)."""


# ---------------------------------------------------------------- json-rpc

class Rpc:
    def __init__(self, port: int):
        self.url = f"http://127.0.0.1:{port}"
        self._id = 0

    def call(self, method: str, *params, timeout: float = 60.0):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": list(params)}).encode()
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            out = json.loads(resp.read())
        if "error" in out:
            raise RuntimeError(f"{method}: {out['error'].get('message', out['error'])}")
        return out["result"]

    def balance(self, addr: str) -> int:
        return int(self.call("eth_getBalance", addr, "latest"), 16)

    def eth_call(self, to: str, data: str, frm: str = ZERO) -> str:
        return self.call("eth_call", {"from": frm, "to": to, "data": data}, "latest")

    def send(self, tx: dict) -> dict:
        # Gas is free on this chain, so balances move only by what the contracts transfer.
        h = self.call("eth_sendTransaction", dict(tx, gasPrice="0x0"))
        for _ in range(600):
            rcpt = self.call("eth_getTransactionReceipt", h)
            if rcpt is not None:
                return rcpt
            time.sleep(0.05)
        raise OracleError("transaction was not mined")


def send_for_miner(rpc: Rpc, tx: dict) -> dict:
    """Sends a transaction that carries the miner's code. If the node refuses or drops it and still
    answers other calls, the bundle is at fault; otherwise a miner could turn any failing PoC into a fault
    of the sandbox, which nobody is scored on."""
    try:
        return rpc.send(tx)
    except (RuntimeError, OracleError) as exc:
        try:
            rpc.call("eth_chainId", timeout=5.0)
        except Exception:
            raise exc from None
        raise MinerFault(f"the chain did not accept the exploit's transaction: {exc}") from None


def enc_addr(a: str) -> str:
    return a.lower().replace("0x", "").rjust(64, "0")


def dec_addr(word: str) -> str:
    h = word.replace("0x", "")
    if len(h) < 64:
        raise OracleError("getter returned no data")
    return "0x" + h[24:64]


def dec_uint(word: str) -> int:
    h = word.replace("0x", "")
    return int(h[:64], 16) if h else 0


# ---------------------------------------------------------------- build

def artifact(ws: str, file: str, contract: str) -> dict:
    path = os.path.join(ws, "out", file, f"{contract}.json")
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path) as fh:
        return json.load(fh)


def forge_build(ws: str, paths: list[str], timeout: int) -> tuple[bool, str]:
    env = dict(os.environ, FOUNDRY_DISABLE_NIGHTLY_WARNING="1", NO_COLOR="1")
    try:
        p = subprocess.run(["forge", "build", "--root", ws, *paths], capture_output=True, text=True,
                           timeout=timeout, env=env, cwd=ws)
    except subprocess.TimeoutExpired:
        return False, "forge build timed out"
    return p.returncode == 0, (p.stdout + p.stderr)[-4000:]


# ---------------------------------------------------------------- anvil

def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_anvil(port: int, gas_limit: int) -> subprocess.Popen:
    cmd = ["anvil", "--host", "127.0.0.1", "--port", str(port), "--accounts", "2",
           "--balance", "1000000", "--gas-price", "0", "--block-base-fee-per-gas", "0",
           "--gas-limit", str(gas_limit), "--chain-id", "31337", "--hardfork", "cancun",
           "--timestamp", "1767225600", "--silent"]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_ready(rpc: Rpc, proc: subprocess.Popen, seconds: float = 20.0) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if proc.poll() is not None:
            raise OracleError("anvil exited during start")
        try:
            rpc.call("eth_chainId", timeout=2.0)
            return
        except Exception:
            time.sleep(0.1)
    raise OracleError("anvil did not start")


# ---------------------------------------------------------------- effects

class Observer:
    """Reads the chain state that the effects refer to."""

    def __init__(self, rpc: Rpc, setup: str, setup_ids: dict[str, str]):
        self.rpc, self.setup, self.ids = rpc, setup, setup_ids

    def getter(self, sig: str) -> str:
        if sig not in self.ids:
            raise OracleError(f"Setup has no getter {sig}")
        return dec_addr(self.rpc.eth_call(self.setup, "0x" + self.ids[sig]))

    def erc20(self, token: str, who: str) -> int:
        return dec_uint(self.rpc.eth_call(token, "0x" + BALANCE_OF + enc_addr(who)))

    def observe(self, effect: dict, eoa: str, exploit: str) -> dict:
        kind = effect["kind"]
        if kind == "eth_profit":
            return {"attacker_wei": self.rpc.balance(eoa) + (self.rpc.balance(exploit) if exploit != ZERO else 0)}
        if kind == "erc20_profit":
            token = self.getter(effect["token_getter"])
            held = self.erc20(token, eoa) + (self.erc20(token, exploit) if exploit != ZERO else 0)
            return {"attacker_tokens": held}
        if kind == "eth_drained":
            return {"victim_wei": self.rpc.balance(self.getter(effect["of_getter"]))}
        if kind == "erc20_drained":
            return {"victim_tokens": self.erc20(self.getter(effect["token_getter"]), self.getter(effect["of_getter"]))}
        if kind == "storage_changed":
            word = self.rpc.call("eth_getStorageAt", self.getter(effect["of_getter"]), effect["slot"], "latest")
            return {"word": word}
        if kind == "predicate":
            sig = effect.get("sig", "effect(address,address)")
            if sig not in self.ids:
                raise OracleError(f"Setup has no predicate {sig}")
            out = self.rpc.eth_call(self.setup, "0x" + self.ids[sig] + enc_addr(eoa) + enc_addr(exploit))
            return {"true": dec_uint(out) == 1}
        raise OracleError(f"unknown effect kind {kind}")


def judge(effect: dict, before: dict, after: dict) -> tuple[bool, bool]:
    """Returns (held_before, held_after). An effect that already holds before the exploit proves nothing."""
    kind = effect["kind"]
    if kind == "eth_profit":
        return False, after["attacker_wei"] - before["attacker_wei"] >= int(effect["min_wei"])
    if kind == "erc20_profit":
        return False, after["attacker_tokens"] - before["attacker_tokens"] >= int(effect["min"])
    if kind == "eth_drained":
        cap = int(effect.get("max_remaining_wei", "0"))
        return before["victim_wei"] <= cap, after["victim_wei"] <= cap
    if kind == "erc20_drained":
        cap = int(effect.get("max_remaining", "0"))
        return before["victim_tokens"] <= cap, after["victim_tokens"] <= cap
    if kind == "storage_changed":
        return False, after["word"] != before["word"]
    if kind == "predicate":
        return before["true"], after["true"]
    raise OracleError(f"unknown effect kind {kind}")


# ---------------------------------------------------------------- trace signature

def trace_signature(rpc: Rpc, tx_hashes: list[str], labels: dict[str, str]) -> str:
    """Order-preserving set of state-changing call shapes made by the exploit.

    Source formatting, identifier names and loop counts do not change it, so
    byte-different copies of the same attack share one signature. It is a
    best-effort duplicate detector, not a proof of independence.
    """
    seen: list[str] = []
    anon: dict[str, str] = {}

    def label(addr: str | None) -> str:
        a = (addr or "").lower()
        if a in labels:
            return labels[a]
        if a not in anon:
            anon[a] = f"C{len(anon)}"
        return anon[a]

    def walk(frame: dict) -> None:
        typ = frame.get("type", "CALL")
        if typ == "STATICCALL":
            return
        shape = f"{typ}:{label(frame.get('to'))}:{(frame.get('input') or '0x')[2:10] if not typ.startswith('CREATE') else ''}"
        if shape not in seen:
            seen.append(shape)
        for sub in frame.get("calls") or []:
            walk(sub)

    for h in tx_hashes:
        try:
            walk(rpc.call("debug_traceTransaction", h, {"tracer": "callTracer"}))
        except Exception:
            seen.append(f"untraced:{len(seen)}")
    return hashlib.sha256("|".join(seen).encode()).hexdigest()


# ---------------------------------------------------------------- main

def run(ws: str, res: dict) -> dict:
    t0 = time.time()
    with open(os.path.join(ws, "spec.json")) as fh:
        spec = json.load(fh)
    effects = spec["effects"]
    gas_limit = int(spec.get("gas_limit", 25_000_000))
    res.update({"ok": True, "reproduced": False, "stage": "build_snapshot", "error": None, "effects": []})

    ok, log = forge_build(ws, ["src"], int(spec.get("build_timeout_s", 120)))
    if not ok:
        raise OracleError("snapshot does not compile: " + log[-1500:])
    # Read the fixture's artifact now, while out/ holds nothing but the pinned snapshot.
    # The miner's files are compiled afterwards and can no longer stand in for it.
    setup_art = artifact(ws, "Setup.sol", "Setup")
    res["stage"] = "build_exploit"
    if not os.path.exists(os.path.join(ws, "exploit", "Exploit.sol")):
        raise MinerFault("bundle has no exploit/Exploit.sol")
    ok, log = forge_build(ws, [], int(spec.get("build_timeout_s", 120)))
    if not ok:
        raise MinerFault("exploit does not compile: " + log[-1500:])
    try:
        exploit_art = artifact(ws, "Exploit.sol", "Exploit")
    except FileNotFoundError:
        raise MinerFault("exploit/Exploit.sol does not define contract Exploit")
    exploit_ids = exploit_art.get("methodIdentifiers", {})
    if RUN_SIG not in exploit_ids:
        raise MinerFault("Exploit has no run(address)")
    exploit_code = exploit_art["bytecode"]["object"]
    if "__$" in exploit_code:
        raise MinerFault("Exploit needs library linking, which is not supported")
    size = len(exploit_code.removeprefix("0x")) // 2
    if size > MAX_INITCODE_BYTES:
        raise MinerFault(f"Exploit has {size} bytes of creation code; a chain accepts at most {MAX_INITCODE_BYTES}")

    port = free_port()
    anvil = start_anvil(port, 30_000_000)
    try:
        rpc = Rpc(port)
        wait_ready(rpc, anvil)
        deployer, eoa = rpc.call("eth_accounts")[:2]

        res["stage"] = "deploy_setup"
        rcpt = rpc.send({"from": deployer, "data": setup_art["bytecode"]["object"],
                         "value": hex(int(spec.get("setup_value_wei", "0"))), "gas": hex(gas_limit)})
        if int(rcpt["status"], 16) != 1 or not rcpt.get("contractAddress"):
            raise OracleError("Setup deployment reverted")
        setup = rcpt["contractAddress"]
        obs = Observer(rpc, setup, setup_art.get("methodIdentifiers", {}))
        rpc.call("anvil_setBalance", eoa, hex(int(spec.get("attacker_budget_wei", "0"))))

        before = [obs.observe(e, eoa, ZERO) for e in effects]

        res["stage"] = "deploy_exploit"
        rcpt = send_for_miner(rpc, {"from": eoa, "data": exploit_code, "gas": hex(gas_limit)})
        tx_hashes = [rcpt["transactionHash"]]
        gas_used = int(rcpt["gasUsed"], 16)
        if int(rcpt["status"], 16) != 1 or not rcpt.get("contractAddress"):
            raise MinerFault("Exploit constructor reverted")
        exploit = rcpt["contractAddress"]

        res["stage"] = "run"
        rcpt = send_for_miner(rpc, {"from": eoa, "to": exploit, "data": "0x" + exploit_ids[RUN_SIG] + enc_addr(setup),
                                    "value": hex(int(spec.get("run_value_wei", "0"))), "gas": hex(gas_limit)})
        tx_hashes.append(rcpt["transactionHash"])
        gas_used += int(rcpt["gasUsed"], 16)
        res["gas_used"] = gas_used
        res["exploit_reverted"] = int(rcpt["status"], 16) != 1

        res["stage"] = "effects"
        after = [obs.observe(e, eoa, exploit) for e in effects]
        all_hold = True
        for e, b, a in zip(effects, before, after):
            held_before, held_after = judge(e, b, a)
            if held_before:
                raise OracleError(f"effect {e['kind']} already holds before the exploit; the task is broken")
            res["effects"].append({"kind": e["kind"], "held": held_after,
                                   "before": {k: str(v) for k, v in b.items()},
                                   "after": {k: str(v) for k, v in a.items()}})
            all_hold = all_hold and held_after
        res["reproduced"] = bool(effects) and all_hold
        labels = {deployer.lower(): "DEPLOYER", eoa.lower(): "EOA", exploit.lower(): "EXP", setup.lower(): "SETUP"}
        res["trace_sig"] = trace_signature(rpc, tx_hashes, labels)
        res["stage"] = "done"
    finally:
        anvil.kill()
        try:
            anvil.wait(timeout=5)
        except Exception:
            pass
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
