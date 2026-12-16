# Running Reproof on Bittensor testnet

Steps 3 to 6 were rehearsed on 9 December 2026 on a local chain with
12-second blocks and the testnet runtime (`reproof localnet up --slow`), with
one validator and three miners as separate processes. Wallets were created and
funded through the SDK there, not with the `btcli` commands of steps 1 and 2,
which are taken from the Bittensor documentation. What the rehearsal showed is
in "The first hours of a new subnet".

On 13 December 2026 steps 2 to 6 were run on testnet itself, the transfer of
step 2 again through the SDK. What happened there, block by block, is in
"On testnet".

Numbers read from testnet on 9 December 2026: subnet registration costs 1 test
TAO at the floor and doubles for a while after anyone registers; one subnet
can be registered per 720 blocks (2.4 hours) across the whole network; a
subnet can be activated immediately; an epoch is 360 blocks (72 minutes);
weights can be set every 100 blocks (20 minutes).

Registering a hotkey has its own price per subnet, and on a new subnet it is
not small. Read on 13 December 2026 from subnet 709, registered minutes
earlier: the price started at 1 test TAO, the cost of the subnet itself, and
halved every 360 blocks (`burn_half_life`, 72 minutes) towards a floor of
0.0005. The subnet's `burn_increase_mult` is 1.26: each registration
multiplies the price by that.

Reproof runs on testnet as **subnet 709**, registered on 13 December 2026 in
extrinsic `8651379-0006` and activated in `8651382-0007`.

Public explorers index mainnet only, so the subnet has its own status page:
https://mdlog.github.io/reproof/. A GitHub Actions workflow
(`.github/workflows/status-page.yml`) reads the subnet from the public RPC every
30 minutes with the same code as `reproof subnet status` (`status/snapshot.py`)
and publishes it with GitHub Pages; the history keeps every snapshot. GitHub runs
scheduled workflows on a best-effort basis (on 14 December it skipped every slot for
almost three hours), so the machine that runs the subnet also starts the workflow
every 30 minutes through `workflow_dispatch`: `scripts/status-kick.sh`, or
`REPROOF_STATUS_REPO=mdlog/reproof scripts/testnet-tmux.sh 709` for a `status` window.
The snapshot is still taken on GitHub's runner.

## 1. Wallets

One owner wallet whose hotkey becomes UID 0 and runs the validator, and one
wallet per miner. Miners need their own coldkeys: the chain burns miner
emission that goes to hotkeys of the subnet owner.

```bash
btcli wallet create -w reproof -H validator          # asks for a password, prints the mnemonic once
btcli wallet create -w reproof_m1 -H default --no-password
btcli wallet create -w reproof_m2 -H default --no-password
btcli wallet create -w reproof_m3 -H default --no-password
```

`--no-password` stores the coldkey unencrypted. That is acceptable for a miner
wallet that only ever holds a fraction of a test TAO, and for nothing else.

## 2. Test TAO

Testnet has no on-chain faucet. Ask the hackathon organizers or the Bittensor
community for test TAO to the owner coldkey's address (`btcli wallet list`
shows it). The subnet costs 1 test TAO at the floor and twice that right after
someone else registered. What the miners need depends on how long they can
wait. By the numbers above, registering three miners right after the subnet
costs about 1.0, 1.26 and 1.59 test TAO. On subnet 709 three miners holding
0.3 each registered 2.2, 2.6 and 3.0 hours after the subnet, each as soon as
the price had come down to 0.01 below its balance.

Move a little to each miner coldkey:

```bash
btcli tx transfer --dest <miner coldkey address> --amount-tao 0.3 -w reproof --network test
```

## 3. Create the subnet

```bash
reproof subnet create --network test --wallet reproof/validator --max-cost 3
```

It registers the subnet, activates it and prints `NETUID=<n>`. If another
team registered within the last 720 blocks it waits for the next free slot
(up to `--wait` minutes, default 180) instead of failing. Do this early:
the slot is shared with everyone else building on testnet, and three of the
eleven registrations before ours took it within one to four blocks of opening.
The command therefore tries once a minute while the slot is far away and
every six seconds from two blocks before it opens; an attempt made too early
is refused before inclusion and costs nothing. Subnet 709 was registered in
the block its slot opened.

## 4. Miners

On the validator's own machine, serve on loopback (the chain refuses
`127.0.0.1` as a published address; `127.0.0.2` is accepted and is still
loopback):

```bash
reproof miner --network test --netuid <n> --wallet reproof_m1/default --policy reference \
  --host 127.0.0.2 --external-ip 127.0.0.2 --port 8091 --register
reproof miner --network test --netuid <n> --wallet reproof_m2/default --policy lazy_refuter \
  --host 127.0.0.2 --external-ip 127.0.0.2 --port 8092 --register
reproof miner --network test --netuid <n> --wallet reproof_m3/default --policy slop_confirmer \
  --host 127.0.0.2 --external-ip 127.0.0.2 --port 8093 --register
```

