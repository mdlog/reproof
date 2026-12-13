#!/usr/bin/env bash
# Builds the sandbox image. The oracle script is copied in so the image is self-contained.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
ctx="$(mktemp -d)"
trap 'rm -rf "$ctx"' EXIT
cp "$here/Dockerfile" "$ctx/"
cp "$here/../../reproof/sandbox/evm_oracle.py" "$ctx/"
docker build -t "${REPROOF_EVM_IMAGE:-reproof-evm:0.1}" "$ctx"
