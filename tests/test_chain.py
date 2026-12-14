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


class FlakyClient(FakeClient):
    """Refuses the first `refusals` submissions the way SDK 11.3.11 does when a shielded call would expire."""

    def __init__(self, refusals, **kw):
        super().__init__([500_000], balance_tao=0.05, **kw)
        self.refusals, self.events = refusals, []

    def execute(self, intent, wallet):
        self.events.append("execute")
        if self.refusals:
            self.refusals -= 1
            self.attempts += 1
            return SimpleNamespace(success=False, message="the shielded transaction would expire before its carrier "
                                                          "could land; nothing was broadcast — submit again")
        return super().execute(intent, wallet)


class UnlockingWallet(SimpleNamespace):
    def unlock_coldkey(self):
        self.events.append("unlock")
        return "keypair"


def test_register_unlocks_the_coldkey_before_building_the_transaction_and_retries_a_refusal():
    client = FlakyClient(refusals=2)
    wallet = UnlockingWallet(hotkey=WALLET.hotkey, coldkeypub=WALLET.coldkeypub, events=client.events)
    logs = []
    assert chain_with(client).register(709, wallet, log=logs.append, poll_s=0) == 7
    assert client.events[0] == "unlock" and client.events.count("execute") == 3
    assert len(logs) == 2 and "trying again" in logs[0]


def test_register_gives_up_after_repeated_refusals():
    import pytest
    from reproof.chain import ChainError
    client = FlakyClient(refusals=10)
    with pytest.raises(ChainError, match="submit again"):
        chain_with(client).register(709, WALLET, log=lambda m: None, poll_s=0)
    assert client.attempts == 4
