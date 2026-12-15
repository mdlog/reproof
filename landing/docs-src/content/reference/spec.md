---
title: Spec format
description: The JSON that says which effect would make a report true, with its run parameters, every EVM effect kind and the C sanitizer crash.
---

A spec tells the oracle what "the report is true" means for one snapshot, in terms it can measure. It is written by whoever owns the scope, such as a bounty program, never by the reporter, so a reporter cannot redefine success. Miners see the spec with every task, and the oracle checks every PoC against it. The oracle itself is described on [Oracle and sandbox](/docs/how-it-works/oracle/).

## EVM spec

```json
{
  "setup_value_wei": "10000000000000000000",
  "attacker_budget_wei": "1000000000000000000",
  "run_value_wei": "0",
  "effects": [{"kind": "eth_drained", "of_getter": "target()", "max_remaining_wei": "1000000000000000000"}]
}
```

| Field | Default | Meaning |
|---|---|---|
| `setup_value_wei` | `"0"` | Wei sent with the deployment of `Setup` |
| `attacker_budget_wei` | `"0"` | The attacker account's balance before the exploit is deployed |
| `run_value_wei` | `"0"` | Wei the attacker sends with the call to `run(setup)` |
| `gas_limit` | `25000000` | Gas limit of each transaction. The block gas limit is 30,000,000 |
| `build_timeout_s` | `120` | Seconds allowed for compiling |
| `effects` | required | One or more effects. Every one must hold |

Write amounts as decimal strings, as the corpus does. The oracle converts each one to an integer.

### How the oracle runs it

1. It compiles the snapshot and the miner's exploit with Solidity 0.8.28 for cancun, optimizer on (200 runs), offline, with no FFI.
2. It starts a fresh local chain (chain id 31337, cancun, gas price 0, a fixed start timestamp).
3. A deployer account deploys `Setup` with `setup_value_wei`.
4. The attacker account's balance is set to `attacker_budget_wei`.
5. The oracle reads the state that each effect refers to: the "before" values.
6. The attacker account deploys `Exploit`, then calls `run(setup)` once with `run_value_wei`.
7. The oracle reads the same state again, the "after" values, and judges each effect.

The gas price is 0, so gas never counts against the attacker's profit. A `run` call that reverts is recorded as such, and the effects are still judged from the chain state that follows.

### Effect kinds

| `kind` | Fields | Holds when |
|---|---|---|
| `eth_profit` | `min_wei` | The attacker gains at least `min_wei`: the attacker account's balance after, plus the `Exploit` contract's, minus the attacker account's balance before |
| `erc20_profit` | `token_getter`, `min` | The attacker gains at least `min` of the token at `token_getter`, counted the same way |
| `eth_drained` | `of_getter`, `max_remaining_wei` (default `"0"`) | The contract at `of_getter` holds at most `max_remaining_wei` |
| `erc20_drained` | `of_getter`, `token_getter`, `max_remaining` (default `"0"`) | The contract at `of_getter` holds at most `max_remaining` of the token at `token_getter` |
| `storage_changed` | `of_getter`, `slot` | The storage word at `slot` of the contract at `of_getter` differs from before |
| `predicate` | `sig` (default `effect(address,address)`) | The Setup function `sig`, called with the attacker account and the `Exploit` address, returns true |

`slot` is passed unchanged as the position argument of `eth_getStorageAt`, so write it as a hex string such as `"0x0"`. A `predicate` function is one you add to `Setup`; before the exploit, it is called with the zero address in place of `Exploit`.

> [!NOTE]
> The four corpus cases use `eth_profit`, `eth_drained`, `erc20_profit` and `erc20_drained`. No corpus case or test uses `storage_changed` or `predicate` yet.

### Getters

Every `*_getter` field names a function on `Setup`, by its signature, that returns an address. `"of_getter": "target()"` means "the address `Setup.target()` returns". A getter that `Setup` does not define makes the task fail with `Setup has no getter <signature>`. Contract names in a snapshot change from task to task for canaries, and getters on `Setup` are how both the spec and the exploit find the contracts under test.

### Rules

- **Every effect must hold.** The report counts as reproduced only when all listed effects hold after the run. An empty list never reproduces, and `reproof check submit` refuses it.
- **An effect that already holds proves nothing.** If an effect holds before the exploit runs, for example `eth_drained` with a cap above the contract's starting balance, the oracle stops with `effect <kind> already holds before the exploit; the task is broken`. That counts as a fault of the task, not of the miner.
- **The oracle decides from chain state.** Events, return values and anything else the exploit says about itself are ignored.

### Examples

These come from the public corpus. A contract drained of all 10 ETH, by an attacker who starts with nothing:

```json
{
  "setup_value_wei": "10000000000000000000",
  "attacker_budget_wei": "0",
  "run_value_wei": "0",
  "effects": [
    {"kind": "eth_profit", "min_wei": "10000000000000000000"},
    {"kind": "eth_drained", "of_getter": "target()", "max_remaining_wei": "0"}
  ]
}
```

