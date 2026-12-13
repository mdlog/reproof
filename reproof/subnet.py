"""Owner-side commands for a real network.

    reproof subnet create --network test --wallet OWNER/VALIDATOR [--max-cost 5]
    reproof subnet status --network test --netuid N [--log status.jsonl]

`create` registers a subnet and activates it. Subnet registration is rate
limited for the whole network (one per 720 blocks on testnet when this was
written), so the command waits for a free slot instead of failing.
"""
from __future__ import annotations

import argparse
import json
import time


def _pause_before_retry(c) -> float:
    """Seconds to wait before the next registration attempt.

    The registration slot is shared by the whole network and on testnet it is usually taken within a
    few blocks of opening. So poll once a minute while the slot is far away and twice per block from
    two blocks before it opens. A refused attempt is rejected before inclusion and costs nothing.
    """
    import bittensor as bt

    def number(value) -> int:
        return int(getattr(value, "value", value))

    try:
        storage = bt.storage.SubtensorModule
        opens = number(c.query(storage.LastRateLimitedBlock, ["NetworkLastRegistered"])) + number(c.query(storage.NetworkRateLimit))
        blocks_left = opens - c.block
    except Exception:
        return 60.0
    return min(60.0, max(6.0, (blocks_left - 2) * 12.0))


def create(args) -> int:
    import bittensor as bt

    from .chain import Chain

    wallet = bt.Wallet(args.wallet, path=args.wallet_path) if args.wallet_path else bt.Wallet(args.wallet)
    chain = Chain(args.network)
    c = chain.client
    coldkey = wallet.coldkeypub.ss58_address
    deadline = time.time() + args.wait * 60
    try:
        while True:
            cost, balance = c.subnets.subnet_registration_cost(), c.balances.get(coldkey)
            print(f"block {c.block}: registration cost {cost}, balance of {coldkey} {balance}")
            if float(cost.tao) > args.max_cost:
                reason = f"the cost is above --max-cost {args.max_cost}; it decays back after each registration"
            elif float(balance.tao) < float(cost.tao) + 0.05:
                print(f"not enough funds: need {float(cost.tao) + 0.05:.3f} TAO including fees")
                return 1
            else:
                result = c.execute(bt.RegisterSubnet(), wallet)
                if result.success:
                    break
                reason = str(result.message)
            if time.time() > deadline:
                print(f"gave up: {reason}")
                return 1
            pause = _pause_before_retry(c)
            print(f"not registered yet ({reason}); trying again in {pause:.0f} s")
            time.sleep(pause)
        netuid = int(result.data["netuid"])
        print(f"subnet {netuid} registered in {result.extrinsic_id}; owner hotkey {wallet.hotkey.ss58_address}")
        for _ in range(120):                      # the activation delay is counted in blocks
            started = c.execute(bt.StartCall(netuid=netuid), wallet)
            if started.success:
                print(f"subnet {netuid} activated in {started.extrinsic_id}")
                break
            time.sleep(12)
        else:
            print(f"subnet {netuid} is registered but not active yet: {started.message}")
            return 1
        hp = chain.hyperparameters(netuid)
        print("hyperparameters: " + json.dumps({k: hp[k] for k in ("tempo", "weights_rate_limit", "immunity_period",
                                                                   "commit_reveal_weights_enabled") if k in hp}))
        print(f"NETUID={netuid}")
        return 0
    finally:
        chain.close()


def status(args) -> int:
    from .chain import Chain

    chain = Chain(args.network)
    try:
        c = chain.client
        peers, owner_hotkey = chain.peers(args.netuid)
        weights = c.weights.weights(args.netuid)          # {validator uid: {uid: weight}}
        block = c.block
        print(f"{args.network} subnet {args.netuid} at block {block}: {len(peers)} neurons, "
              f"burn {c.subnets.burn(args.netuid)}")
        print(f"{'uid':>3}  {'hotkey':<12}{'endpoint':<22}{'permit':>7}{'stake':>12}{'incentive':>11}{'dividends':>11}  weights received")
        rows = []
        for p in sorted(peers, key=lambda p: p.uid):
            received = {int(v): round(float(w.get(p.uid, 0.0)), 4) for v, w in weights.items() if w.get(p.uid)}
            rows.append({"uid": p.uid, "hotkey": p.hotkey, "owner": p.hotkey == owner_hotkey, "endpoint": p.endpoint,
                         "validator_permit": p.validator_permit, "stake_alpha": round(p.stake, 3),
                         "incentive": round(p.incentive, 5), "dividends": round(p.dividends, 5),
                         "last_update": p.last_update, "weights_received": received})
            print(f"{p.uid:>3}  {p.hotkey[:10] + ('*' if p.hotkey == owner_hotkey else ''):<12}{p.endpoint or '-':<22}"
                  f"{'yes' if p.validator_permit else 'no':>7}{p.stake:>12.3f}{p.incentive:>11.4f}{p.dividends:>11.4f}  "
                  + (", ".join(f"from uid {v}: {w}" for v, w in received.items()) or "-"))
        print("* subnet owner's hotkey")
        if args.log:
            with open(args.log, "a") as fh:
                fh.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "network": args.network,
                                     "netuid": args.netuid, "block": block, "neurons": rows}) + "\n")
        return 0
    finally:
        chain.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reproof subnet")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cr = sub.add_parser("create", help="register a subnet and activate it (signed by the owner's coldkey)")
    cr.add_argument("--network", default="test")
    cr.add_argument("--wallet", required=True, help="OWNER_COLDKEY/HOTKEY; the hotkey becomes the subnet owner's hotkey (UID 0)")
    cr.add_argument("--wallet-path", default=None)
    cr.add_argument("--max-cost", type=float, default=5.0, help="do not pay more than this many TAO for the registration")
    cr.add_argument("--wait", type=float, default=180.0, help="minutes to keep trying when the network-wide rate limit is hit")
    st = sub.add_parser("status", help="who is on the subnet, what weights they got, what the chain pays them")
    st.add_argument("--network", default="test")
    st.add_argument("--netuid", type=int, required=True)
    st.add_argument("--log", default=None, help="append the snapshot to this JSON-lines file")
    args = ap.parse_args(argv)
    return create(args) if args.cmd == "create" else status(args)


if __name__ == "__main__":
    raise SystemExit(main())
