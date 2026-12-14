#!/usr/bin/env bash
# Asks GitHub to rebuild the public status page every 30 minutes.
#
#   scripts/status-kick.sh <owner/repo> [seconds]     # e.g. scripts/status-kick.sh mdlog/reproof
#
# The workflow .github/workflows/status-page.yml has its own cron, but GitHub runs scheduled
# workflows on a best-effort basis: on 14 Dec 2026 it skipped every slot for almost three hours.
# This loop only sends a workflow_dispatch through the GitHub CLI (`gh`, signed in with rights to
# run workflows on the repository). The snapshot itself is still taken on GitHub's runner, from the
# public testnet RPC: nothing is read from this machine.
set -u
repo=${1:?usage: scripts/status-kick.sh <owner/repo> [seconds]}
every=${2:-1800}
while :; do
    if gh workflow run status-page.yml --repo "$repo" --ref main >/dev/null 2>&1; then
        echo "$(date -Is) asked GitHub to rebuild the status page of $repo"
    else
        echo "$(date -Is) could not dispatch status-page.yml on $repo (gh signed in? network?)"
    fi
    sleep "$every"
done
