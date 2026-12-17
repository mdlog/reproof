"""The miner neuron: registers, serves the commit-reveal protocol, publishes its endpoint.

    reproof miner --network test --netuid N --wallet COLD/HOT --port 8091

`--policy reference` is the open-source baseline. `--policy agent` adds Claude on top of it
for reports the library cannot reproduce (see reproof/miners/agent.py). The remaining policies are the
adversaries used in the published runs; they exist so anyone can check that
they earn nothing.
"""
from __future__ import annotations

import threading
import time

from ..chain import Chain, outbound_ip
from ..corpus import load_all, load_corpus
from ..miners.policies import LazyRefuter, Memorizer, ReferenceMiner, SlopConfirmer
from ..net import MinerNode, MinerServer, endpoint_is_public
from ..sandbox.runner import IMAGES, SandboxUnavailable, pick_runtime

POLICIES = ("reference", "agent", "lazy_refuter", "slop_confirmer", "memorizer")


def build_policy(name: str, runtime: str = "auto"):
    if name == "reference":
        return ReferenceMiner.from_corpus(load_all(), runtime=runtime)
    if name == "agent":
        from ..miners.agent import AgentMiner      # imports the Anthropic SDK only when asked for
        return AgentMiner(ReferenceMiner.from_corpus(load_all(), runtime=runtime), runtime=runtime)
    if name == "lazy_refuter":
        return LazyRefuter()
    if name == "slop_confirmer":
        return SlopConfirmer()
    if name == "memorizer":
        return Memorizer(load_corpus())
    raise ValueError(f"unknown policy {name!r}; choose from {', '.join(POLICIES)}")


class ValidatorSet:
    """Which callers this miner answers: hotkeys holding a validator permit, refreshed from the chain.

    The subnet owner's hotkey is always accepted. Permits are handed out at epochs, so on a new subnet
    nobody holds one for the first tempo (72 minutes on testnet), and the owner is the first validator.
    """

    def __init__(self, chain: Chain, netuid: int, node: MinerNode, min_stake: float = 0.0):
        self.chain, self.netuid, self.node, self.min_stake = chain, netuid, node, min_stake
        self.hotkeys: frozenset[str] = frozenset()

    def refresh(self) -> None:
        peers, owner_hotkey = self.chain.peers(self.netuid)
        self.hotkeys = frozenset(p.hotkey for p in peers
                                 if (p.validator_permit and p.stake >= self.min_stake) or p.hotkey == owner_hotkey)
        self.node.set_trusted(self.hotkeys)

    def __call__(self, hotkey: str) -> bool:
        return hotkey in self.hotkeys


def run(*, network: str, netuid: int, wallet, host: str, port: int, external_ip: str | None, policy: str,
        runtime: str, min_validator_stake: float, refresh_s: float, register: bool,
        stop: threading.Event | None = None, log=print) -> None:
    ip = external_ip or outbound_ip()
    if network != "local" and not endpoint_is_public(f"{ip}:{port or 1}"):   # port 0: any free port
        # Behind NAT (a home router, most cloud VMs) the outbound address is private. Validators skip
        # such endpoints, so the miner would get no tasks and say nothing about why.
        log(f"warning: {ip} is not a public address, so validators on other machines will not contact "
            f"this miner. Pass --external-ip <public address> and forward port {port} to this machine, "
            f"unless the validator runs here with --allow-private-endpoints.")
    for domain, image in IMAGES.items():
        try:
            pick_runtime(runtime, domain, image)
        except SandboxUnavailable as e:
            log(f"warning: {e}. Until that is fixed this miner cannot test a PoC for {domain} tasks")
    chain = Chain(network, persistent=True)
    hotkey = wallet.hotkey.ss58_address
    uid = chain.register(netuid, wallet, log=log) if register else chain.uid_of(netuid, hotkey)
    if uid is None:
        raise SystemExit(f"hotkey {hotkey} is not registered on subnet {netuid}; run again with --register")
    node = MinerNode(wallet, build_policy(policy, runtime), log=log)
    validators = ValidatorSet(chain, netuid, node, min_validator_stake)
    node.allow = validators
    validators.refresh()
    server = MinerServer(node, host, port).start()
    published = chain.serve(netuid, wallet, ip, server.port)
    log(f"miner uid {uid} ({policy}) hotkey {hotkey} serving {ip}:{server.port} "
        f"({'published' if published else 'already on chain'}); {len(validators.hotkeys)} validator(s) allowed")
    stop = stop or threading.Event()
    try:
        while not stop.wait(refresh_s):
            try:
                validators.refresh()
            except Exception as e:           # a dropped RPC connection must not stop the server
                log(f"metagraph refresh failed: {type(e).__name__}: {e}")
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        chain.close()
