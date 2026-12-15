#!/usr/bin/env bash
# Sets up and starts a Reproof miner on testnet subnet 709, on Linux or WSL 2 (Ubuntu, Debian).
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-miner.sh)
#
# Safe to run again. On later runs it updates the code and starts the miner again.
# Windows 11: scripts/windows/install-miner.ps1 prepares WSL 2 and then runs this script.
#
# Optional settings, as environment variables:
#   REPROOF_DIR          where the code goes                         (~/reproof)
#   REPROOF_WALLET       wallet name                                 (reproof-miner)
#   REPROOF_HOTKEY       hotkey name                                 (default)
#   REPROOF_PORT         TCP port the validator connects to          (8091)
#   REPROOF_EXTERNAL_IP  address published on chain                  (your public IPv4)
#   REPROOF_LAN=1        publish this machine's LAN address instead. Only a validator on the
#                        same network that runs with --allow-private-endpoints will reach it.
#   REPROOF_POLICY       reference | agent                           (reference)
#   REPROOF_NO_START=1   set everything up but do not start the miner
#   REPROOF_NO_TMUX=1    over SSH, run the miner in this session instead of tmux session 'reproof'
set -euo pipefail

DIR="${REPROOF_DIR:-$HOME/reproof}"
WALLET="${REPROOF_WALLET:-reproof-miner}"
HOTKEY="${REPROOF_HOTKEY:-default}"
PORT="${REPROOF_PORT:-8091}"
POLICY="${REPROOF_POLICY:-reference}"
REPO="${REPROOF_REPO:-https://github.com/mdlog/reproof}"
NETUID=709

say()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }
# Prompts read the terminal, so they also work when this script itself arrives on stdin.
tty_in() { if (exec </dev/tty) 2>/dev/null; then "$@" </dev/tty; else "$@"; fi; }

[ "$(uname -s)" = Linux ] || die "this script is for Linux or WSL 2; on macOS follow docs/MINING.md"
wsl=0; grep -qi microsoft /proc/version 2>/dev/null && wsl=1
sudo_cmd=""; [ "$(id -u)" -eq 0 ] || sudo_cmd="sudo"

# A new server runs its automatic updates in its first minutes, and apt-get fails at once
# while they hold the dpkg lock. Wait for any apt or dpkg run to finish first.
apt_wait() {
  command -v pgrep >/dev/null || return 0
  local waited=0
  while pgrep -x 'apt|apt-get|dpkg' >/dev/null; do
    [ $waited -eq 0 ] && say "waiting for another apt or dpkg run to finish (on a new server: its automatic updates, a few minutes)"
    [ $waited -ge 1800 ] && die "apt or dpkg is still busy after 30 minutes (see: ps -C apt,apt-get,dpkg -o pid,etime,cmd); run this again later"
    sleep 5; waited=$((waited + 5))
  done
}
apt_install() {
  command -v apt-get >/dev/null || die "install $* with your package manager, then run this again"
  apt_wait
  say "installing $*"
  tty_in $sudo_cmd apt-get -o DPkg::Lock::Timeout=600 update -qq
  tty_in $sudo_cmd env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y -qq "$@"
}

