#!/usr/bin/env bash
# Builds the C sandbox image. The oracle script is copied in so the image is self-contained.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
ctx="$(mktemp -d)"
trap 'rm -rf "$ctx"' EXIT
cp "$here/Dockerfile" "$ctx/"
cp "$here/../../reproof/sandbox/c_oracle.py" "$ctx/"
docker build -t "${REPROOF_C_IMAGE:-reproof-c:0.1}" "$ctx"
