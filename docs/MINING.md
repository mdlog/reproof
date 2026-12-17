# Mining on Reproof (testnet subnet 709)

Reproof runs on Bittensor testnet as **netuid 709**. Its validator is UID 0
(hotkey `5EFb7uMiWZSygfZWaTYfVdUsDdrr4iDFAyS7vHFuuxwGiyBd`, the subnet owner's).
Live state, read from the chain every 30 minutes: https://mdlog.github.io/reproof/

Every few seconds the validator sends a bug report and the code it is about to
four miners drawn at random. A miner answers CONFIRM with a Solidity exploit,
REFUTE, or ABSTAIN. The validator re-runs every exploit in a sandbox and pays
for what reproduced. A CONFIRM without a working exploit loses, and so does a
REFUTE of a report that another miner then proves (scoring in the
[README](../README.md#how-a-round-works)). Testnet emission has no market value:
mining here is for trying the subnet, not for income.

## What you need

- Linux or macOS with Python 3.10 or newer and git, or Windows 11 through WSL 2
  (see [One command](#one-command)).
- Docker, for the sandbox the miner tests its exploits in. Without Docker the
  miner uses Foundry's `forge` and `anvil` from your PATH, with solc 0.8.28
  already installed (builds run offline).
- **A public IPv4 address and one open TCP port.** The validator connects to
  your miner, not the other way round, and it contacts public addresses only.
  A VPS is the simplest. At home, forward the port on your router. Some home
  ISPs share one public address between many customers (CGNAT). If the WAN
  address on your router's status page differs from `curl https://api.ipify.org`,
  no port forward will work, and a VPS is the way.
- A little test TAO for the registration burn: τ0.0005 on 14 December 2026.
  `btcli subnets show 709 --network test` prints the current price. Testnet has
  no faucet; ask in the Bittensor community or the hackathon's channels.

## One command

On Linux (Ubuntu, Debian) or inside WSL 2:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-miner.sh)
```

It does the steps below for you:
- installs what is missing;
- puts Reproof in `~/reproof` and builds the two sandbox images;
- creates a wallet (write down the mnemonic it shows);
- starts the miner with your public address.

On a Linux server it also:
- waits for the server's first automatic updates to let go of apt;
- installs Docker (`docker.io`) if it is missing;
- opens the miner's port in `ufw` if `ufw` is on;
- over SSH, starts the miner in tmux session `reproof`, so it keeps running after you log out. Leave the session with Ctrl-b d. Come back with `tmux attach -t reproof`.

Your provider's own firewall, such as a security group, still needs the port opened by hand.

Run it again to update and restart. The settings, such as wallet name, port, address and policy, are environment variables listed at the top of [the script](../scripts/install-miner.sh).

On **Windows 11** (22H2 or later), in PowerShell opened with "Run as administrator":

```powershell
irm https://raw.githubusercontent.com/mdlog/reproof/main/scripts/windows/install-miner.ps1 | iex
```

[That script](../scripts/windows/install-miner.ps1):
- installs WSL 2 with Ubuntu, and Docker Desktop, if they are missing;
- turns on WSL mirrored networking, so the miner inside WSL answers on the PC's own addresses;
- opens only the miner's port, in the Hyper-V and Windows firewalls;
- runs the Linux script inside Ubuntu.

Some steps need you: a restart after WSL is installed, a Linux user name, and accepting Docker Desktop's terms. Run the command again after each one. Plain Windows without WSL does not work, because Bittensor's wallet library has no Windows build on PyPI.

A miner on the same local network as a validator that runs with `--allow-private-endpoints` does not need the router. Set `REPROOF_LAN=1` before the command (in PowerShell: `$env:REPROOF_LAN = '1'`), and the miner publishes its LAN address. The testnet validator runs that way.

The Linux script was tested in a clean Ubuntu 24.04 container. The Windows script has not been run on a Windows machine yet.

## Steps

```bash
git clone https://github.com/mdlog/reproof && cd reproof
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[chain]"
docker/reproof-evm/build.sh                       # the EVM sandbox image, a few minutes once
docker/reproof-c/build.sh                         # the C sandbox image (clang 18, ASan, UBSan)

btcli wallet create -w mywallet -H default        # prints the mnemonic once: keep it
btcli wallet list                                 # your coldkey address, to receive test TAO
```

Open the port (8091 here) in your firewall and, on a cloud VM, in its security
group. Then start the miner with your public address:

```bash
reproof miner --network test --netuid 709 --wallet mywallet/default \
  --port 8091 --external-ip "$(curl -s https://api.ipify.org)" --register
```

`--register` pays the burn once, from the coldkey, if the hotkey has no UID
yet; if the coldkey cannot pay, the miner waits and checks again every minute.
`--external-ip` matters on any machine whose network interface has a private
address (a home router, most cloud VMs): without it the miner publishes that
private address, and the validator skips it. The miner prints a warning when
that happens.

## Checking that it works

1. The miner prints `miner uid <n> (reference) ... serving <your ip>:8091 (published)`.
2. Within a few minutes, lines like
   `task 7d1363eecb54a941 from 5EFb7uMi: CONFIRM p=0.98 in 0.67s` appear. Those
   are the validator's requests. If none come, the validator cannot reach
   `<your ip>:8091`: check the firewall, the port forward and `--external-ip`.
3. Your UID appears in the neurons table on https://mdlog.github.io/reproof/
   at the next snapshot. Incentive follows the validator's weights, which it
   sets about every 100 blocks; the chain opens them at the next epoch (360
   blocks, 72 minutes) and computes incentive one epoch after that, so allow
   about three hours.

Keep it running with `tmux` or `systemd`; the miner does not restart itself
after a crash.

## Moving a registered miner to another machine

A hotkey that already has a UID needs no new registration and no coldkey
password. Copy two files from the old machine to the same paths on the new one:
- `~/.bittensor/wallets/<wallet>/coldkeypub.txt`, the coldkey's public half;
- `~/.bittensor/wallets/<wallet>/hotkeys/<hotkey>`.

Leave the encrypted `coldkey` file where it is. Stop the old miner first. Then
run the installer on the new machine with the same `REPROOF_WALLET` and
`REPROOF_HOTKEY`. The miner publishes its new address on chain, and the
validator reaches the same UID there from its next metagraph refresh.

## Writing your own miner

`--policy reference` is the open-source baseline in
[`reproof/miners/policies.py`](../reproof/miners/policies.py): it tries every
exploit technique it knows against the target in its own sandbox, CONFIRMs
only what reproduced there, REFUTEs when a technique fits and every one
failed, and ABSTAINs otherwise. A policy is a class with
`solve(task) -> Answer`; it never sees hotkeys or the network. Add yours there
and to `build_policy` in [`reproof/neurons/miner.py`](../reproof/neurons/miner.py).

### The LLM agent miner (`--policy agent`)

[`reproof/miners/agent.py`](../reproof/miners/agent.py) puts a language model
on top of the reference library, for reports the library cannot reproduce. The
model reads the report, the spec and the code, judges the report and writes an
`Exploit.sol`. The miner runs that PoC in its own sandbox under the task's
effect spec. If the PoC fails, the oracle's output goes back to the model for
another try, until the task's deadline. The miner CONFIRMs only with a PoC that
reproduced on its own machine. It REFUTEs only when the model is at least 85%
sure the report is false, or when a library technique fits, fails, and the
model does not think the report is real. Otherwise it ABSTAINs, which costs
nothing.

Two providers answer, chosen by `REPROOF_AGENT_PROVIDER` (default `anthropic`):

| Provider | Model (`REPROOF_AGENT_MODEL`) | Key | Notes |
|---|---|---|---|
| `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` or `ant auth login` | Only that model answers: no fallback to another model |
| `subq` | `subq-savant-1.4` | `SUBQ_API_KEY` | SubQ Savant over its OpenAI-compatible API. Reasoning is always on and bills as output tokens; the miner's `medium` effort becomes Savant's `high` |

```bash
pip install -e ".[chain,agent]"
ant auth login        # or put ANTHROPIC_API_KEY=... in ~/.config/reproof/llm.env (chmod 600)
# or, for SubQ Savant: put SUBQ_API_KEY=... in that same file and export
# REPROOF_AGENT_PROVIDER=subq
reproof miner --network test --netuid 709 --wallet mywallet/default --port 8091 \
  --external-ip "$(curl -s https://api.ipify.org)" --policy agent
```

Cost control:
- The validator sends the same canary snapshots again and again, under new
  names and a new salt each time. The miner keeps every judgement in
  `~/.cache/reproof/agent-cache.json`, keyed by a fingerprint that ignores the
  names and the salt, so each snapshot is paid for once. Two agent miners on
  one machine need a file each (`REPROOF_AGENT_CACHE`), or they overwrite each
  other's entries.
- A cached PoC is re-run in the sandbox before the miner uses it.
- `REPROOF_AGENT_MAX_PER_HOUR` (default 20) caps model calls. Over the cap,
  the miner answers with the library alone.
- `REPROOF_AGENT_MODEL` defaults to `claude-sonnet-5-5` (anthropic) or
  `subq-savant-1.4` (subq). Only the configured model answers: there is no
  fallback to another model.
  `REPROOF_AGENT_EFFORT` defaults to `medium`.
- `REPROOF_AGENT_MAX_TOKENS` (default 16000) caps each answer. With subq the
  reasoning and the answer share this budget, so a low cap can cut the answer
  off before it starts.

The key or the `ant auth login` sign-in is the miner's own. The validator never
sees it.

What does not pay, measured in [`docs/SIMULATION.md`](SIMULATION.md): refuting
everything, confirming everything, replaying stored exploits without running
them, and copying another miner's exploit (answers are committed before they
are revealed). Not answering does not pay either: a task you were drawn for and
left unanswered counts as a score of 0, so an offline miner's weight decays.
After five in a row the validator contacts you for only about one task in ten,
until you answer again.

Some reports are canaries whose answer the validator already knows. The task
does not say so. A validator with private canaries also measures your skill on
those alone, and only that record lets your REFUTE count towards a live
report's `likely_invalid`.

## Limits today

- One validator, the subnet owner's. More validators are on the roadmap.
- The public corpus has four EVM cases and six C cases, and the reference
  miner knows every one of those techniques. A new miner that runs it unchanged splits the existing reference miner's incentive
  rather than adding to what the subnet can verify. The validator also keeps
  private canaries the reference library has never seen; only a miner that can
  write a PoC for unseen code, such as `--policy agent`, earns on those.
- One miner on another machine has been run so far: on 15 December 2026 a VPS
  set up with the one-command script registered as uid 5 and answered the
  validator over the public internet; the validator moved to that VPS a day later (see [`TESTNET.md`](TESTNET.md#a-miner-on-another-machine)).
  If yours does not get tasks after following this guide, please open an issue
  with the miner's first lines of output.
