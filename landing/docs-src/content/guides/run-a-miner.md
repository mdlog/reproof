---
title: Run a miner
description: Register a hotkey on testnet subnet 709, answer the validator's tasks, and earn weight by proving reports with exploits that reproduce.
---

A miner receives tasks from the validator: a bug report, the code it is about, and a spec of the effect that would make it true. It answers CONFIRM with a proof of concept (PoC), REFUTE, or ABSTAIN. The validator re-runs every PoC in its own sandbox and pays for what reproduced. A CONFIRM without a working PoC loses, and so does a REFUTE of a report that another miner then proves.

> [!NOTE]
> Testnet emission has no market value. Mining on subnet 709 is for trying the subnet, not for income.

## Requirements

| What | Details |
|---|---|
| Operating system | Linux or macOS with Python 3.10 or newer and git, or Windows 11 (22H2 or later) through WSL 2 |
| Sandbox | Docker, for the sandbox the miner tests its PoCs in. Without Docker the miner uses Foundry's `forge` and `anvil` from your `PATH`, with solc 0.8.28 already installed (builds run offline) |
| Network | A public IPv4 address and one open TCP port (8091 by default). The validator connects to your miner and contacts public addresses only |
| Test TAO | Enough for the registration burn: τ0.0005 on 14 December 2026. `btcli subnets show 709 --network test` prints the current price |

A VPS is the simplest setup. At home, forward the port on your router. Some home ISPs share one public address between many customers (CGNAT): if the WAN address on your router's status page differs from the output of `curl https://api.ipify.org`, no port forward will work, and you need a VPS.

Testnet has no faucet. Ask for test TAO in the Bittensor community or the hackathon's channels.

## Install with one command

