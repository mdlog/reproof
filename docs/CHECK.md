# Sending a report to Reproof

This is for whoever receives bug reports: a bounty program, an audit contest, or a protocol team. You hand the subnet a report and the code it is about. The subnet answers in one of three ways:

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

The validator reads an intake directory (`reproof validator --intake DIR`) and writes verdicts to `<state-dir>/verdicts/`. On the testnet deployment these are `runs/testnet-709/intake` and `runs/testnet-709/state`.

1. **Submit the report.** The command prints a submission id.

   ```bash
   reproof check submit --intake runs/testnet-709/intake \
     --snapshot ./my-target --report ./report.md --spec ./spec.json
   ```

   It refuses a submission the validator could not run: no `Setup.sol`, no effects, an empty report, or more than 2 MiB of code.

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
2. It sends the report to four randomly chosen miners. They do not know which tasks are live.
3. Each miner commits to an answer before any answer is revealed. A miner that CONFIRMs must attach a PoC.
4. The validator re-runs every PoC in its own sandbox. The first one that reproduces makes the report `confirmed`.

The report and the code go to the miners the validator picked. Do not send code under an embargo you are not allowed to share.

## Limits today

- One domain, EVM, on a pinned toolchain: Solidity 0.8.28, EVM cancun, Foundry without network access.
- The intake is a directory on the validator's machine. A hosted intake with authentication is future work.
- The miners on testnet run the reference policy. That policy confirms only bug classes its technique library already knows. The Claude miner (`--policy agent`, see [MINING.md](MINING.md)) is built to handle reports on code that no library knows.
