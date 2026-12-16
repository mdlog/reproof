---
title: Testnet deployment
description: Where subnet 709 lives on Bittensor testnet, who its neurons are, and how to inspect it yourself.
---

Reproof runs on Bittensor testnet as **subnet 709**. Everything on this page can be checked against the chain.

## Network

| Parameter | Value |
|---|---|
| Network | Bittensor testnet (`--network test`) |
| Netuid | 709 |
| RPC endpoint | `wss://test.finney.opentensor.ai:443` |
| Registered | 13 December 2026, extrinsic `8651379-0006` |
| Activated | extrinsic `8651382-0007` |
| Block time | 12 seconds |
| Tempo (epoch) | 360 blocks, about 72 minutes |
| Weight rate limit | 100 blocks, about 20 minutes |
| Registration burn | τ0.0005 at block 8664606 (15 December 2026). Each registration multiplies it by 1.26, and it halves every 360 blocks towards that floor |

Run `btcli subnets show 709 --network test` for the current burn before you register.

## Neurons

The validator is the subnet owner's hotkey. Every miner is registered from its own coldkey, because miner emission paid to the owner's hotkeys is burned.

| UID | Role | Hotkey | Endpoint |
|---|---|---|---|
| 0 | Validator (subnet owner). Re-runs every exploit and sets weights | `5EFb7uMiWZSygfZWaTYfVdUsDdrr4iDFAyS7vHFuuxwGiyBd` | None; it only calls out |
| 1 | Agent miner: SubQ Savant 1.4 on top of the reference library, since 16 December 2026; the reference miner before that | `5FNu6e4xLzPBoV8Fze2JkBSaDpzJeQY8f38V7QbTwjzXTVjw` | `127.0.0.2:8095` |
| 2 | Adversarial: refutes every report | `5DPSqDw17FUnqD9UovzBtjn1rtypkK9wqJHw5q5UayCHXMHi` | `127.0.0.2:8092` |
| 3 | Adversarial: confirms every report with an exploit that does nothing | `5FS4XrMnAKd88pwSD9L8XjkyziZjGz9H6eZAe2hseyJd6Exh` | `127.0.0.2:8093` |
| 4 | Reference miner on a Windows 11 PC, installed with the Linux one-command script inside WSL 2 | `5H6zCC4C3mrVH9CgkhMfUq6oGgPGPT8FxNPPz4pbDhAeEcdK` | `192.168.1.12:8091`, not reachable from the validator |
| 5 | Reference miner, installed on a VPS with the one-command script | `5FesHBd5iVqK1UUsq8wvkm1hjUUYRV51rEi6svL9wCKqRztB` | `95.111.229.97:8091`, public |
| 6 | Agent miner: SubQ Savant 1.4 on top of the reference library | `5CJH4nWPTiEKSGKyCkQ6MppnnnHVTgGcMBGjvzenntS2SiFd` | `127.0.0.2:8094` |

The validator and the miners that answer it (UIDs 1, 2, 3, 5 and 6) run on one VPS. UIDs 1, 2, 3 and 6 publish a loopback address, which the validator accepts only because it runs with `--allow-private-endpoints`. UID 5 publishes the VPS's public address; until 16 December 2026 the validator ran elsewhere and reached it over the internet. UIDs 2 and 3 exist to show that the scoring pays them nothing; they have held incentive 0 since the first epoch with weights. UID 4 is registered but its ledger shows no task answered: the validator cannot reach a private LAN address from outside.

## Inspect it yourself

**Status page.** https://mdlog.github.io/reproof/ reads the subnet from the public RPC every 30 minutes and keeps a history of every snapshot. It also shows the validator's own per-miner report, signed with its hotkey; the page checks the signature.

**Reproof CLI.** Shows each neuron's endpoint, permit, stake, incentive, dividends and the weights it received:

```bash
reproof subnet status --network test --netuid 709
```

```text
test subnet 709 at block 8664606: 6 neurons, burn τ0.000500000
uid  hotkey      endpoint               permit       stake  incentive  dividends  weights received
  0  5EFb7uMiWZ* -                         yes   14729.630     0.0000     1.0000  -
  1  5FNu6e4xLz  127.0.0.2:8091            yes    5013.717     0.9980     0.0000  from uid 0: 0.5441
  ...
  5  5FesHBd5iV  95.111.229.97:8091         no       0.000     0.0000     0.0000  from uid 0: 0.4539
```

**btcli.** The subnet's summary, including owner, tempo and burn:

```bash
btcli subnets show 709 --network test
```

**Polkadot.js Apps.** For raw chain state, open [Polkadot.js Apps on the testnet RPC](https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai%3A443#/chainstate), choose `subtensorModule`, and query for example `keys(709, 5)` for the hotkey of UID 5, or `uids(709, <hotkey>)` for the UID of a hotkey.

> [!NOTE]
> Public explorers such as taostats index mainnet only. `taostats.io/subnets/709` is a mainnet subnet with the same number and has nothing to do with Reproof. Use the status page or the commands above.

## Timeline

| Date | Block | What happened |
|---|---|---|
| 13 Dec 2026 | 8651379 | Subnet registered (`8651379-0006`) and activated three blocks later (`8651382-0007`). Registering a hotkey cost 1 test TAO; the miner coldkeys held 0.3 each and waited for the price to fall |
| 13 Dec 2026 | 8652025 | The reference miner registers as UID 1, 2.2 hours after the subnet. The validator sends it tasks within the minute |
| 13 Dec 2026 | 8652032 | The chain accepts the validator's first weights: UID 1 gets 1.0 |
| 13 Dec 2026 | 8652146, 8652269 | The two adversarial miners register as UIDs 2 and 3 |
| 13 Dec 2026 | 8652482 | First snapshot with incentive: UID 1 has incentive 1.0 and 147.6 alpha of emission; UIDs 2 and 3 have 0 |
| 14 Dec 2026 | — | A fourth miner registers from a Windows 11 PC as UID 4; the validator cannot reach it |
| 15 Dec 2026 | — | A reboot of the validator's machine stops the validator and the demo miners for 34 minutes. They now run as `systemd` services that restart a minute after any exit and start at boot |
| 15 Dec 2026 | 8664112 | A miner on a VPS, installed with the one-command script, has registered as UID 5 and answers over the public internet. At this block it receives its first weight, 0.004; 108 of its first 110 scored answers are positive |
| 15 Dec 2026 | — | The agent miner starts as UID 6. Its first model-written exploit is confirmed about an hour later |
| 16 Dec 2026 | 8669526 | The validator, the demo miners and the agent miner move to the VPS that already ran UID 5. This is the block of the first weights set from there |
| 16 Dec 2026 | — | UID 1 switches from the reference policy to the agent policy, with its own model key. UID 5 is now the only reference miner that answers |

Per-round logs and status snapshots from the first day are in [`docs/runs/`](https://github.com/mdlog/reproof/tree/main/docs/runs). The block-by-block account is in [`docs/TESTNET.md`](https://github.com/mdlog/reproof/blob/main/docs/TESTNET.md).
