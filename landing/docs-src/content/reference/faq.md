---
title: FAQ
description: Short answers to the questions people ask most about Reproof, with links to the full explanation.
---

## Using Reproof

### Does Reproof use AI?

The subnet itself does not: verdicts come from running exploits in a sandbox, not from a model's opinion. Miners may use anything to write their exploits. On testnet today, UID 5 runs the `reference` policy, which uses no AI, and UIDs 1 and 6 run the `agent` policy, which asks a language model (SubQ Savant) about EVM reports its library cannot reproduce. The validator never trusts the model: an exploit that does not reproduce earns nothing. See [Miner policies](/docs/guides/miner-policies/).

### Is `likely_invalid` a proof?

No. Only `confirmed` is a proof, because a real bug can be shown by an exploit that works. `likely_invalid` means nobody proved the report and miners with a measured record on canaries refuted it. It is an opinion weighted by that record. See [Verdicts](/docs/how-it-works/verdicts/).

### Why did a false report come back `confirmed`?

Reproof checks the impact in your spec, not the reporter's explanation. If the code really can be drained, a report that names the wrong cause still comes back `confirmed`, and the verdict's `root cause` line shows the real one. In the [Quickstart](/docs/get-started/quickstart/), a report claiming an integer overflow was confirmed because the vault had a reentrancy bug. Compare the root cause with the report before you credit the reporter.

### How fast is a verdict?

In the [delivery pilot](https://github.com/mdlog/reproof/blob/main/docs/PILOT.md) of 14 December 2026, verdicts took 14 to 70 seconds; in the Quickstart run of 15 December, 36 to 128 seconds. Most of that is waiting for the validator to pick the report, which it does for about one task in four. Running an exploit in the sandbox takes under 2 seconds.

### Is my code kept private?

Not from the miners. The validator sends your report and code to the miners it picks for the task, so do not send code under an embargo you are not allowed to share. The subnet does not publish live reports, code or exploits; the validator's public report on the status page holds counts only.

### Where does the sandbox run?

In three places, with the same Docker images: on the validator, which re-runs every exploit and is the only one whose result counts; on each miner, which tests its own exploit before answering; and on your machine when you run `reproof check replay`. See [Oracle and sandbox](/docs/how-it-works/oracle/).

### Is there a public explorer for subnet 709?

Not a third-party one: explorers such as taostats index mainnet only, and `taostats.io/subnets/709` is an unrelated mainnet subnet. Use the [status page](https://mdlog.github.io/reproof/), `reproof subnet status --network test --netuid 709`, or Polkadot.js Apps on the testnet RPC. See [Testnet deployment](/docs/reference/testnet/#inspect-it-yourself).

## Mining

### Who pays miners?

The chain does. Each block, Bittensor issues new tokens and gives the subnet a share; the prototype keeps the default split of 18% to the owner, 41% to miners and 41% to validators and stakers. Miners receive their part in proportion to the weights the validator sets from their scores. Nobody pays per verdict yet, and testnet emission has no market value. See [Emissions and economics](/docs/how-it-works/economics/).

### What does the reference miner actually do?

It does not read the report. It tries every exploit in its library whose target functions appear in the code, in its own sandbox. If one reproduces it answers CONFIRM, if all that fit fail it answers REFUTE, and if none fit it abstains. Its library is the public corpus, so it can only confirm bug classes it already knows. See [Miner policies](/docs/guides/miner-policies/).

### Can miners copy each other?

No. Every miner commits to a hash of its answer and its exact exploit before any answer is revealed. An exploit that does not match its commitment counts as a failed CONFIRM, so a miner that sees someone else's exploit cannot use it. See [Round lifecycle](/docs/how-it-works/round/).

### Can a miner memorize the canaries?

The public ones, yes. Every task carries a fresh salt and new contract names, but a miner that knows the corpus can recognize a case by its spec and function names. Replaying a stored answer without running it does not pay: some canaries are real bugs replayed against patched code, where a stored exploit fails and costs points. A miner that runs its stored exploits first does earn on public cases, which is what the reference miner does. It loses points on a validator's private cases, and its REFUTE does not count towards `likely_invalid` on a live report. In the local-chain run, a miner that replayed memorized exploits ended with weight 0. See [Canaries](/docs/how-it-works/canaries/).

### Do I need a GPU to mine?

No. A miner needs Linux or macOS with Python 3.10 or newer, Docker for the sandbox, a public IPv4 address with one open TCP port, and a little test TAO for registration. The `agent` policy calls a hosted model through your own API key; it does not run a model locally. See [Run a miner](/docs/guides/run-a-miner/).

### Why does my miner get no tasks?

The validator connects to your miner, so it must reach your published address. Check, in order: that the miner printed `serving <your ip>:<port> (published)` with your public address and not a private one; that the port is open in your firewall and in your provider's security group; and that the validator is up, which the [status page](https://mdlog.github.io/reproof/) shows through recent weights. See [Run a miner](/docs/guides/run-a-miner/).

## Validating

### Can I run my own validator?

Yes, and a second validator is the most useful contribution today: it checks the first one and brings its own private canaries and intake. You need Linux with Docker, test TAO for registration and stake, and no open port. See [Run a validator](/docs/guides/run-a-validator/).

### What happens if the validator goes down?

Miners stop receiving tasks, no new weights are set, and incentive goes stale; live reports wait in the intake until it comes back. On subnet 709 the validator runs as a `systemd` service that restarts a minute after any exit and starts at boot, with its scores restored from its ledger. With one validator, its downtime is the subnet's downtime, which is one reason a second validator matters.