# 1. System packages
need=()
command -v git >/dev/null || need+=(git)
command -v curl >/dev/null || need+=(curl)
command -v python3 >/dev/null || need+=(python3)
python3 -c 'import venv, ensurepip' 2>/dev/null || need+=(python3-venv)
[ ${#need[@]} -eq 0 ] || apt_install "${need[@]}"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10 or newer is needed (found $(python3 -V))"

# 2. Docker: the miner tests its PoCs in the same sandbox images the validator uses
if ! docker info >/dev/null 2>&1; then
  if [ $wsl -eq 1 ]; then
    die "Docker is not reachable from WSL. Start Docker Desktop on Windows and turn on
       Settings > Resources > WSL integration for this distribution, then run this again."
  fi
  if ! command -v docker >/dev/null && command -v apt-get >/dev/null; then
    pkgs=(docker.io)
    apt-cache show docker-buildx >/dev/null 2>&1 && pkgs+=(docker-buildx)
    apt_install "${pkgs[@]}"
  fi
  if command -v docker >/dev/null && command -v systemctl >/dev/null && ! $sudo_cmd docker info >/dev/null 2>&1; then
    say "starting Docker"
    tty_in $sudo_cmd systemctl enable --now docker >/dev/null 2>&1 || true
  fi
  if ! docker info >/dev/null 2>&1 && [ -n "$sudo_cmd" ] && sudo docker info >/dev/null 2>&1; then
    tty_in sudo usermod -aG docker "$USER"
    die "added $USER to the docker group. Log out and in again, then run this again."
  fi
  docker info >/dev/null 2>&1 || die "Docker is not reachable. Install it (Ubuntu: sudo apt-get install docker.io), add yourself to the
       docker group (sudo usermod -aG docker \$USER), log in again, then run this again."
fi

# 3. Code
if [ -d "$DIR/.git" ]; then
  say "updating $DIR"
  git -C "$DIR" pull --ff-only -q
else
  say "downloading Reproof into $DIR"
  git clone -q "$REPO" "$DIR"
fi
cd "$DIR"

# 4. Python environment
extras="chain"; [ "$POLICY" = agent ] && extras="chain,agent"
[ -x .venv/bin/python ] || python3 -m venv .venv
say "installing Python packages (the first time takes a few minutes)"
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -e ".[$extras]"

# 5. Sandbox images. On WSL 2 the build steps use the host's network: with mirrored networking,
#    containers on Docker's default bridge cannot reach WSL's DNS server.
[ $wsl -eq 1 ] && export REPROOF_BUILD_NETWORK="${REPROOF_BUILD_NETWORK:-host}"
for d in evm c; do
  image="reproof-$d:0.1"
  if docker image inspect "$image" >/dev/null 2>&1; then
    say "image $image is already built"
  else
    say "building $image (a few minutes, once)"
    if ! "docker/reproof-$d/build.sh"; then
      [ "${REPROOF_BUILD_NETWORK:-}" = host ] && die "building $image failed"
      warn "building $image failed; trying again on the host's network (fixes DNS inside build steps)"
      REPROOF_BUILD_NETWORK=host "docker/reproof-$d/build.sh" || die "building $image failed"
    fi
  fi
done

# 6. Wallet
wallets="$HOME/.bittensor/wallets"
if [ ! -f "$wallets/$WALLET/coldkeypub.txt" ]; then
  say "creating wallet $WALLET. Write the mnemonic down: it is shown once and is the only way back to these keys."
  tty_in .venv/bin/btcli wallet create -w "$WALLET" -H "$HOTKEY"
elif [ ! -f "$wallets/$WALLET/hotkeys/$HOTKEY" ]; then
  say "creating hotkey $HOTKEY in wallet $WALLET"
  tty_in .venv/bin/btcli wallet new-hotkey -w "$WALLET" -H "$HOTKEY"
fi
coldkey="$(.venv/bin/python -c 'import json,sys; print(json.load(open(sys.argv[1]))["ss58Address"])' \
  "$wallets/$WALLET/coldkeypub.txt" 2>/dev/null || true)"

# 7. The address the validator will connect to
ip_args=()
if [ -n "${REPROOF_EXTERNAL_IP:-}" ]; then
  ip_args=(--external-ip "$REPROOF_EXTERNAL_IP"); shown="$REPROOF_EXTERNAL_IP"
elif [ "${REPROOF_LAN:-0}" = 1 ]; then
  shown="this machine's LAN address"           # the miner's default: its outbound address
else
  public="$(curl -fsS --max-time 10 https://api.ipify.org || true)"
  [ -n "$public" ] || die "could not look up your public IPv4; set REPROOF_EXTERNAL_IP"
  ip_args=(--external-ip "$public"); shown="$public"
fi

# A server with ufw turned on drops the validator's connections until the port is open.
if [ $wsl -eq 0 ] && command -v ufw >/dev/null && $sudo_cmd ufw status 2>/dev/null | grep -q "Status: active"; then
  say "opening TCP port $PORT in ufw"
  tty_in $sudo_cmd ufw allow "$PORT/tcp" >/dev/null
fi

cmd=(.venv/bin/reproof miner --network test --netuid "$NETUID" --wallet "$WALLET/$HOTKEY"
     --port "$PORT" "${ip_args[@]}" --policy "$POLICY" --register)

cat <<EOF

Reproof miner, subnet $NETUID on testnet
  coldkey    ${coldkey:-?}   (registration burns about 0.0005 test TAO from it)
  hotkey     $WALLET/$HOTKEY
  published  $shown, port $PORT
  policy     $POLICY

The validator must be able to open TCP port $PORT on that address. If the coldkey has no
test TAO yet, the miner waits and checks again every minute.
EOF
[ $wsl -eq 1 ] && echo "On WSL 2, scripts/windows/install-miner.ps1 sets up mirrored networking and the firewall rule."
echo

if [ "${REPROOF_NO_START:-0}" = 1 ]; then
  echo "Start it with:"
  echo "  cd $DIR && ${cmd[*]}"
  exit 0
fi
say "starting the miner (Ctrl-C stops it; it asks for the coldkey password to pay the burn)"
# Over SSH, run it in tmux so it keeps running after you log out. A later run replaces that session.
# tmux refuses a terminal opened as /dev/tty, so it gets the terminal's own device (/dev/pts/N).
if [ -n "${SSH_CONNECTION:-}" ] && [ -z "${TMUX:-}${STY:-}" ] && [ "${REPROOF_NO_TMUX:-0}" != 1 ]; then
  term=""
  if [ -t 0 ]; then
    term="$(tty)"
  else
    t="$(ps -o tty= -p $$ 2>/dev/null | tr -d ' ')"
    [ -n "$t" ] && [ "$t" != "?" ] && [ -c "/dev/$t" ] && term="/dev/$t"
  fi
  if [ -n "$term" ]; then
    command -v tmux >/dev/null || apt_install tmux
    tmux kill-session -t reproof 2>/dev/null || true
    say "in tmux session 'reproof': leave it running with Ctrl-b d, come back with: tmux attach -t reproof"
    sleep 3
    run="$(printf '%q ' "${cmd[@]}")"
    exec tmux new-session -s reproof -c "$DIR" "$run; echo; echo 'The miner stopped. Press Enter to close.'; read -r _" <"$term"
  fi
  warn "found no terminal for tmux; the miner runs in this session and stops when it closes"
fi
tty_in exec "${cmd[@]}"
