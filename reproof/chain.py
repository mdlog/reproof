"""Everything Reproof needs from the Bittensor chain, in one place (SDK v11).

Reads: who is registered on the subnet, where each miner serves, who holds a
validator permit. Writes: register a hotkey, publish an endpoint, set weights.
Miner-validator traffic does not go through the chain; see `net.py`.
"""
from __future__ import annotations

import socket
import time
from dataclasses import dataclass

import bittensor as bt


@dataclass(frozen=True)
class Peer:
    uid: int
    hotkey: str
    endpoint: str | None        # "ip:port" published with serve_axon, or None
    validator_permit: bool
    stake: float                # total stake on this subnet, in the subnet's alpha
    incentive: float
    dividends: float
    last_update: int = 0        # block of this neuron's last weight submission (its registration block before that)


class ChainError(RuntimeError):
    pass


# What a coldkey keeps beyond the registration price: the fees of the registration and of publishing the endpoint.
REGISTRATION_MARGIN_TAO = 0.01
REGISTER_ATTEMPTS = 4           # a submission the SDK refused to send ("submit again") is retried


def _ok(result, what: str):
    if not result.success:
        raise ChainError(f"{what} failed: {result.message}")
    return result


class Chain:
    def __init__(self, network: str = "local", *, persistent: bool = False):
        self.network = network
        # persistent: a long-running neuron keeps retrying the RPC connection instead of raising.
        self.client = bt.SyncClient(network, retry_forever=persistent)

    def close(self) -> None:
        self.client.close()

    # --- reads ---------------------------------------------------------------

    @property
    def block(self) -> int:
        return self.client.block

    def metagraph(self, netuid: int):
        return self.client.subnets.metagraph(netuid)

    def peers(self, netuid: int) -> tuple[list[Peer], str]:
        """Every registered neuron, and the subnet owner's hotkey."""
        mg = self.metagraph(netuid)
        peers = [Peer(uid=n.uid, hotkey=n.hotkey, endpoint=n.axon or None, validator_permit=bool(n.validator_permit),
                      stake=float(n.total_stake.alpha), incentive=float(n.incentive), dividends=float(n.dividends),
                      last_update=int(n.last_update))
                 for n in mg]
        return peers, mg.owner_hotkey

    def hyperparameters(self, netuid: int) -> dict:
        hp = self.client.subnets.subnet_hyperparameters(netuid)
        return dict(hp) if isinstance(hp, dict) else {k: getattr(hp, k) for k in dir(hp) if not k.startswith("_")}

    def uid_of(self, netuid: int, hotkey: str) -> int | None:
        return self.client.neurons.uid(hotkey, netuid)

    # --- writes --------------------------------------------------------------

    def registration_cost(self, netuid: int) -> float:
        """What registering a hotkey on the subnet costs right now, in TAO."""
        rao = self.client.query(bt.storage.SubtensorModule.Burn, [netuid])
        return int(getattr(rao, "value", rao)) / 1e9

    def register(self, netuid: int, wallet, *, log=print, poll_s: float = 60.0) -> int:
        """Registers the wallet's hotkey (paid by its coldkey) unless it already has a UID. Returns the UID.

        On a new subnet the price starts near the subnet's own registration cost, halves every
        `burn_half_life` blocks and goes up again with each registration. While the coldkey cannot pay it,
        this waits for the price to come down: an attempt that fails on chain still costs its fee.
        """
        hotkey = wallet.hotkey.ss58_address
        uid = self.uid_of(netuid, hotkey)
        if uid is not None:
            return uid
        coldkey = wallet.coldkeypub.ss58_address
        while True:
            cost, balance = self.registration_cost(netuid), float(self.client.balances.get(coldkey).tao)
            if cost + REGISTRATION_MARGIN_TAO <= balance:
                break
            log(f"registration on subnet {netuid} costs {cost:.4f} TAO and coldkey {coldkey} holds {balance:.4f}; "
                f"waiting until it holds {cost + REGISTRATION_MARGIN_TAO:.4f} (send it test TAO) or the price comes down")
            time.sleep(poll_s)
        # Ask for the coldkey password now, before a transaction exists. The SDK builds a shielded
        # registration for a window of a few blocks; a password typed after that let it expire, and SDK
        # 11.3.11 then refuses to broadcast it ("... nothing was broadcast — submit again"). unlock_coldkey
        # keeps the key in memory; reading wallet.coldkey would decrypt, and prompt, again at signing time.
        unlock = getattr(wallet, "unlock_coldkey", None)
        if callable(unlock):
            unlock()
        for attempt in range(1, REGISTER_ATTEMPTS + 1):
            if self.client.is_fast_blocks():
                # The SDK sends registrations through the MEV shield, whose inner transaction lives for 8 blocks.
                # On a 0.25 s development chain finality lags by about that much and the submission expires,
                # so use the plain call there. Real networks take the shielded path below.
                call = bt.calls.SubtensorModule.burned_register(netuid=netuid, hotkey=hotkey)
                result = self.client.submit_call(call, wallet, shielded=False)
            else:
                result = self.client.execute(bt.BurnedRegister(netuid=netuid), wallet)
            if result.success:
                break
            if "submit again" not in (result.message or "") or attempt == REGISTER_ATTEMPTS:
                _ok(result, "burned_register")
            log(f"registration not sent ({result.message}); trying again ({attempt}/{REGISTER_ATTEMPTS - 1})")
            time.sleep(min(poll_s, 12.0))
            if (uid := self.uid_of(netuid, hotkey)) is not None:
                return uid
        uid = self.uid_of(netuid, hotkey)
        if uid is None:
            raise ChainError("registration was accepted but the hotkey has no UID")
        return uid

    def serve(self, netuid: int, wallet, ip: str, port: int) -> bool:
        """Publishes ip:port for the wallet's hotkey. Returns False if the same endpoint is already on chain."""
        me = self.metagraph(netuid).by_hotkey(wallet.hotkey.ss58_address)
        if me is not None and me.axon == f"{ip}:{port}":
            return False
        _ok(self.client.execute(bt.ServeAxon(netuid=netuid, ip=ip, port=port), wallet), "serve_axon")
        return True

    def set_weights(self, netuid: int, wallet, weights: dict[int, float]):
        """Signed by the hotkey. The SDK picks plain weights or a timelocked commit, whichever the subnet runs."""
        weights = {int(uid): float(w) for uid, w in weights.items() if w > 0.0}
        if not weights:
            raise ChainError("no positive weight to set")
        return _ok(self.client.execute(bt.SetWeights(netuid=netuid, weights=weights), wallet), "set_weights")


def outbound_ip() -> str:
    """The address this machine uses for outbound traffic (no packet is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    finally:
        s.close()
