"""The whole subnet on a local chain, from genesis to incentives.

    reproof localnet up        start a local subtensor chain in Docker
    reproof localnet demo      create the subnet, start miners, validate, set weights, read incentives
    reproof localnet down      stop the chain

`demo` does on a development chain exactly what happens on testnet: the owner
registers and activates the subnet, each miner registers a hotkey and publishes
its endpoint, the validator finds the miners in the metagraph, talks to them
over signed HTTP, re-runs their PoCs in the Docker sandbox and writes weights
to the chain, and the chain turns those weights into incentive. Miners run as
separate processes with their own wallets. The only thing that is local is the
money: the chain's pre-funded development account pays for everything.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

IMAGE = "ghcr.io/raofoundation/subtensor-localnet:testnet"     # the runtime deployed on testnet
CONTAINER = "reproof-localnet"
ENDPOINT = "ws://127.0.0.1:9944"
MINER_IP = "127.0.0.2"     # the chain refuses 127.0.0.1 as a served address; the rest of 127/8 is still loopback

MINERS = [                 # wallet name, policy, port
    ("miner_reference", "reference", 18091),
    ("miner_reference2", "reference", 18092),
    ("miner_lazy", "lazy_refuter", 18093),
    ("miner_slop", "slop_confirmer", 18094),
    ("miner_memorizer", "memorizer", 18095),
]


def _sh(*cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def up(slow: bool = False) -> int:
    if _sh("docker", "inspect", "-f", "{{.State.Running}}", CONTAINER).stdout.strip() == "true":
        print(f"{CONTAINER} is already running")
        return 0
    # The image's one argument is "fast blocks": True (0.25 s, the default) or False (12 s, as on real networks).
    r = _sh("docker", "run", "-d", "--rm", "--name", CONTAINER, "-p", "127.0.0.1:9944:9944",
            "-p", "127.0.0.1:9945:9945", IMAGE, *(["False"] if slow else []))
    if r.returncode:
        print(r.stderr.strip())
        return 1
    print(f"started {IMAGE}; waiting for blocks at {ENDPOINT}")
    import bittensor as bt
    for _ in range(90):
        try:
            client = bt.SyncClient(ENDPOINT)
            if client.block > 2:
                print(f"chain is up at block {client.block}, runtime {client.spec_version}")
                client.close()
                return 0
            client.close()
        except Exception:
            pass
        time.sleep(2)
    print("the chain did not start in time; see `docker logs reproof-localnet`")
    return 1


def down() -> int:
    _sh("docker", "stop", CONTAINER)
    return 0


def _wallet(bt, name: str, hotkey: str, path: str):
    w = bt.Wallet(name, hotkey, path=path)
    base = os.path.join(path, name)
    if not os.path.exists(os.path.join(base, "coldkeypub.txt")):
        w.create_new_coldkey(use_password=False, suppress=True)
    if not os.path.exists(os.path.join(base, "hotkeys", hotkey)):
        w.create_new_hotkey(use_password=False, suppress=True)
    return w


def demo(args) -> int:
    import bittensor as bt
    from bittensor.keyfiles import Keypair

    from .chain import Chain
    from .neurons.validator import ValidatorNeuron

    def log(msg: str) -> None:
        print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)

    work = os.path.abspath(args.dir)
    wallets, logs = os.path.join(work, "wallets"), os.path.join(work, "logs")
    state = os.path.join(work, "state-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(logs, exist_ok=True)
    chain = Chain(ENDPOINT)
    c = chain.client
    if not c.is_fast_blocks():
        log("note: this chain runs 12 s blocks; the demo will take much longer")
    alice = Keypair.create_from_uri("//Alice")      # the development account every local chain pre-funds
    record: dict = {"chain": {"endpoint": ENDPOINT, "image": IMAGE, "runtime": c.spec_version,
                              "start_block": c.block}, "steps": [], "epochs": []}

    def step(name: str, result, **extra) -> None:
        if not result.success:
            raise SystemExit(f"{name} failed: {result.message}")
        record["steps"].append({"step": name, "extrinsic": result.extrinsic_id, "block": c.block, **extra})
        log(f"{name}: ok ({result.extrinsic_id})" + ("  " + json.dumps(extra) if extra else ""))

    # 1. wallets and money
    owner = _wallet(bt, "owner", "validator", wallets)
    miners = [(_wallet(bt, name, "default", wallets), name, policy, port) for name, policy, port in MINERS[:args.miners]]
    cost = c.subnets.subnet_registration_cost()
    step("fund owner", c.execute(bt.Transfer(dest_ss58=owner.coldkeypub.ss58_address, amount_tao=float(cost.tao) + 200), alice))
    for w, name, _, _ in miners:
        step(f"fund {name}", c.execute(bt.Transfer(dest_ss58=w.coldkeypub.ss58_address, amount_tao=50), alice))

    # 2. the subnet
    registered = c.execute(bt.RegisterSubnet(), owner)
    step("register subnet", registered, lock_cost_tao=float(cost.tao))
    netuid = int(registered.data["netuid"])
    record["netuid"] = netuid
    for _ in range(60):                                  # the activation delay is counted in blocks
        result = c.execute(bt.StartCall(netuid=netuid), owner)
        if result.success:
            break
        time.sleep(2)
    step("start call", result, netuid=netuid)
    hp = chain.hyperparameters(netuid)
    record["hyperparameters"] = {k: hp[k] for k in ("tempo", "weights_rate_limit", "commit_reveal_weights_enabled",
                                                    "immunity_period", "min_allowed_weights") if k in hp}
    log(f"subnet {netuid} is active: {record['hyperparameters']}")

    # 3. miners: separate processes, each registers itself and publishes its endpoint
    procs = []
    try:
        for w, name, policy, port in miners:
            fh = open(os.path.join(logs, f"{name}.log"), "w")
            procs.append((subprocess.Popen(
                [sys.executable, "-m", "reproof.cli", "miner", "--network", ENDPOINT, "--netuid", str(netuid),
                 "--wallet", f"{name}/default", "--wallet-path", wallets, "--host", MINER_IP, "--port", str(port),
                 "--external-ip", MINER_IP, "--policy", policy, "--runtime", args.miner_runtime, "--register",
                 "--refresh", "5"], stdout=fh, stderr=subprocess.STDOUT), fh, name))
            time.sleep(1.0)                              # the burn price moves with every registration
        wanted = {w.hotkey.ss58_address: (name, policy) for w, name, policy, _ in miners}
        deadline = time.time() + 180
        while True:
            peers, owner_hotkey = chain.peers(netuid)
            serving = {p.hotkey for p in peers if p.endpoint}
            dead = [name for proc, _, name in procs if proc.poll() is not None]
            if dead:
                raise SystemExit(f"miner process exited early: {dead}; see {logs}")
            if set(wanted) <= serving:
                break
            if time.time() > deadline:
                raise SystemExit(f"only {len(serving & set(wanted))}/{len(wanted)} miners are serving; see {logs}")
            time.sleep(2)
        roster = {p.uid: {"hotkey": p.hotkey, "endpoint": p.endpoint,
                          "role": "validator (subnet owner)" if p.hotkey == owner.hotkey.ss58_address
                          else "miner: " + wanted[p.hotkey][1]} for p in peers}
        record["roster"] = roster
        for uid, row in sorted(roster.items()):
            log(f"uid {uid}: {row['role']:<28} {row['endpoint'] or '-':<18} {row['hotkey']}")

        # 4. validate
        intake_dir = args.intake
        if intake_dir is None:                           # sample live reports, so the run shows triage results too
            import random

            from .intake import write_examples
            intake_dir = os.path.join(state, "intake")
            write_examples(intake_dir, random.SystemRandom())
        neuron = ValidatorNeuron(network=ENDPOINT, netuid=netuid, wallet=owner, runtime=args.runtime,
                                 fanout=args.fanout, tasks_per_round=args.tasks_per_round, state_dir=state,
                                 intake_dir=intake_dir, canary_share=args.canary_share,
                                 wait_for_weights=True, log=log)
        t0 = time.time()
        for n in range(1, args.rounds + 1):
            summary = neuron.round()
            if summary.get("set_weights", {}).get("sent"):
                # The commitment is timelocked; the chain opens it by itself. Watch the incentive follow.
                event = c.wait_for_epoch(netuid, timeout=120)
                time.sleep(1.0)
                now, _ = chain.peers(netuid)
                record["epochs"].append({"round": n, "epoch_block": event.block,
                                         "validator_weights": summary["set_weights"]["weights"],
                                         "incentive": {str(p.uid): round(p.incentive, 4) for p in now},
                                         "dividends": {str(p.uid): round(p.dividends, 4) for p in now}})
                log("chain incentive after epoch at block %d: %s" % (
                    event.block, "  ".join(f"uid{p.uid}={p.incentive:.3f}" for p in now)))
        core = neuron.core

        # 5. let the last weights reach consensus, then report
        final = None
        for _ in range(args.settle_epochs):
            c.wait_for_epoch(netuid, timeout=120)
        final, _ = chain.peers(netuid)
        chain_weights = c.weights.weights(netuid)
        validator_uid = next(p.uid for p in final if p.hotkey == owner.hotkey.ss58_address)
        on_chain = chain_weights.get(validator_uid, {})
        print()
        print(f"{'uid':>3}  {'role':<28}{'tasks':>6}{'avg score':>11}{'skill':>7}{'weight set':>12}{'incentive':>11}")
        table = []
        for p in sorted(final, key=lambda p: p.uid):
            st = core.ledger.miners.get(p.hotkey)
            row = {"uid": p.uid, "role": roster[p.uid]["role"], "tasks": st.tasks if st else 0,
                   "avg_score": round(st.ema, 4) if st else None,
                   "canary_skill": round(st.canary.skill(core.params), 3) if st else None,
                   "weight_on_chain": round(float(on_chain.get(p.uid, 0.0)), 4), "incentive": round(p.incentive, 4),
                   "stake_alpha": round(p.stake, 3)}
            table.append(row)
            print(f"{p.uid:>3}  {row['role']:<28}{row['tasks']:>6}"
                  f"{row['avg_score'] if st else '-':>11}{row['canary_skill'] if st else '-':>7}"
                  f"{row['weight_on_chain']:>12.4f}{row['incentive']:>11.4f}")
        record["final"] = table
        record["oracle"] = {"runs": core.oracle_runs, "seconds": round(core.oracle_seconds, 1),
                            "seconds_per_run": round(core.oracle_seconds / max(1, core.oracle_runs), 2),
                            "runtime": args.runtime}
        record["wall_seconds"] = round(time.time() - t0, 1)
        verdict_dir = os.path.join(state, "verdicts")
        record["live_reports"] = []
        for name in sorted(os.listdir(verdict_dir)):
            with open(os.path.join(verdict_dir, name)) as fh:
                v = json.load(fh)
            v.pop("poc", None)                            # the PoC itself stays in the verdict file
            record["live_reports"].append(v)
        if record["live_reports"]:
            print("\nlive reports: " + ", ".join(f"{v['source']}={v['status']}" for v in record["live_reports"]))
        record["end_block"] = c.block
        record["state_dir"] = os.path.relpath(state)
        print(f"\noracle: {core.oracle_runs} sandbox runs, {record['oracle']['seconds_per_run']} s per run "
              f"({args.runtime}); {args.rounds} rounds in {record['wall_seconds']} s; "
              f"blocks {record['chain']['start_block']}..{record['end_block']}")
        if args.log:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "w") as fh:
                json.dump(record, fh, indent=1, default=str)
            print(f"run log: {args.log}; task log: {os.path.join(state, 'tasks.jsonl')}")
        return 0
    finally:
        for proc, fh, _ in procs:
            proc.terminate()
        for proc, fh, _ in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            fh.close()
        chain.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reproof localnet")
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("up", help="start a local chain in Docker")
    u.add_argument("--slow", action="store_true", help="12 s blocks, as on testnet and mainnet (default: 0.25 s)")
    sub.add_parser("down", help="stop it")
    d = sub.add_parser("demo", help="run the subnet end to end on the local chain")
    d.add_argument("--dir", default=".localnet", help="wallets, logs and validator state go here")
    d.add_argument("--miners", type=int, default=len(MINERS), help=f"how many of the {len(MINERS)} stock miners to start")
    d.add_argument("--rounds", type=int, default=8)
    d.add_argument("--tasks-per-round", type=int, default=6)
    d.add_argument("--fanout", type=int, default=4)
    d.add_argument("--canary-share", type=float, default=0.75)
    d.add_argument("--runtime", default="docker", choices=["auto", "local", "docker"], help="validator sandbox")
    d.add_argument("--miner-runtime", default="auto", choices=["auto", "local", "docker"], help="miners' own sandbox")
    d.add_argument("--intake", default=None, help="directory with live reports (default: samples built from the corpus)")
    d.add_argument("--settle-epochs", type=int, default=2)
    d.add_argument("--log", default="runs/localnet.json")
    args = ap.parse_args(argv)
    if args.cmd == "up":
        return up(args.slow)
    if args.cmd == "down":
        return down()
    return demo(args)


if __name__ == "__main__":
    raise SystemExit(main())
