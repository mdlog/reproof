"""Chain helpers that can be checked with a fake client instead of a node."""
from types import SimpleNamespace

from reproof.chain import Chain

WALLET = SimpleNamespace(hotkey=SimpleNamespace(ss58_address="hotkey"), coldkeypub=SimpleNamespace(ss58_address="coldkey"))


class FakeClient:
    """Answers each price query with the next value of `prices_rao` (the last one repeats)."""

    def __init__(self, prices_rao, balance_tao, registered=False):
        self.prices, self.registered, self.attempts = list(prices_rao), registered, 0
        self.balances = SimpleNamespace(get=lambda address: SimpleNamespace(tao=balance_tao))
        self.neurons = SimpleNamespace(uid=lambda hotkey, netuid: 7 if self.registered else None)

    def query(self, item, params=None):
        return self.prices.pop(0) if len(self.prices) > 1 else self.prices[0]

    def is_fast_blocks(self):
        return False

    def execute(self, intent, wallet):
        self.attempts += 1
        self.registered = True
        return SimpleNamespace(success=True, message="")


def chain_with(client) -> Chain:
    chain = Chain.__new__(Chain)                  # no connection
    chain.network, chain.client = "fake", client
    return chain


def test_register_waits_until_the_coldkey_can_pay():
    client = FakeClient([977_000_000, 400_000_000, 250_000_000], balance_tao=0.2996)
    waits = []
    uid = chain_with(client).register(709, WALLET, log=waits.append, poll_s=0)
    assert uid == 7
    assert client.attempts == 1                   # nothing was sent while the price was out of reach
    assert len(waits) == 2 and "0.9770" in waits[0] and "0.4000" in waits[1]


def test_register_keeps_a_margin_for_later_fees():
    # 0.2996 would cover a price of 0.295 exactly, but then nothing is left to publish the endpoint.
    client = FakeClient([295_000_000, 280_000_000], balance_tao=0.2996)
    waits = []
    chain_with(client).register(709, WALLET, log=waits.append, poll_s=0)
    assert len(waits) == 1 and client.attempts == 1


def test_register_is_a_no_op_for_a_registered_hotkey():
    client = FakeClient([977_000_000], balance_tao=0.0, registered=True)
    assert chain_with(client).register(709, WALLET, poll_s=0) == 7
    assert client.attempts == 0
