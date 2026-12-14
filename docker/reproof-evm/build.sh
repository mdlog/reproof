#!/usr/bin/env bash
# Builds the sandbox image. The oracle script is copied in so the image is self-contained.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
ctx="$(mktemp -d)"
trap 'rm -rf "$ctx"' EXIT
cp "$here/Dockerfile" "$ctx/"
cp "$here/../../reproof/sandbox/evm_oracle.py" "$ctx/"
# REPROOF_BUILD_NETWORK=host runs the build steps on the host's network: on WSL 2 with mirrored
# networking the default bridge cannot reach WSL's DNS server, so downloads fail.
docker build ${REPROOF_BUILD_NETWORK:+--network "$REPROOF_BUILD_NETWORK"} -t "${REPROOF_EVM_IMAGE:-reproof-evm:0.1}" "$ctx"