An attacker who starts with 1 ETH, sends it with the call to `run`, and must end at least 9 ETH ahead:

```json
{
  "setup_value_wei": "10000000000000000000",
  "attacker_budget_wei": "1000000000000000000",
  "run_value_wei": "1000000000000000000",
  "effects": [{"kind": "eth_profit", "min_wei": "9000000000000000000"}]
}
```

A token drain, measured on both sides:

```json
{
  "setup_value_wei": "0",
  "attacker_budget_wei": "0",
  "run_value_wei": "0",
  "effects": [
    {"kind": "erc20_profit", "token_getter": "token()", "min": "400000000000000000000000"},
    {"kind": "erc20_drained", "token_getter": "token()", "of_getter": "target()", "max_remaining": "0"}
  ]
}
```

## C spec

```json
{"runs": 3, "run_timeout_s": 10,
 "effects": [{"kind": "sanitizer_crash", "type": "heap-buffer-overflow", "in_function": "parse_record", "in_file": "record.c"}]}
```

| Field | Default | Meaning |
|---|---|---|
| `runs` | `3` | Separate runs of the PoC input. The crash must happen in every one |
| `run_timeout_s` | `10` | Seconds per run |
| `match_frames` | `3` | How many of the top stack frames inside the snapshot are searched for `in_function` and `in_file` |
| `build_timeout_s` | `120` | Seconds allowed for compiling the snapshot |
| `effects` | required | One or more `sanitizer_crash` effects |

A `sanitizer_crash` effect has these fields:

| Field | Required | Meaning |
|---|---|---|
| `type` | yes | The ASan or UBSan error type, for example `heap-buffer-overflow` |
| `in_function` | no | A function that must appear among the top frames inside the snapshot |
| `in_file` | no | A file, relative to the snapshot, that must appear among those frames |

When both `in_function` and `in_file` are given, they must match the same frame. A function name also matches compiler-made clones such as `parse_record.cold`.

### How the oracle runs it

1. It compiles every `.c` file in the snapshot together with its own driver, using clang 18 with `-fsanitize=address,undefined -fno-sanitize-recover=all -g -O1 -fno-omit-frame-pointer`. The driver reads one input file and passes it to `LLVMFuzzerTestOneInput` in `harness.c`.
2. It runs the harness on an empty input. If that crashes, times out or exits with an error, the task is broken.
3. It decodes the miner's `poc.b64` (at most 128 KiB) and runs it `runs` times.
4. A run counts only if the program exits with the sanitizers' own exit code and the sanitizer log, which the program never writes to, holds a report of the named type at the named place. The program's own output is discarded, so an input cannot forge a report. Leak detection is off.

### Crash types

AddressSanitizer types are taken from the report's headline: `heap-buffer-overflow`, `stack-buffer-overflow`, `global-buffer-overflow`, `heap-use-after-free`, `double-free`, `bad-free`, `allocation-size-too-big` and the others ASan prints. UndefinedBehaviorSanitizer types use UBSan's check names, for example `signed-integer-overflow`, `unsigned-integer-overflow`, `invalid-shift-exponent`, `invalid-shift-base`, `integer-divide-by-zero`, `out-of-bounds-index`, `null-pointer-use`, `misaligned-pointer-use` and `pointer-overflow`.

Types are compared in lowercase, and these spellings are accepted for the same check:

| You write | Matches |
|---|---|
| `shift-exponent` | `invalid-shift-exponent` |
| `shift-base` | `invalid-shift-base` |
| `bounds`, `array-bounds` | `out-of-bounds-index` |
| `null` | `null-pointer-use` |
| `alignment` | `misaligned-pointer-use` |
| `bool` | `invalid-bool-load` |
| `enum` | `invalid-enum-load` |
| `vla-bound` | `non-positive-vla-index` |
| `unreachable` | `unreachable-call` |
| `attempting-double-free` | `double-free` |
| `use-after-free` | `heap-use-after-free` |

The six C cases in the public corpus use `heap-buffer-overflow`, `stack-buffer-overflow`, `double-free`, `heap-use-after-free` and `invalid-shift-exponent`.

## Writing a good spec

- **Start from your scope.** Name the effect that would make the report worth paying for, not the effect the reporter claims.
- **Make sure it cannot hold at the start.** Fund `Setup` so that a drain or a profit is a real change, and set caps below the starting balance.
- **Leave room for partial exploits when they count.** A `max_remaining_wei` above zero accepts a drain that leaves dust behind.
- **Expose what the spec needs through `Setup`.** Add a getter for every contract and token the effects refer to.
- **For C, name the place.** `in_function` and `in_file` tie the crash to the code the report is about, so an input that crashes somewhere else does not count.