A miner on another machine drops `--host`, so it listens on all interfaces, and
passes its public address as `--external-ip`: by default it publishes the address
of its network interface, which behind NAT is private, and the validator skips
private addresses. Its port must be reachable from the validator. The full guide
for outside miners is [`MINING.md`](MINING.md).

`--register` pays the subnet's current registration price from the miner's
coldkey if the hotkey has no UID yet. If the coldkey does not hold the price
plus 0.01 for fees, the miner waits and checks again every minute; an attempt
that fails on chain would still cost its fee. Start the miners one after the
other, since each registration raises the price for the next.

## 5. Validator

```bash
docker/reproof-evm/build.sh
reproof validator --network test --netuid <n> --wallet reproof/validator --runtime docker \
  --state-dir state --intake intake --allow-private-endpoints
```

`--allow-private-endpoints` is needed only because the miners above publish a
loopback address. Without it the validator contacts public addresses only, so
that a miner cannot point it at the validator's own internal network.

The validator signs `set_weights` with its hotkey, so it runs without the
coldkey password. It sets weights as often as the subnet's rate limit allows
and keeps its ledger in `state/ledger.json`.

## 6. Watch it

```bash
reproof subnet status --network test --netuid <n> --log status.jsonl
```

Weights are committed timelocked and opened by the chain at the next epoch
boundary. Incentive is computed one epoch after that, so the incentive column
changes between 72 and 144 minutes after the validator's `weights on chain`
line.

## The first hours of a new subnet

Observed in the rehearsal, with the block times of testnet:

| When | What happens |
|---|---|
| Registration | The owner's hotkey gets UID 0. It has no stake and no validator permit yet |
| About a minute later | Three miners had registered and published their endpoints. The validator starts sending tasks at once. Miners answer the owner's hotkey even without a permit; they answer other validators only once those hold one |
| 100 blocks, 20 minutes | The chain accepts the validator's first `set_weights` (block 129 in the rehearsal, for a subnet registered at block 16). Before that the weight rate limit, counted from registration, refuses it. The weights are stored as a timelocked commitment and are not visible yet |
| First epoch, 72 minutes | The owner's hotkey receives stake and a validator permit. Within ten blocks the chain opens the commitments made during the epoch and the weights become readable (`reproof subnet status` shows them under "weights received") |
| Second epoch, 144 minutes | Incentive is computed from the opened weights. In the rehearsal the reference miner showed incentive 1.0 and its first emission at block 738; the two adversarial miners showed 0 |

So a new subnet shows its first incentive about two and a half hours after
registration. Status snapshots and per-round weights of the rehearsal are in
[`runs/slow-chain-20261209.status.jsonl`](runs/slow-chain-20261209.status.jsonl) and
[`runs/slow-chain-20261209.rounds.jsonl`](runs/slow-chain-20261209.rounds.jsonl).

The fast local chain used by `reproof localnet demo` hides the first two rows:
its epochs are 2.5 seconds apart, so the owner holds a permit before the first
task goes out. Running the same steps at real block times is what showed that
miners must accept the owner's hotkey from the start.

## On testnet

