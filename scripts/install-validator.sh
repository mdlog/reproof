#!/usr/bin/env bash
# Prepares a Reproof validator for testnet subnet 709, on Linux (Ubuntu, Debian).
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-validator.sh)
#
# It installs what is missing, builds both sandbox images, checks them on a known case, writes a systemd
# unit, and prints the commands that register and stake. It never spends TAO and never starts the validator:
# those steps are yours. Safe to run again.
#
# Run one validator per hotkey. Two that share a hotkey overwrite each other's weights.
#
# Optional settings, as environment variables:
#   REPROOF_DIR      where the code goes   (~/reproof)
#   REPROOF_WALLET   wallet name           (reproof-validator)
#   REPROOF_HOTKEY   hotkey name           (default)
set -euo pipefail

DIR="${REPROOF_DIR:-$HOME/reproof}"
WALLET="${REPROOF_WALLET:-reproof-validator}"
HOTKEY="${REPROOF_HOTKEY:-default}"
REPO="${REPROOF_REPO:-https://github.com/mdlog/reproof}"
NETUID=709

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }
tty_in() { if (exec </dev/tty) 2>/dev/null; then "$@" </dev/tty; else "$@"; fi; }

[ "$(uname -s)" = Linux ] || die "a validator needs Linux with Docker"
sudo_cmd=""; [ "$(id -u)" -eq 0 ] || sudo_cmd="sudo"

# 1. System packages
need=()
command -v git >/dev/null || need+=(git)
command -v python3 >/dev/null || need+=(python3)
python3 -c 'import venv, ensurepip' 2>/dev/null || need+=(python3-venv)
command -v docker >/dev/null || need+=(docker.io)
if [ ${#need[@]} -gt 0 ]; then
  command -v apt-get >/dev/null || die "install ${need[*]} with your package manager, then run this again"
  say "installing ${need[*]}"
  tty_in $sudo_cmd apt-get -o DPkg::Lock::Timeout=600 update -qq
  tty_in $sudo_cmd env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y -qq "${need[@]}"
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10 or newer is needed (found $(python3 -V))"
docker info >/dev/null 2>&1 || die "Docker is not reachable as $(id -un). Start it (sudo systemctl enable --now docker), add yourself to
       its group (sudo usermod -aG docker $(id -un)), log in again, then run this again."

# 2. Code and Python environment
if [ -d "$DIR/.git" ]; then
  say "updating $DIR"
  git -C "$DIR" pull --ff-only -q
else
  say "downloading Reproof into $DIR"
  git clone -q "$REPO" "$DIR"
fi
cd "$DIR"
[ -x .venv/bin/python ] || python3 -m venv .venv
say "installing Python packages (the first time takes a few minutes)"
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -e ".[chain]"

# 3. Sandbox images, then one known case in each: the exploit must work on the vulnerable code and only there
for d in evm c; do
  if ! docker image inspect "reproof-$d:0.1" >/dev/null 2>&1; then
    say "building reproof-$d:0.1 (a few minutes, once)"
    "docker/reproof-$d/build.sh" || die "building reproof-$d:0.1 failed"
  fi
  case_id="$(ls "corpus/$d" | head -1)"
  say "checking the $d sandbox on $case_id"
  .venv/bin/reproof corpus --domain "$d" --case "$case_id" --runtime docker || die "the $d sandbox gives wrong answers; do not validate with it"
done

# 4. Wallet
wallets="$HOME/.bittensor/wallets"
if [ ! -f "$wallets/$WALLET/coldkeypub.txt" ]; then
  say "creating wallet $WALLET. Write the mnemonic down: it is shown once and is the only way back to these keys."
  tty_in .venv/bin/btcli wallet create -w "$WALLET" -H "$HOTKEY"
elif [ ! -f "$wallets/$WALLET/hotkeys/$HOTKEY" ]; then
  say "creating hotkey $HOTKEY in wallet $WALLET"
  tty_in .venv/bin/btcli wallet new-hotkey -w "$WALLET" -H "$HOTKEY"
fi
coldkey="$(.venv/bin/python -c 'import json,sys; print(json.load(open(sys.argv[1]))["ss58Address"])' "$wallets/$WALLET/coldkeypub.txt" 2>/dev/null || true)"

# 5. A systemd unit, for you to install
canaries="$HOME/.reproof/private-corpus"                  # outside the repository, so they are never committed
mkdir -p state intake "$canaries"
unit="$DIR/reproof-validator.service"
cat >"$unit" <<EOF
[Unit]
Description=Reproof validator, subnet $NETUID
After=network-online.target docker.service
Wants=network-online.target

[Service]
User=$(id -un)
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/reproof validator --network test --netuid $NETUID --wallet $WALLET/$HOTKEY --runtime docker --state-dir state --intake intake --private-corpus $canaries
Restart=always
RestartSec=60

[Install]
WantedBy=multi-user.target
EOF

cat <<EOF

Ready. Nothing has been registered, staked or started. Coldkey: ${coldkey:-?}

1. Get test TAO for the coldkey. Testnet has no faucet: ask in the Bittensor community or the hackathon's channels.
2. Register and stake. Both ask for the coldkey password:
     cd $DIR
     .venv/bin/btcli subnets register --netuid $NETUID --network test -w $WALLET -H $HOTKEY
     .venv/bin/btcli stake add --netuid $NETUID --network test -w $WALLET -H $HOTKEY --amount-tao 1
3. Start it:
     sudo cp $unit /etc/systemd/system/
     sudo systemctl daemon-reload && sudo systemctl enable --now reproof-validator
     journalctl -u reproof-validator -f

The validator permit comes with the next epoch, within about 72 minutes. Until then miners refuse it
and "set_weights failed" is expected. Put your own canaries in $canaries: docs/VALIDATING.md.
EOF
