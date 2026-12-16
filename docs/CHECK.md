# Sending a report to Reproof

This is for whoever receives bug reports: a bounty program, an audit contest, or a protocol team. You hand the subnet a report and the code it is about. The subnet answers in one of three ways (a fourth, `failed`, means the validator could not run what you sent):

- **confirmed**: a miner's PoC reproduced the claimed effect in the validator's sandbox. The PoC comes with the answer.
- **likely_invalid**: no PoC reproduced, and miners with a measured track record refuted the report.
- **undecided**: neither of the above. The report goes to a human, as it would without the subnet.

`confirmed` is a proof. You can re-run it yourself (see the last step below). `likely_invalid` is an opinion, weighted by how well each refuting miner has scored on canaries whose answer the validator knew.

## What you send

1. **The code**: a directory of Solidity files. It must include `Setup.sol`, which defines `contract Setup`. Setup deploys the system under test and exposes it through getters, for example `target()`.
2. **The report**, as the reporter wrote it, in markdown.
3. **The spec**: the on-chain effect that would make the report true. It comes from your program's scope, not from the reporter, so a reporter cannot redefine what "exploited" means.

A spec looks like this:

```json
{
  "setup_value_wei": "10000000000000000000",
  "attacker_budget_wei": "1000000000000000000",
  "run_value_wei": "0",
  "effects": [{"kind": "eth_drained", "of_getter": "target()", "max_remaining_wei": "1000000000000000000"}]
}
```

The effect kinds are:

| kind | holds when |
|---|---|
| `eth_profit` | the attacker gains at least `min_wei` |
| `erc20_profit` | the attacker gains at least `min` of the token at `token_getter` |
| `eth_drained` | the contract at `of_getter` holds at most `max_remaining_wei` |
| `erc20_drained` | the contract at `of_getter` holds at most `max_remaining` of the token at `token_getter` |
| `storage_changed` | a storage `slot` of the contract at `of_getter` changes |
| `predicate` | a Setup function you write, `effect(address,address)`, returns true |

Every listed effect must hold. An effect that already holds before the PoC runs proves nothing, and the oracle treats it that way.

## Steps

These commands run on the validator's machine. If the validator's operator hosts an intake, use `--gateway URL` in place of `--intake` and `--state` and run them anywhere: see [GATEWAY.md](GATEWAY.md).

The validator reads an intake directory (`reproof validator --intake DIR`) and writes verdicts to `<state-dir>/verdicts/`. On the testnet deployment these are `runs/testnet-709/intake` and `runs/testnet-709/state`.

1. **Submit the report.** The command prints a submission id.

   ```bash
   reproof check submit --intake runs/testnet-709/intake \
     --snapshot ./my-target --report ./report.md --spec ./spec.json
   ```

   It refuses a submission the validator could not run: no `Setup.sol`, no effects, an unknown effect, an empty report, or more than 2 MiB of code.

2. **Wait for the verdict.** `--out` writes a confirmed report's PoC to that directory.

   ```bash
   reproof check wait <id> --intake runs/testnet-709/intake --state runs/testnet-709/state --out ./poc
   ```

   It prints the time to the verdict and what each miner answered.

3. **Re-run the PoC yourself** (for a confirmed report):

   ```bash
   reproof check replay <id> --intake runs/testnet-709/intake --state runs/testnet-709/state
   ```

   This runs the subnet's PoC against your snapshot under your spec, in the same Docker sandbox, on your machine. You do not have to trust the validator.

## What happens in between

1. The validator mixes live reports with canaries. It takes a waiting report into about one task in four, so the report is usually picked up within one round.
2. It runs your code once with a PoC that does nothing. If the code does not build, Setup reverts, the spec names a getter that does not exist, or the effect already holds, the report comes back `failed` with the reason and no miner sees it.
3. It sends the report to four randomly chosen miners. They do not know which tasks are live.
4. Each miner commits to an answer before any answer is revealed. A miner that CONFIRMs must attach a PoC.
5. The validator re-runs every PoC in its own sandbox. The first one that reproduces makes the report `confirmed`.
6. If the result is `undecided`, the report goes round once more, to every miner that is online and with 300 seconds instead of 120.

The report and the code go to the miners the validator picked. Do not send code under an embargo you are not allowed to share.

## C and C++ code

Pass `--domain c`. The snapshot is a directory of `.c` and `.h` files. It must include `harness.c`, which defines `int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)` (the OSS-Fuzz convention) and no `main`. A PoC is the bytes of one input; miners never send code. The spec names the sanitizer crash that would make the report true:

```json
{"runs": 3, "run_timeout_s": 10,
 "effects": [{"kind": "sanitizer_crash", "type": "heap-buffer-overflow", "in_function": "parse_record", "in_file": "record.c"}]}
```

The oracle builds the snapshot with clang 18 under ASan and UBSan. A report counts as confirmed when every run dies with that crash type, and the named function and file are among the top frames inside the snapshot. The details are in [`reproof/sandbox/c_oracle.py`](../reproof/sandbox/c_oracle.py).

## Limits today

- Two domains, on pinned toolchains:
  - EVM: Solidity 0.8.28, EVM cancun, Foundry without network access.
  - C: clang 18 with ASan and UBSan.
- The LLM miner (`--policy agent`) handles EVM only.
- The intake is a directory on the validator's machine. `reproof gateway` puts an authenticated HTTP API in front of it ([GATEWAY.md](GATEWAY.md)); the testnet validator's is at https://95-111-229-97.sslip.io, EVM only. It needs a key: ask for one in a [GitHub issue](https://github.com/mdlog/reproof/issues).
- One of the honest miners that answer on testnet (uid 5) runs the reference policy, which confirms only bug classes its technique library already knows. The other two (uids 1 and 6) run the LLM miner (`--policy agent`, see [MINING.md](MINING.md)), which is built to handle reports on code that no library knows; their record is still short.