Subnet 709 on 13 December 2026, with one validator (the owner's hotkey) and
the three miners of step 4, all on one machine:

| Block | After registration | What happened |
|---|---|---|
| 8651379 | 0 | Subnet registered (`8651379-0006`) and activated three blocks later (`8651382-0007`). Registering a hotkey costs 1 test TAO. The three miner coldkeys hold 0.3 each, and their first attempts fail on chain for lack of funds |
| 8652025 | 646 blocks, 2.2 hours | The price has halved 1.8 times and the reference miner registers as UID 1. The validator, running since about block 8651400, sends it tasks within the minute |
| 8652032 | 653 blocks | The chain accepts the validator's first `set_weights` (`8652030-0006`): UID 1 gets 1.0. The owner's hotkey already holds a permit and stake, one epoch having passed while the miners waited |
| 8652146 | 767 blocks, 2.6 hours | The lazy refuter registers as UID 2, 121 blocks after UID 1: the registration before it had raised the price by a factor of 1.26 |
| 8652269 | 890 blocks, 3.0 hours | The slop confirmer registers as UID 3, 123 blocks after UID 2 |
| 8652277 | 898 blocks | First status snapshot that shows the opened weights: UID 1 receives 1.0 from UID 0 |
| 8652482 | 1103 blocks, 3.7 hours | First snapshot with incentive, the one before it being at block 8652456: UID 1 has incentive 1.0 and 147.6 alpha of emission, UID 0 has dividends 1.0, UIDs 2 and 3 have incentive 0 |

The validator had run 180 rounds by then and set weights five times, 102 to
104 blocks apart. Per task it scored the reference miner +1.19 on a valid
report and +0.79 on a false one, the lazy refuter -2.66 on every valid report
it refuted (and +0.79 on the false ones), and the slop confirmer -1.16 on
every false report it confirmed and -0.31 on a valid one it confirmed without
a working exploit.

Compared with the rehearsal, the wait was for the registration price, not for
the chain: incentive appeared about an hour and a half after the reference
miner registered, but 3.7 hours after the subnet did. Status snapshots and
per-round weights are in
[`runs/testnet-709-20261213.status.jsonl`](runs/testnet-709-20261213.status.jsonl) and
[`runs/testnet-709-20261213.rounds.jsonl`](runs/testnet-709-20261213.rounds.jsonl).

## A miner on another machine

On 15 December 2026 a miner was set up on a VPS with the one-command installer
of [`MINING.md`](MINING.md), using its own coldkey funded with 0.015 test TAO.
It registered as uid 5 at the floor price of τ0.0005 and published
`95.111.229.97:8091`. From the validator's next metagraph refresh it received
tasks over the public internet, drawn at random with the miners on the
validator's own machine. Of its first 110 scored answers, 108 were positive, the
same pattern as the reference miner, whose policy it runs: two were refutations
of valid reports that another miner then proved. The validator gave it its
first weight, 0.004, at block 8664112. The miner on a Windows 11 PC (uid 4) is
still registered but has never been reached: the validator's ledger shows no
task answered by it.

## The agent miner (uid 6)

On 15 December 2026 at 17:34 WITA the LLM miner (`--policy agent`, Claude
Sonnet 5.5 over the reference library) started on the validator's machine as
uid 6, wallet `reproof_agent/default`, serving `127.0.0.2:8094`, as the
`systemd` user service `reproof709-agent` in the same target as the others.
Its key comes from `~/.config/reproof/llm.env` and goes to
`api.anthropic.com` only. While it ran, the process held a TLS connection to
that host, and the model's refusals came back as the API's
`stop_reason: refusal`. This was the first run of the agent policy against
the real API. The tests before it used a stand-in client.

In its first ten minutes (17:34 to 17:44) it answered 57 tasks:

| Answer | Tasks | Where it came from |
|---|---|---|
| CONFIRM | 21 | The reference library: a known technique reproduced, so the model was not asked |
| REFUTE after a refusal | 16 | The model declined; the task got the library's REFUTE. 12 were false reports (+0.79 each), 4 were valid reports (-2.66 each) |
| REFUTE, model judgement | 1 | The model judged the report not exploitable. This is the only entry in its cache |
| REFUTE, other | 19 | Not attributable from that log: C-domain tasks, the hourly cap of 20 calls and cut-off responses all fell back to the library without a trace |

The model wrote no exploit that reproduced, so every CONFIRM in that window
came from the library. Its mean score per task over those 57, 0.65, sat
between the reference miner on the same machine (uid 1, 0.71 in the same
window) and the one on the VPS (uid 5, 0.52). Without the four refused valid
reports its mean over the other 53 would have been 0.90.

Since then every task gets one line in `runs/testnet-709/agent.log`
naming where its answer came from (`source=library|cache|budget|model|refusal|no-answer|error`,
format in `reproof/miners/agent.py`). Count them with
`grep -o 'source=[a-z-]*' runs/testnet-709/agent.log | sort | uniq -c`.

The miner can also answer through SubQ Savant (`REPROOF_AGENT_PROVIDER=subq`,
key `SUBQ_API_KEY` in the same credentials file); that provider was
first tested against a scripted server.

At about 18:15 WITA the same day the live miner was switched to Savant. Where
Claude had refused every call, Savant answered: of its first five judgements
four were `not_exploitable` on false reports (scored +0.79 each), and the
fifth, task `9f73bc…` at 18:24, judged a `valid_misdescribed` report real,
wrote an `Exploit.sol` that reproduced in the miner's sandbox, and CONFIRMed
with p=0.97 — the first model-written exploit confirmed on the subnet, scored
+1.19. Savant read `confidence` as its certainty in its own assessment rather
than the probability the report was real, so the prompt and schema were
changed to define it that way (commit 4fc2ffd); the miner now derives
`p_real`, the probability the report is real, and cache entries written
before the change keep their old meaning. After the change, a live check on
two corpus cases answered 4/4 correctly: both false reports refuted with
p_real 0.01 and 0.03, both valid ones confirmed with model PoCs that
reproduced.

On 16 December 2026 at 12:05 WITA uid 1 switched from the reference policy to
this one, with a SubQ key and a judgement cache of its own (`REPROOF_LLM_ENV`,
`REPROOF_AGENT_CACHE`). uid 5 is since then the only reference miner that
answers. By that time uid 6 had stopped needing the model: of the 1,535 tasks
it logged in its first four and a half hours on the VPS, 1,040 were answered by
the library and 495 from its cache. uid 1 started with an empty cache, so the
model was asked again. Its first four judgements were all `not_exploitable` on
false reports, scored +0.79 each.

## Keeping it alive

A subnet that nobody validates still exists, but its miners' incentive goes
stale. For the hackathon's judging window, run the validator and at least the
reference miner under `systemd` or `tmux`. Both open the chain connection with
the SDK's `retry_forever` option, and a failed round or metagraph refresh is
logged and retried. How they behave through a long RPC outage has not been
tested, and they do not restart themselves after a crash.

`scripts/testnet-tmux.sh <netuid>` starts the validator and the three miners
of steps 4 and 5 in one `tmux` session, starts each again 60 seconds after it
exits, and writes logs and the validator's state to `runs/testnet-<netuid>/`.
It does not survive a reboot.

That is how subnet 709 ran until 15 December 2026, when a reboot of its
machine stopped the session, and with it every task to every miner, for 34
minutes. Since then the validator, the three miners and the status-page job
run as `systemd` user services, one per process, grouped in one target,
restarted 60 seconds after any exit and started at boot (with lingering on,
so no login is needed). Killing the validator with SIGKILL brought it back a
minute later with its ledger restored. Do not run `testnet-tmux.sh` next to
such services: it would start a second validator on the same hotkey and state.

On 16 December 2026 at 07:33 WITA the validator, the three demo miners and the
agent miner moved from that desktop to the VPS that already ran uid 5. Between
the last task on the old machine and the first on the new one about a minute
passed. What the move took:

- The corpus was checked in the VPS's own sandbox images first
  (`reproof corpus --runtime docker`, then `--domain c`): 4/4 and 6/6 cases.
- Only hotkeys and public coldkeys were copied. The owner's coldkey is not on
  the VPS, and the miners there run without `--register`.
- The old validator was stopped before the last copy of `state/`, so the two
  never ran at once; the ledger was restored on the new host.
- uid 1 now publishes `127.0.0.2:8095`, because uid 5 holds port 8091 there.
- uid 4's published address is on a home LAN. From the VPS its packets vanish
  instead of being refused, and every task that drew it waited the full 120 s
  deadline. An `unreachable` route for `192.168.0.0/16`, set by the validator's
  unit, makes that fail at once.

The services are now system units (`/etc/systemd/system/reproof709-*`, grouped
in `reproof709.target`) and log to the journal:
`journalctl -u reproof709-validator -f`. `reproof check` has to run on that
host, where the intake directory is, or go through [the hosted intake](#the-hosted-intake).
The status-page job
(`scripts/status-kick.sh`) followed a few hours later as
`reproof709-status.service`, with a fine-grained GitHub token for this
repository only (Contents and Actions, read and write). Nothing of the subnet
runs on the desktop any more. To keep GitHub credentials off the validator's
host instead, run the script elsewhere with `REPROOF_REPORT_SSH` and
`REPROOF_REPORT_DIR`: it has the report signed there and fetches only the
finished file. Since the move uid 5 shares
its machine with the validator, so it no longer shows a miner being reached
over the public internet; the record above is from before.

## The hosted intake

Since 16 December 2026 the VPS also takes reports over HTTPS at https://95-111-229-97.sslip.io
(`sslip.io` resolves that name to the address in it). Two more units serve it:

- `reproof709-gateway`, in `reproof709.target`: `reproof gateway serve` on
  `127.0.0.1:8090`, EVM only. Keys and the record of who sent what are in
  `runs/testnet-709/gateway`. The unit hides everything else under `/root`
  (wallets, model keys, SSH keys, private canaries), sees the state directory
  read-only and can open only loopback connections.
- `caddy`: TLS on 443 and the redirect from 80, configured in
  `/etc/caddy/Caddyfile`.

Give a client a key, and take it back:

```bash
cd /root/reproof
.venv/bin/reproof gateway key add <client> --data runs/testnet-709/gateway --daily-limit 50
.venv/bin/reproof gateway key list --data runs/testnet-709/gateway
.venv/bin/reproof gateway key revoke <id> --data runs/testnet-709/gateway
```

Who sent what, and what came of it:

```bash
journalctl -u reproof709-gateway -u reproof709-validator | grep -E "queued by|live report"
```
