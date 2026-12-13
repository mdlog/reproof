# Sandbox image for the EVM oracle: forge and anvil pinned by version, solc
# installed at build time so nothing is fetched at run time (the container has no network).
FROM ghcr.io/foundry-rs/foundry:v1.5.1 AS foundry

FROM python:3.12-slim
ARG SOLC=0.8.28
COPY --from=foundry /usr/local/bin/forge /usr/local/bin/anvil /usr/local/bin/
ENV HOME=/opt/reproof FOUNDRY_DISABLE_NIGHTLY_WARNING=1 NO_COLOR=1
# One throwaway build makes forge download the pinned compiler into $HOME/.svm.
RUN mkdir -p /opt/reproof/warm/src && cd /opt/reproof/warm \
 && printf '[profile.default]\nsrc = "src"\nsolc = "%s"\n' "$SOLC" > foundry.toml \
 && printf '// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\ncontract Warm {}\n' > src/Warm.sol \
 && forge build && cd / && rm -rf /opt/reproof/warm /opt/reproof/.foundry \
 && chmod -R a+rX /opt/reproof
COPY evm_oracle.py /opt/reproof/evm_oracle.py
ENTRYPOINT ["python3", "/opt/reproof/evm_oracle.py"]
