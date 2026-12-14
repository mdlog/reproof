#!/usr/bin/env bash
# Asks GitHub to rebuild the public status page every 30 minutes.
#
#   scripts/status-kick.sh <owner/repo> [seconds]     # e.g. scripts/status-kick.sh mdlog/reproof
#
# The workflow .github/workflows/status-page.yml has its own cron, but GitHub runs scheduled
# workflows on a best-effort basis: on 14 Dec 2026 it skipped every slot for almost three hours.
# This loop sends a workflow_dispatch through the GitHub CLI (`gh`, signed in with rights to run
# workflows on the repository). The chain snapshot itself is still taken on GitHub's runner, from the
# public testnet RPC.
#
# With REPROOF_REPORT_STATE (the validator's --state-dir) and REPROOF_REPORT_WALLET (COLD/HOT) set,
# each pass first writes the validator's signed report (status/validator_report.py) and uploads it to
# the repository's `validator-report` release, which the page shows as self-reported. That report is
# the only thing this machine contributes; it holds counts, never case names, code or PoCs.
set -u
repo=${1:?usage: scripts/status-kick.sh <owner/repo> [seconds]}
every=${2:-1800}
here=$(cd "$(dirname "$0")/.." && pwd)
report="$here/runs/validator-report.json"
while :; do
    if [ -n "${REPROOF_REPORT_STATE:-}" ] && [ -n "${REPROOF_REPORT_WALLET:-}" ]; then
        if "$here/.venv/bin/python" "$here/status/validator_report.py" --state "$REPROOF_REPORT_STATE" \
               --wallet "$REPROOF_REPORT_WALLET" --network "${REPROOF_REPORT_NETWORK:-test}" \
               --netuid "${REPROOF_REPORT_NETUID:?set REPROOF_REPORT_NETUID}" --out "$report" \
           && gh release upload validator-report "$report" --clobber --repo "$repo" >/dev/null 2>&1; then
            echo "$(date -Is) uploaded the signed validator report"
        else
            echo "$(date -Is) could not write or upload the validator report"
        fi
    fi
    if gh workflow run status-page.yml --repo "$repo" --ref main >/dev/null 2>&1; then
        echo "$(date -Is) asked GitHub to rebuild the status page of $repo"
    else
        echo "$(date -Is) could not dispatch status-page.yml on $repo (gh signed in? network?)"
    fi
    sleep "$every"
done
