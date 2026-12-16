"""Command line entry point.

    reproof corpus                    check every corpus case against the oracle
    reproof sim                       abstract incentive simulations
    reproof e2e                       adversarial run with the real sandbox, no chain
    reproof miner ...                 run a miner on a subnet
    reproof validator ...             run a validator on a subnet
    reproof localnet ...              full subnet lifecycle on a local chain
    reproof subnet create|status ...  register a subnet on a real network; inspect one
    reproof check submit|wait|replay  hand a report to a validator's intake; read the verdict
"""
from __future__ import annotations

import argparse
import sys


def _wallet(spec: str, path: str | None):
    import bittensor as bt
    return bt.Wallet(spec, path=path) if path else bt.Wallet(spec)


def _chain_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--network", default="test", help="finney, test, local, or a ws:// endpoint (default: test)")
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--wallet", required=True, help="COLDKEY/HOTKEY, as btcli names them")
    ap.add_argument("--wallet-path", default=None, help="wallet directory (default: ~/.bittensor/wallets)")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="reproof", description="Reproof: proof-of-exploit triage on Bittensor")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("corpus", "check the corpus"), ("sim", "incentive simulations"),
                       ("e2e", "adversarial run without a chain"), ("localnet", "subnet lifecycle on a local chain"),
                       ("subnet", "create or inspect a subnet"), ("check", "submit a report; read its verdict"),
                       ("gateway", "accept reports over HTTP; manage API keys")):
        sub.add_parser(name, help=text, add_help=False)

    m = sub.add_parser("miner", help="run a miner")
    _chain_args(m)
    m.add_argument("--host", default="0.0.0.0", help="address to listen on")
    m.add_argument("--port", type=int, default=8091)
    m.add_argument("--external-ip", default=None, help="address to publish on chain (default: this machine's outbound address)")
    m.add_argument("--policy", default="reference")
    m.add_argument("--runtime", default="auto", choices=["auto", "local", "docker"], help="sandbox the miner tests its PoCs in")
    m.add_argument("--min-validator-stake", type=float, default=0.0, help="ignore validators with less stake (alpha)")
    m.add_argument("--refresh", type=float, default=60.0, help="seconds between metagraph refreshes")
    m.add_argument("--register", action="store_true", help="register the hotkey if it has no UID (costs the subnet's burn)")

    v = sub.add_parser("validator", help="run a validator")
    _chain_args(v)
    v.add_argument("--runtime", default="docker", choices=["auto", "local", "docker"],
                   help="sandbox for miner PoCs; anything but docker runs untrusted code on this machine")
    v.add_argument("--fanout", type=int, default=4, help="miners asked per task")
    v.add_argument("--tasks-per-round", type=int, default=6)
    v.add_argument("--canary-share", type=float, default=0.75, help="share of canaries while live reports are waiting")
    v.add_argument("--pause", type=float, default=30.0, help="seconds per round")
    v.add_argument("--rounds", type=int, default=0, help="stop after this many rounds (0: run until interrupted)")
    v.add_argument("--weights-every", type=int, default=0,
                   help="minimum blocks between set_weights calls, if longer than the subnet's rate limit")
    v.add_argument("--state-dir", default="state")
    v.add_argument("--allow-private-endpoints", action="store_true", default=None,
                   help="also contact miners that publish a loopback or private address (always on for --network local)")
    v.add_argument("--intake", default=None, help="directory with live reports (see reproof/intake.py)")
    v.add_argument("--private-corpus", default=None,
                   help="directory of canary cases kept on this machine only (<dir>/<domain>/<case id>/)")
    v.add_argument("--trusted-miners", default="", metavar="HOTKEY,...",
                   help="the only miners that get a report marked restricted (default: none, such reports fail)")

    if argv and argv[0] in ("corpus", "sim", "e2e", "localnet", "subnet", "check", "gateway"):
        if argv[0] == "check":
            from .check import main as run
        elif argv[0] == "gateway":
            from .gateway import main as run
        elif argv[0] == "corpus":
            from .corpus import main as run
        elif argv[0] == "sim":
            from .sim.experiments import main as run
        elif argv[0] == "e2e":
            from .sim.e2e import main as run
        elif argv[0] == "subnet":
            from .subnet import main as run
        else:
            from .localnet import main as run
        return run(argv[1:])

    args = ap.parse_args(argv)
    wallet = _wallet(args.wallet, args.wallet_path)
    if args.cmd == "miner":
        from .neurons import miner
        miner.run(network=args.network, netuid=args.netuid, wallet=wallet, host=args.host, port=args.port,
                  external_ip=args.external_ip, policy=args.policy, runtime=args.runtime,
                  min_validator_stake=args.min_validator_stake, refresh_s=args.refresh, register=args.register,
                  log=_log)
    else:
        from .neurons.validator import ValidatorNeuron
        ValidatorNeuron(network=args.network, netuid=args.netuid, wallet=wallet, runtime=args.runtime,
                        fanout=args.fanout, tasks_per_round=args.tasks_per_round, canary_share=args.canary_share,
                        state_dir=args.state_dir, intake_dir=args.intake, weights_every_blocks=args.weights_every,
                        allow_private_endpoints=args.allow_private_endpoints, private_corpus=args.private_corpus,
                        trusted_miners=tuple(h.strip() for h in args.trusted_miners.split(",") if h.strip()),
                        log=_log).run(pause_s=args.pause, max_rounds=args.rounds)
    return 0


def _log(msg: str) -> None:
    import time
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
