---
title: Oracle and sandbox
description: How a validator re-runs a miner's exploit and decides from observed state, not from the exploit's own claims, whether a report reproduced.
---

The oracle is the part of Reproof that decides whether a report is real. It is a script owned by the
validator that runs inside a container, re-runs a miner's exploit against the validator's own copy of the
code, and compares the result with a spec. A miner's answer, confidence and explanation do not change what the
oracle decides.

There is one oracle per domain:

| Domain | Oracle | Image | What a miner sends | What counts as reproduced |
|---|---|---|---|---|
| EVM smart contracts | [`evm_oracle.py`](https://github.com/mdlog/reproof/blob/main/reproof/sandbox/evm_oracle.py) | `reproof-evm:0.1` | Solidity: `Exploit.sol` and up to 15 more files | Every effect in the spec holds after the exploit and none held before it |
| C memory safety | [`c_oracle.py`](https://github.com/mdlog/reproof/blob/main/reproof/sandbox/c_oracle.py) | `reproof-c:0.1` | One file, `poc.b64`: the bytes of one input | Every run dies with the sanitizer report the spec names, in the function and file it names |

## The spec

Every task carries a spec. It comes from the program's scope or the canary case, not from the reporter, and
it says which observable effect would make the report true. For example, the public `reentrancy-vault` case
asks for at least 9 ETH of attacker profit:

```json
{
  "setup_value_wei": "10000000000000000000",
  "attacker_budget_wei": "1000000000000000000",
  "run_value_wei": "1000000000000000000",
  "effects": [{"kind": "eth_profit", "min_wei": "9000000000000000000"}]
}
```

The full set of fields is in the [Task spec reference](/docs/reference/spec/).

## EVM oracle

The snapshot must contain `Setup.sol` with `contract Setup`, which deploys the target in a known state. The
bundle must contain `Exploit.sol` with `contract Exploit` and `function run(address setup) external payable`.

{{steps}}
1. **Build the snapshot.** Foundry compiles `src/` with solc 0.8.28, offline, with `ffi` off and no file-system access. If the snapshot does not compile, the task is broken, and the miner is not blamed.
2. **Read the Setup artifact.** The compiled `Setup` is read now, while the build output holds only the snapshot, so nothing the miner sends can stand in for it.
3. **Build the exploit.** The bundle is compiled. A missing `Exploit.sol`, a compile error, no `contract Exploit`, no `run(address)` or a need for library linking is the miner's fault.
4. **Start a fresh chain.** A new local anvil chain is started for this run only.
5. **Deploy Setup.** A deployer account deploys `Setup` with `setup_value_wei`. The attacker account is given `attacker_budget_wei`.
6. **Observe before.** Each effect in the spec is measured on chain.
7. **Deploy and run the exploit.** The attacker deploys `Exploit` and calls `run(setup)` with `run_value_wei`. Each transaction has a gas limit of 25,000,000 by default.
8. **Observe after.** Each effect is measured again. If an effect already held before the exploit, the task is broken. The report is reproduced only if every effect holds after the run.
9. **Record a trace signature.** The calls the exploit made are condensed into a hash that ignores formatting and names. It is logged as a duplicate detector and is not used for scoring by default.
{{/steps}}

The miner's code is only compiled by solc and executed as EVM bytecode on a throwaway chain. It never runs as a
process, and because it runs in ordinary transactions rather than inside `forge test`, it has no cheatcodes.

### Effect kinds

| Kind | Holds when |
|---|---|
| `eth_profit` | The ETH held by the attacker account and the exploit contract grew by at least `min_wei` |
| `erc20_profit` | Their balance of a token, read from a `Setup` getter, grew by at least `min` |
| `eth_drained` | A contract named by a `Setup` getter holds at most `max_remaining_wei` (default 0) |
| `erc20_drained` | That contract's token balance is at most `max_remaining` (default 0) |
| `storage_changed` | A storage slot of a contract named by a `Setup` getter changed |
| `predicate` | `Setup.effect(address attacker, address exploit)` returns true |

## C oracle

The snapshot must contain `harness.c`, which defines the OSS-Fuzz entry point
`LLVMFuzzerTestOneInput`. No file in the snapshot defines `main`.

{{steps}}
1. **Build.** clang 18 compiles the snapshot with the oracle's own driver, under AddressSanitizer and UndefinedBehaviorSanitizer, with recovery off. A build failure is the task's fault.
2. **Decode the input.** `poc.b64` is decoded. It must be valid base64 and at most 128 KiB.
3. **Check the baseline.** The harness runs once on an empty input. If that crashes or times out, the task is broken.
4. **Run the input.** The input runs 3 times by default, each with a 10-second limit.
5. **Match.** Every run must die with the sanitizer report type the spec names. If the spec also names a function, a file or both, they must match one of the top 3 crash frames that lie in the snapshot.
{{/steps}}

The bundle is data only. A miner-supplied harness could stage the crash it claims, for example by calling an
internal function with arguments no real caller passes. With the entry point fixed by the task, a matching
crash means the bytes reach the bug through the interface the task declares. Sanitizer output goes to a log
file the program never writes to, and the program's own output is discarded, so an input that makes the target
print text cannot forge a report.

## Container isolation

The runner
([`reproof/sandbox/runner.py`](https://github.com/mdlog/reproof/blob/main/reproof/sandbox/runner.py)) writes
the snapshot, the bundle and the spec into a temporary workspace, starts one container per run, reads the
result and deletes the workspace.

| Control | Setting |
|---|---|
| Network | None (`--network none`) |
| Linux capabilities | All dropped (`--cap-drop ALL`) |
| Privilege escalation | Blocked (`--security-opt no-new-privileges`) |
| Root file system | Read-only, with a 256 MiB `/tmp` |
| User | The host user's uid and gid, not root |
| Memory | 2 GiB, no extra swap |
| CPU | 2 CPUs |
| Processes | At most 512 |
| Wall time | 240 s, then the container is killed |
| Container lifetime | Removed after the run (`--rm`) |

Before anything runs, the bundle is checked. An EVM bundle has at most 16 files and 256 KiB in total, each
name ends in `.sol` and uses only letters, digits, `_`, `.`, `/` and `-`, with no `..` or absolute paths, and
no name collides with a snapshot file. A C bundle is exactly one file, `poc.b64`. A snapshot is at most 2 MiB. A bundle that breaks these rules is rejected without being run, and that
counts as the miner's fault.

> [!WARNING]
> The testnet validator runs Docker with its default runtime, runc. The runner can pass another runtime, such
> as gVisor's `runsc`, through the `REPROOF_DOCKER_RUNTIME` environment variable, but the CLI has no flag for it
> and that path has not been exercised. Images are built locally and referenced by tag, not pinned by digest.

## Miner fault or oracle fault

Every run ends in one of three ways, and the difference matters for scoring:

| Result | Example | Scoring |
|---|---|---|
| Reproduced | The effect held after the exploit and not before | The CONFIRM is paid by speed rank |
| Not reproduced, miner's fault | The exploit does not compile, is too large to deploy, reverts, or changes nothing | The CONFIRM costs −0.5 |
| Oracle fault | The snapshot does not compile, `Setup` reverts, an effect held before the exploit, no result was written | Nothing either way |

A run that exceeds 240 s counts as not reproduced.

## Where sandboxes run

The same images run in three places, for three reasons:

| Who | Why | Runtime |
|---|---|---|
| Validator | Authoritative: its result decides scores and verdicts | `docker` by default; the CLI warns that anything else runs untrusted code on the host |
| Miner | Pre-flight: a miner tests its exploit before it commits, so it does not pay −0.5 for a failure it could have seen | `auto` by default: Docker if it is installed. Without Docker, EVM tasks use the host's Foundry and C tasks are not run. A Docker that does not answer is an outage, never a reason to run on the host |
| Report receiver | Independent check: `reproof check replay` re-runs a confirmed exploit against the submitted snapshot | `docker` by default |

In a two-minute window on 15 December 2026, 33 sandbox containers started on the machine that runs the
testnet validator and three miners, and 36 on a VPS that runs one miner. Results are cached by snapshot and
bundle, so the validator runs each distinct exploit once per task.
