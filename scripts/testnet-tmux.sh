#!/usr/bin/env bash
# Runs the validator and the three demo miners of a testnet subnet in one tmux session.
#
#   scripts/testnet-tmux.sh <netuid>        # then: tmux attach -t reproof<netuid>
#
# Each process is started again 60 s after it exits. Logs and the validator's state go to
# runs/testnet-<netuid>/. The miners register one after the other: every registration raises the
# subnet's price for the next one, and each miner waits until its coldkey can pay (Chain.register).
set -euo pipefail
netuid=${1:?usage: scripts/testnet-tmux.sh <netuid>}
cd "$(dirname "$0")/.."
run=runs/testnet-$netuid
session=reproof$netuid
mkdir -p "$run/state" "$run/intake"

keep() {    # keep <log name> <command>: run the command forever, appending its output to the log
  local log=$run/$1.log
  printf 'while :; do PYTHONUNBUFFERED=1 %s 2>&1 | tee -a %q; echo "$(date -Is) exited; starting again in 60 s" | tee -a %q; sleep 60; done' "$2" "$log" "$log"
}
after() {   # after <log name>: wait until that miner has reported its UID
  printf 'until grep -qs "miner uid" %q; do sleep 30; done; ' "$run/$1.log"
}
miner() {   # miner <n> <policy>
  echo ".venv/bin/reproof miner --network test --netuid $netuid --wallet reproof_m$1/default --policy $2" \
       "--host 127.0.0.2 --external-ip 127.0.0.2 --port 809$1 --register"
}
validator=".venv/bin/reproof validator --network test --netuid $netuid --wallet reproof/validator --runtime docker"
validator+=" --state-dir $run/state --intake $run/intake --allow-private-endpoints"
# Canary cases kept on this machine only (never committed): REPROOF_PRIVATE_CORPUS, default ~/.reproof/private-corpus.
private=${REPROOF_PRIVATE_CORPUS:-$HOME/.reproof/private-corpus}
if [[ -d $private ]]; then validator+=" --private-corpus $(printf %q "$private")"; fi

tmux new-session -d -s "$session" -c "$PWD" -n validator "$(keep validator "$validator")"
tmux new-window -d -t "$session" -c "$PWD" -n m1 "$(keep miner1 "$(miner 1 reference)")"
tmux new-window -d -t "$session" -c "$PWD" -n m2 "$(after miner1)$(keep miner2 "$(miner 2 lazy_refuter)")"
tmux new-window -d -t "$session" -c "$PWD" -n m3 "$(after miner2)$(keep miner3 "$(miner 3 slop_confirmer)")"
# Optional: REPROOF_STATUS_REPO=owner/repo also asks GitHub to rebuild that repository's public
# status page every 30 minutes (scripts/status-kick.sh), as a backup for GitHub's own cron, and uploads
# the validator's signed report to the repository's `validator-report` release.
if [[ -n ${REPROOF_STATUS_REPO:-} ]]; then
    tmux new-window -d -t "$session" -c "$PWD" -n status \
        "REPROOF_REPORT_STATE=$(printf %q "$run/state") REPROOF_REPORT_WALLET=reproof/validator REPROOF_REPORT_NETUID=$netuid scripts/status-kick.sh $(printf %q "$REPROOF_STATUS_REPO") 2>&1 | tee -a $(printf %q "$run/status-kick.log")"
fi
tmux list-windows -t "$session"