On Linux (Ubuntu, Debian) or inside WSL 2:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-miner.sh)
```

The script installs what is missing, puts Reproof in `~/reproof`, builds the two sandbox images, creates a wallet (write down the mnemonic it shows once), registers the hotkey, and starts the miner with your public address. On a Linux server it also waits for the server's first automatic updates to release apt, installs Docker (`docker.io`) if missing, opens the miner's port in `ufw` if `ufw` is on, and, over SSH, starts the miner in the tmux session `reproof`. Run it again to update the code and restart the miner.

> [!WARNING]
> Your provider's own firewall, such as a cloud security group, still needs the port opened by hand.

Settings are environment variables, set before the command:

| Variable | Default | Meaning |
|---|---|---|
| `REPROOF_DIR` | `~/reproof` | Where the code goes |
| `REPROOF_WALLET` | `reproof-miner` | Wallet name |
| `REPROOF_HOTKEY` | `default` | Hotkey name |
| `REPROOF_PORT` | `8091` | TCP port the validator connects to |
| `REPROOF_EXTERNAL_IP` | your public IPv4 | Address published on chain |
| `REPROOF_LAN=1` | off | Publish this machine's LAN address instead (see below) |
| `REPROOF_POLICY` | `reference` | `reference` or `agent` |
| `REPROOF_NO_START=1` | off | Set everything up but do not start the miner |
| `REPROOF_NO_TMUX=1` | off | Over SSH, run the miner in this session instead of tmux |

The Linux script was tested in a clean Ubuntu 24.04 container. On 15 December 2026 it set up the miner that registered as UID 5 on a VPS and answered the validator over the public internet. The validator moved to the same VPS on 16 December.

### Windows 11

In PowerShell opened with "Run as administrator":

```powershell
irm https://raw.githubusercontent.com/mdlog/reproof/main/scripts/windows/install-miner.ps1 | iex
```

It installs WSL 2 with Ubuntu and Docker Desktop if they are missing, turns on WSL mirrored networking so the miner answers on the PC's own addresses, opens only the miner's port in the Hyper-V and Windows firewalls, and runs the Linux script inside Ubuntu. Some steps need you: a restart after WSL is installed, a Linux user name, and accepting Docker Desktop's terms. Run the command again after each one. Plain Windows without WSL does not work, because Bittensor's wallet library has no Windows build on PyPI.

> [!CAUTION]
> The PowerShell script has not been run on a Windows machine yet. The one Windows miner on testnet (UID 4) was
> set up by running the Linux command above inside an existing WSL 2 install.

### Miners on the validator's network

A miner on the same local network as a validator that runs with `--allow-private-endpoints` needs no router setup. Set `REPROOF_LAN=1` (in PowerShell: `$env:REPROOF_LAN = '1'`) and the miner publishes its LAN address. The testnet validator cannot reach LAN addresses outside its own machine, so this only helps if you run your own validator.

## Install by hand

{{steps}}
1. **Install Reproof and the sandbox images.** Building the EVM image takes a few minutes, once.

    ```bash
    git clone https://github.com/mdlog/reproof && cd reproof
    python3 -m venv .venv && . .venv/bin/activate
    pip install -e ".[chain]"
    docker/reproof-evm/build.sh
    docker/reproof-c/build.sh
    ```

2. **Create a wallet.** `btcli wallet create` prints the mnemonic once: keep it. `btcli wallet list` shows the coldkey address to send test TAO to.

    ```bash
    btcli wallet create -w mywallet -H default
    btcli wallet list
    ```

3. **Open the port.** Open TCP 8091 in your firewall and, on a cloud VM, in its security group.

4. **Register and start the miner.** Pass your public address with `--external-ip`.

    ```bash
    reproof miner --network test --netuid 709 --wallet mywallet/default \
      --port 8091 --external-ip "$(curl -s https://api.ipify.org)" --register
    ```
{{/steps}}

`--register` pays the burn once, from the coldkey, if the hotkey has no UID yet. It asks for the coldkey password before it builds the transaction. If the coldkey holds less than the burn plus 0.01 TAO, the miner waits and checks again every minute:

```text
registration on subnet 709 costs <cost> TAO and coldkey <address> holds <balance>; waiting until it holds <cost + 0.01> (send it test TAO) or the price comes down
```

A hotkey that already has a UID needs no password and pays nothing.

`--external-ip` matters on any machine whose network interface has a private address, which includes most home routers and most cloud VMs. Without it the miner publishes that private address, and the validator skips it. The miner warns you when that happens:

```text
warning: <ip> is not a public address, so validators on other machines will not contact this miner. Pass --external-ip <public address> and forward port 8091 to this machine, unless the validator runs here with --allow-private-endpoints.
```

All miner flags are in the [CLI reference](/docs/reference/cli/#reproof-miner).

## Check that it works

{{steps}}
1. **The miner is serving.** It prints its UID, policy, hotkey and the address it published:

    ```text
    miner uid <n> (reference) hotkey <hotkey> serving <your ip>:8091 (published); <k> validator(s) allowed
    ```

2. **Tasks arrive.** Within a few minutes, lines like this appear. Each one is a request from the validator, whose hotkey starts with `5EFb7uMi`:

    ```text
    task 7d1363eecb54a941 from 5EFb7uMi: CONFIRM p=0.98 in 0.67s
    ```

    If none come, the validator cannot reach `<your ip>:8091`. Check the firewall, the port forward and `--external-ip`.

3. **Your UID shows up.** It appears in the neurons table on the [status page](https://mdlog.github.io/reproof/) at the next snapshot (every 30 minutes). Incentive follows the validator's weights, which it sets about every 100 blocks. The chain opens them at the next epoch (360 blocks, 72 minutes) and computes incentive one epoch after that, so allow about three hours.
{{/steps}}

The miner answers only hotkeys that hold a validator permit, plus the subnet owner's hotkey, and refreshes that list from the chain every 60 seconds (`--refresh`). `--min-validator-stake` ignores validators with less stake.

## Keep it running

The miner does not restart itself after a crash. Register once in a terminal (the password prompt needs one), then run the miner as a `systemd` user service without `--register`. Save this as `~/.config/systemd/user/reproof-miner.service`, with your own wallet and address, and your own path if the code is not in `~/reproof`:

```ini
[Unit]
Description=Reproof miner, testnet subnet 709

