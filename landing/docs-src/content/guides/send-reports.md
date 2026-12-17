---
title: Send reports
description: Hand the subnet a bug report and the code it is about, then read back a verdict you can check on your own machine.
---

This guide is for whoever receives bug reports: a bounty program, an audit contest, or a protocol team. You give the subnet three things: the code, the report, and the effect that would make the report true. A validator mixes the report in with its canaries, miners try to prove it, and you get back one of three verdicts.

> [!IMPORTANT]
> The testnet validator takes EVM reports over HTTPS at [95-111-229-97.sslip.io](https://95-111-229-97.sslip.io/), since 16 December 2026. You need an API key: ask for one in a [GitHub issue](https://github.com/mdlog/reproof/issues), without putting the report or the code in it. [Through a hosted intake](#through-a-hosted-intake) shows the commands. Those with `--intake` and `--state` are for a validator of your own (see [Run a validator](/docs/guides/run-a-validator/)).

## Before you start

You need:

- Reproof installed, as in the [Quickstart](/docs/get-started/quickstart/).
- The validator's intake directory (its `--intake` flag) and state directory (its `--state-dir` flag). On the testnet deployment these are `runs/testnet-709/intake` and `runs/testnet-709/state`, relative to the repository.
- Docker with the `reproof-evm` image (`docker/reproof-evm/build.sh`) if you want to re-run a PoC yourself. For C code, the `reproof-c` image (`docker/reproof-c/build.sh`).

## What you send

| Part | What it is | Who writes it |
|---|---|---|
| Snapshot | A directory with the code under test | You, from the code in scope |
| Report | The report as the reporter wrote it, in markdown | The reporter |
| Spec | JSON naming the effect that would make the report true | You, from your program's scope |

### The snapshot

For EVM code, the snapshot is a directory of Solidity files. It must include `Setup.sol`, which defines `contract Setup`. Setup deploys the system under test and exposes the contracts the spec refers to through getters such as `target()`:

```solidity
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {Vault} from "./Vault.sol";

contract Setup {
    Vault public immutable vault;

    constructor() payable {
        vault = new Vault();
        vault.deposit{value: msg.value}();
    }

    function target() external view returns (address) {
        return address(vault);
    }
}
```

`reproof check submit` reads every `.sol` file under the directory, including subdirectories, and skips files and directories whose names start with a dot. The whole snapshot may be at most 2 MiB. The oracle compiles it with Solidity 0.8.28 for the cancun EVM version, so pragmas must accept 0.8.28.

### The report

Pass the report unchanged. Miners read it; the validator never judges it by its wording. A report that sounds confident earns nothing on its own: only a PoC that reproduces in the validator's sandbox makes it `confirmed`.

### The spec

The spec says what "exploited" means for this report, in terms the oracle can measure: balances and storage before and after the PoC runs. It comes from your program's scope, not from the reporter, so a reporter cannot redefine success. A typical spec:

```json
{
  "setup_value_wei": "10000000000000000000",
  "attacker_budget_wei": "1000000000000000000",
  "run_value_wei": "0",
  "effects": [{"kind": "eth_drained", "of_getter": "target()", "max_remaining_wei": "1000000000000000000"}]
}
```

This one funds Setup with 10 ETH, gives the attacker 1 ETH, and counts the report as true if the contract at `target()` holds at most 1 ETH after the PoC runs. Every effect in the list must hold. An effect that already holds before the PoC runs proves nothing, and the oracle treats such a task as broken. All fields and effect kinds are in the [spec reference](/docs/reference/spec/#effect-kinds).

## Submit and read the verdict

{{steps}}
1. **Submit the report.** `reproof check submit` checks the submission, writes it to the intake directory and prints a submission id: the snapshot's folder name (or `--name`), lowercased, followed by eight hex digits.

    ```bash
    reproof check submit --intake runs/testnet-709/intake \
      --snapshot ./my-target --report ./report.md --spec ./spec.json
    ```

2. **Wait for the verdict.** `reproof check wait` polls every 10 seconds for up to an hour (`--poll`, `--timeout`). `--out` writes a confirmed report's PoC to that directory.

    ```bash
    reproof check wait <id> --intake runs/testnet-709/intake \
      --state runs/testnet-709/state --out ./poc
    ```

3. **Re-run the PoC yourself.** For a confirmed report, `reproof check replay` runs the subnet's PoC against the snapshot you submitted, under your spec, in the same Docker sandbox, on your machine. You do not have to trust the validator.

    ```bash
    reproof check replay <id> --intake runs/testnet-709/intake \
      --state runs/testnet-709/state
    ```
{{/steps}}

`reproof check status <id>` takes the same `--intake` and `--state` flags and prints the current state once, without waiting.

### Through a hosted intake

If the operator runs `reproof gateway`, you get an address and an API key, and the same commands work from any machine. `--gateway` takes the place of `--intake` and `--state`:

```bash
export REPROOF_API_KEY=rpf_...
reproof check submit --gateway https://95-111-229-97.sslip.io \
  --snapshot ./my-target --report ./report.md --spec ./spec.json
reproof check wait <id> --gateway https://95-111-229-97.sslip.io --out ./poc
reproof check replay <id> --gateway https://95-111-229-97.sslip.io \
  --snapshot ./my-target --spec ./spec.json
```

`replay` fetches the PoC and runs it on your files, not on the operator's copy. The address also serves a web form. You see only the reports sent with your own key. The API and the setup are in [`docs/GATEWAY.md`](https://github.com/mdlog/reproof/blob/main/docs/GATEWAY.md).

### Rejected submissions

`check submit` refuses a submission the validator could not run, and prints the reason:

| Message | Fix |
|---|---|
| `the snapshot is empty` | Point `--snapshot` at the directory with the code; only `.sol` files count for EVM |
| `an EVM snapshot needs Setup.sol (...)` | Add `Setup.sol` with `contract Setup` and the getters the spec uses |
| `a C snapshot needs harness.c with LLVMFuzzerTestOneInput and no main()` | See [C code](#c-code) |
| `the snapshot is N bytes; the limit is 2097152` | Trim the snapshot to the contracts in scope |
| `the spec lists no effects: ...` | Add at least one effect |
| `unknown effect ...` | Use an effect kind from the [spec reference](/docs/reference/spec/#effect-kinds) |
| `illegal path ...` | Use relative paths of letters, digits, `_`, `-` and `.` |
| `the message to a miner would be N bytes; ...` | Trim the snapshot or the report |
| `the report is empty` | Check the `--report` path |
| `unknown domain ...: evm or c` | Use `--domain evm` (the default) or `--domain c` |

## The three verdicts

| Verdict | Meaning | What to do |
|---|---|---|
| `confirmed` | A miner's PoC reproduced the spec's effect in the validator's sandbox. The PoC is attached | Re-run it with `check replay`, then handle the report as valid |
| `likely_invalid` | No PoC reproduced, and the miners that refuted the report have, together, a canary skill of at least 0.9, private canaries included | Treat it as a well-founded opinion, not a proof |
| `undecided` | Neither of the above | Triage it by hand, as you would without the subnet |

A fourth status, `failed`, is not a verdict. It means the validator could not run what you sent: the code does not build, Setup reverts, the spec names a getter that does not exist, or the effect already holds without any PoC. The reason, such as the compiler's message, comes with it. No miner saw the report; fix it and send it again.

`confirmed` is a proof: one miner is enough, and you can check it without trusting the validator. `likely_invalid` is an opinion weighted by track record. A miner's skill is its informedness on canaries (true-positive rate plus true-negative rate, minus one), at most 1.0. A miner that refutes everything has a skill of 0 and moves nothing. How the threshold was chosen is on the [Verdicts](/docs/how-it-works/verdicts/) page.

A confirmed verdict looks like this:

```text
<id>: confirmed
  time to verdict  <seconds> s (block <block>)
  miners asked     <n>: <c> confirm, <r> refute, <a> abstain
  proved by        <hotkey prefix>...
  root cause       <file:function (note)>
  The PoC reproduced the spec's effect in the validator's sandbox. `reproof check replay` re-runs it on this machine.
```

Before the verdict exists, `check status` reports `queued` (still in the intake) or `judged, verdict not written yet`. An id the validator has never seen reports `unknown`. `check status` and `check wait` exit with 0 on any of the three verdicts and with 2 otherwise (`failed`, or no verdict yet). `check replay` exits with 0 when the PoC reproduced on your machine and 1 when it did not, and prints a line such as:

```text
<id>: REPRODUCED on this machine (docker, stage done, 0.3 s)
```

followed by the before and after values of each effect.

## What happens in between

1. The validator takes a waiting report into about one task in four. With its default of 6 tasks per round, a report is usually picked up within one round.
2. It runs the code once with a PoC that does nothing. Code that cannot run gets the status `failed` here, before any miner sees it.
3. It sends the report, under a new task id and with a salted copy of the snapshot, to four miners drawn at random. The task does not say that it is a live report.
4. Each miner commits to an answer before any answer is revealed. A miner that confirms must attach a PoC.
5. The validator re-runs every revealed PoC in its own sandbox. The first one that reproduces makes the report `confirmed`.
6. An `undecided` report goes round once more, to every miner that is online and with 300 seconds instead of 120.
7. The validator writes the verdict to `<state-dir>/verdicts/` and moves your submission to `<intake>/done/`.

The [Round lifecycle](/docs/how-it-works/round/) page covers each step.

## Measured on testnet

On 14 December 2026, six reports built from the public corpus were sent to the subnet 709 validator through `reproof check submit`:

- Time to verdict was 14 to 70 seconds. Most of it is the wait for the validator to pick the report.
- Sandbox time was under 2 seconds per report. Only PoCs attached to a CONFIRM are run.
- Both real reports came back `confirmed`, and `check replay` reproduced their PoCs on the submitter's machine in 0.3 and 0.2 seconds.

The record is [`docs/PILOT.md`](https://github.com/mdlog/reproof/blob/main/docs/PILOT.md). The reference miner already knows these bug classes, so this run measures the delivery path, not how the subnet handles code nobody has seen.

On 16 December 2026, three more reports on a public corpus case went through the hosted intake from another machine: a true one came back `confirmed` in 22 seconds, a false one `likely_invalid` in 89 seconds, and one whose code does not compile `failed`, with the compiler's message.

## C code

Pass `--domain c`. The snapshot is a directory of `.c` and `.h` files. It must include `harness.c`, which defines the OSS-Fuzz entry point and no `main`:

```c
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
```

A PoC is the bytes of one input; miners never send code. The spec names the sanitizer crash that would make the report true:

```json
{"runs": 3, "run_timeout_s": 10,
 "effects": [{"kind": "sanitizer_crash", "type": "heap-buffer-overflow", "in_function": "parse_record", "in_file": "record.c"}]}
```

The oracle builds the snapshot with clang 18 under ASan and UBSan. The report is confirmed when every run dies with that crash type and the named function and file are among the top frames inside the snapshot. The harness must also survive an empty input. Details are in the [spec reference](/docs/reference/spec/#c-spec).

## Before you send

> [!WARNING]
> The report and the code go to the miners the validator picked, and miners are run by other people. Do not send code under an embargo you are not allowed to share.

An operator can name miners it trusts (`reproof validator --trusted-miners`). A report sent with `--restricted` then goes only to those. That limits who receives the code; it does not stop a trusted miner from keeping it, and fewer miners means `undecided` is more likely.

## Limits today

- Two domains, on pinned toolchains: EVM (Solidity 0.8.28, cancun, Foundry with no network access) and C (clang 18 with ASan and UBSan).
- One of the honest miners that answer on testnet (UID 5) runs the `reference` policy. It does not use AI, does not read the report, and confirms only bug classes its technique library knows. The other two (UIDs 1 and 6) run the `agent` policy, for EVM only.
- How the subnet handles code no miner has seen has not been measured. The `agent` policy is built for it; see [Miner policies](/docs/guides/miner-policies/).
- Testnet emissions have no market value, and nobody pays per verdict yet. See [Limits and roadmap](/docs/reference/limits/).