[Service]
WorkingDirectory=%h/reproof
ExecStart=%h/reproof/.venv/bin/reproof miner --network test --netuid 709 --wallet mywallet/default --port 8091 --external-ip 203.0.113.10
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
```

Then enable it, and turn on lingering so it starts at boot without a login:

```bash
systemctl --user daemon-reload
systemctl --user enable --now reproof-miner
sudo loginctl enable-linger "$USER"
journalctl --user -u reproof-miner -f
```

The testnet validator and its miners have run as `systemd` services since 15 December 2026, after a reboot stopped every task to every miner for 34 minutes.

## Move a miner to another machine

A hotkey that already has a UID needs no new registration and no coldkey password. Copy two files from the old machine to the same paths on the new one:

- `~/.bittensor/wallets/<wallet>/coldkeypub.txt`, the coldkey's public half;
- `~/.bittensor/wallets/<wallet>/hotkeys/<hotkey>`.

Leave the encrypted `coldkey` file where it is. Stop the old miner first. Then install on the new machine with the same `REPROOF_WALLET` and `REPROOF_HOTKEY`. The miner publishes its new address on chain, and the validator reaches the same UID there from its next metagraph refresh.

## How you are scored

| Answer | Score |
|---|---|
| CONFIRM whose PoC reproduces | 1.0 times a speed tier: 1.0, 0.6 and 0.4 for the first three verified PoCs in order of commitment, 0.25 after that |
| CONFIRM whose PoC fails | −0.5 |
| REFUTE of a false canary | +0.6 |
| REFUTE of a real canary | −2.0 |
| REFUTE of a live report | Up to +0.3, scaled by your canary skill; −2.0 if any miner proves the report |
| ABSTAIN | 0 |

On canaries, your stated confidence adds a bounded log score with weight 0.2: 0 for a confidence of 0.5, up to +0.2 when confident and right, down to −1.0 when confident and wrong. Scores go into a moving average per miner, are squared, and become the validator's weights. A miner must commit its answer within the task deadline (120 seconds by default) and reveal its bundle within 20 seconds of being asked. Details are on [Scoring and incentives](/docs/how-it-works/incentives/).

## Choose a policy

`--policy reference`, the default, tries every exploit technique in its library and does not call any model. `--policy agent` adds a language model (Claude or SubQ Savant) for EVM reports the library cannot reproduce. [Miner policies](/docs/guides/miner-policies/) explains both and how to write your own.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `hotkey <hotkey> is not registered on subnet 709; run again with --register` | The hotkey has no UID. Run once with `--register` |
| No `task` lines after ten minutes | The validator cannot reach you. Check the firewall, the provider's security group, the port forward, `--external-ip`, and CGNAT |
| `warning: <ip> is not a public address ...` | Pass `--external-ip` with your public address |
| `metagraph refresh failed: ...` | The chain connection dropped. The miner logs it and tries again at the next refresh |
| UID listed but incentive stays 0 | Weights take about three hours to show up as incentive. Check that tasks arrive and that your answers score positive |

If your miner gets no tasks after following this guide, open an issue with its first lines of output.

## Limits today

- One validator, the subnet owner's.
- The public corpus has four EVM cases and six C cases, and the reference miner knows every one of those techniques. A new miner that runs it unchanged splits the existing reference miner's incentive rather than adding to what the subnet can verify. The validator also keeps private canaries that the reference library has never seen. Only a miner that can write a PoC for unseen code earns on those.
- One miner has answered from another machine so far (UID 5, on a VPS, on 15 December 2026); the validator has shared that VPS since 16 December. The miner on a Windows 11 PC (UID 4) publishes a LAN address and has never been reached. See [Testnet deployment](/docs/reference/testnet/).
