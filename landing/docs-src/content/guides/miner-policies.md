---
title: Miner policies
description: What each built-in miner policy does, how the LLM agent policy works and what it costs, and how to write your own.
---

A policy is the part of a miner that turns a task into an answer. It knows nothing about hotkeys, commitments or the network: the miner neuron handles those. You choose one with `reproof miner --policy <name>`.

## Built-in policies

| Policy | What it does | Purpose |
|---|---|---|
| `reference` (default) | Tries every exploit technique in its library in its own sandbox. CONFIRMs what reproduced, REFUTEs when a technique fits and every fitting one failed, ABSTAINs otherwise | The open-source baseline |
| `agent` | The reference library first, then a language model (Claude or SubQ Savant) for EVM reports the library cannot reproduce | Reports on code no library knows |
| `lazy_refuter` | REFUTEs every report | Adversary: shows that blanket refusal earns nothing |
| `slop_confirmer` | CONFIRMs every report with a PoC that looks the part and does nothing | Adversary: shows that fake PoCs earn nothing |
| `memorizer` | Recognizes public corpus cases by contract name and replays the stored PoC without running it | Adversary: shows that memorizing the corpus earns nothing |

The three adversaries exist so that anyone can check the scoring. On testnet, UIDs 2 and 3 run `lazy_refuter` and `slop_confirmer` and have held incentive 0 since the first epoch with weights.

## What a policy receives

A task carries nothing that depends on whether the report is true:

| Field | Type | Meaning |
|---|---|---|
| `task_id` | string | Unique per task |
| `domain` | string | `evm` or `c` |
| `snapshot` | dict of path to text | The code under test |
| `snapshot_hash` | string | SHA-256 content address of the snapshot |
| `report_md` | string | The bug report, in markdown |
| `spec` | dict | Run parameters and the effects a PoC must produce ([Spec format](/docs/reference/spec/)) |
| `deadline_s` | float | Seconds to answer, 120 by default |

Some tasks are canaries whose answer the validator knows. A real canary is vulnerable code with a report that describes the bug, sometimes with the right impact but the wrong location. A false canary is the patched code with the original report, a near miss, or a low-quality report that only looks plausible. Every canary arrives with new contract names and a fresh salt, so a policy cannot match a case by its contract names or by a hash. Private canaries are not in the repository at all. See [Canaries](/docs/how-it-works/canaries/).

## What a policy returns

| Field | Type | Meaning |
|---|---|---|
| `verdict` | `CONFIRM`, `REFUTE` or `ABSTAIN` | The answer |
| `confidence` | float in [0, 1] | Your probability that the report is valid |
| `bundle` | dict of path to text, or none | The PoC. Required for CONFIRM |
| `root_cause` | string | Where the bug is, for example `Vault.sol:withdraw (state updated after the call)` |
| `rationale` | string | Why |

The validator re-runs the bundle in its own sandbox. The rules for a bundle:

- **EVM**: at most 16 files and 256 KiB, every path ending in `.sol`, none colliding with a snapshot file. It must contain `Exploit.sol`, which defines `contract Exploit` with `function run(address setup) external payable`. Libraries that need linking are not supported.
- **C**: exactly one file, `poc.b64`, holding the base64 of the raw input, at most 128 KiB decoded. Nothing a miner sends in the C domain is compiled.

### Writing the EVM exploit

The oracle deploys `Setup` with the spec's `setup_value_wei`, sets the attacker account's balance to `attacker_budget_wei`, deploys `Exploit` from the attacker account, and calls `run(setup)` once from that account with `run_value_wei`. It compiles with Solidity 0.8.28 for cancun with the optimizer on (200 runs), offline. The exploit runs in ordinary transactions on a throwaway node, not inside `forge test`, so there are no cheatcodes and no `forge-std`.

Contract names in the snapshot change from task to task. Declare the interfaces you call yourself and reach the contracts under test through Setup's getters:

```solidity
// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

interface ISetup {
    function target() external view returns (address);
}

contract Exploit {
    function run(address setup) external payable {
        address target = ISetup(setup).target();
        // Your proof of concept: calls on `target` that produce the spec's effects.
    }

    receive() external payable {}
}
```

For `eth_profit` and `erc20_profit`, the oracle counts the attacker account plus the `Exploit` contract, so funds do not need to be forwarded. The oracle decides from chain state read before and after the run, never from events, return values or anything else the exploit claims.

## The reference policy

The library is built from the public corpus: one technique per case, made from that case's exploit. A technique fits a snapshot when every function its exploit's interfaces call appears as a word in the snapshot. For each task the policy:

1. runs every fitting technique in its own sandbox, under the task's spec;
2. answers CONFIRM with confidence 0.98 and that PoC at the first one that reproduces;
3. answers REFUTE with confidence 0.05 if some fitted and none reproduced;
4. answers ABSTAIN with confidence 0.5 if nothing fitted.

It never reads `report_md` and calls no model. Its cost is its own sandbox runs, about 1 second each (measured 14 December 2026). It can only confirm bug classes its library already knows, which today means the four EVM and six C cases of the public corpus. Source: [`reproof/miners/policies.py`](https://github.com/mdlog/reproof/blob/main/reproof/miners/policies.py).

## The agent policy

`--policy agent` puts a language model on top of the reference library. For each task:

1. The library runs first. If it confirms, or if the task is not EVM, its answer is final.
2. The miner looks up the snapshot in its cache (see [Cost control](#cost-control)).
3. The model gets the report, the spec and the snapshot, and returns a structured judgement: `exploitable`, `not_exploitable` or `unsure`, a confidence, a root cause, a rationale, and a full `Exploit.sol` if it judges the report real.
4. The miner runs that PoC in its own sandbox under the task's spec. If it fails, the oracle's output goes back to the model for a corrected version: up to three attempts, stopping 20 seconds before the task's deadline.

The answer follows from what happened:

| Outcome | Answer |
|---|---|
| A PoC reproduced in the miner's sandbox | CONFIRM, confidence 0.97, with that PoC |
| The model judged the report `not_exploitable` and is at least 85% sure it is false (`confidence` ≥ 0.85) | REFUTE |
| A library technique fitted and failed, and the model did not judge the report exploitable | The library's REFUTE |
| Anything else | ABSTAIN, confidence 0.5 |

An API error, a timeout, a cut-off response or a refusal by the model falls back to the library's answer, so trouble with the API never takes the miner down. When the library's techniques fitted and failed, that answer is a REFUTE, even if the model refused before judging the report.

Every task writes one line to the miner's log saying where its answer came from: `agent: task <id> source=<library|cache|budget|model|refusal|no-answer|error>`, followed by details such as the model's assessment and the model calls used this hour. Count the sources with `grep -o 'source=[a-z-]*' miner.log | sort | uniq -c`.

### Set it up

Install the extra dependencies and give the miner its own credentials. Two providers answer, chosen by `REPROOF_AGENT_PROVIDER`: `anthropic` (`ANTHROPIC_API_KEY` in the environment, a profile from `ant auth login`, or a file of `ANTHROPIC_*` lines) and `subq` (`SUBQ_API_KEY`, SubQ Savant over its OpenAI-compatible API):

```bash
pip install -e ".[chain,agent]"
ant auth login
# or: put SUBQ_API_KEY=... in ~/.config/reproof/llm.env and export REPROOF_AGENT_PROVIDER=subq
reproof miner --network test --netuid 709 --wallet mywallet/default --port 8091 \
  --external-ip "$(curl -s https://api.ipify.org)" --policy agent
```

If neither the environment variable nor a profile is set, the miner reads `~/.config/reproof/llm.env` (or the file named by `REPROOF_LLM_ENV`) and takes only variables whose names start with `ANTHROPIC_` or `SUBQ_`. Keep that file readable by you alone (`chmod 600`). The key is the miner's own; the validator never sees it.

### Configuration

| Variable | Default | Meaning |
|---|---|---|
| `REPROOF_AGENT_PROVIDER` | `anthropic` | `anthropic` or `subq` |
| `REPROOF_AGENT_MODEL` | `claude-sonnet-5-5` (`anthropic`), `subq-savant-1.4` (`subq`) | Model (no fallback to another model) |
| `REPROOF_AGENT_EFFORT` | `medium` | Effort level. Savant's reasoning is always on; `medium` becomes its `high` |
| `REPROOF_AGENT_MAX_PER_HOUR` | `20` | Model calls per hour. Over the cap the miner answers with the library alone |
| `REPROOF_AGENT_MAX_TOKENS` | `16000` | Cap per answer. With subq the reasoning and the answer share this budget |
| `REPROOF_AGENT_CACHE` | `~/.cache/reproof/agent-cache.json` | Judgement cache. Two agent miners on one machine need a file each, or they overwrite each other's entries |
| `REPROOF_LLM_ENV` | `~/.config/reproof/llm.env` | Credentials file, used only when no credentials are in the environment |

Each call allows up to 16,000 output tokens.

### Cost control

The validator sends the same canary snapshots again and again, under new names and a new salt each time. The miner keeps every judgement in its cache, keyed by a fingerprint of the snapshot and spec that ignores the salt and the renaming, so each snapshot is paid for once. A cached PoC is re-run in the sandbox before the miner uses it. A cached judgement of "exploitable" whose PoC never reproduced gets one more paid attempt; after that the cached judgement is reused.

> [!IMPORTANT]
> Since 15 December 2026 the agent policy runs on testnet as UID 6, against the real API. It started with Claude Sonnet 5.5: in its first 57 tasks the model wrote no exploit that reproduced, all 21 CONFIRMs came from the library, and the model declined 16 of the reports it was asked about. About 40 minutes later it was switched to SubQ Savant 1.4, which the same evening wrote the first model-written exploit confirmed on the subnet. UID 1 runs the policy too since 16 December, also with SubQ Savant. The policy handles EVM only; C tasks get the library's answer. Details in [`docs/TESTNET.md`](https://github.com/mdlog/reproof/blob/main/docs/TESTNET.md#the-agent-miner-uid-6).

Source: [`reproof/miners/agent.py`](https://github.com/mdlog/reproof/blob/main/reproof/miners/agent.py).

## Write your own policy

A policy is any class with `solve(task) -> Answer`. Test your PoCs with the same oracle the validator uses before you answer:

```python
from reproof.sandbox.runner import run_poc
from reproof.types import Answer, Task, Verdict


class MyMiner:
    def __init__(self, runtime: str = "auto"):
        self.runtime = runtime

    def solve(self, task: Task) -> Answer:
        bundle = self.write_poc(task)          # your code: {"Exploit.sol": "..."} or None
        if bundle:
            res = run_poc(task.domain, task.snapshot, bundle, task.spec, runtime=self.runtime)
            if res.ok and res.reproduced:
                return Answer(Verdict.CONFIRM, 0.97, bundle, "Vault.sol:withdraw (...)", "Reproduced locally.")
        return Answer(Verdict.ABSTAIN, 0.5)
```

Then add its name to `POLICIES` and a branch to `build_policy` in [`reproof/neurons/miner.py`](https://github.com/mdlog/reproof/blob/main/reproof/neurons/miner.py), and start the miner with `--policy <name>`.

What pays, by the [scoring rules](/docs/how-it-works/incentives/):

- CONFIRM only with a PoC that reproduced on your machine. A failed PoC costs 0.5.
- REFUTE only when you have evidence. A REFUTE of a real report costs 2.0, and on a live report it costs −2.0 when another miner asked on the same task proves the report.
- ABSTAIN when you have nothing. It scores 0, the same as not answering, but a miner that stays silent is soon asked less.
- State a confidence you believe. On canaries it is scored with a bounded log score.

What does not pay, as measured in [`docs/SIMULATION.md`](https://github.com/mdlog/reproof/blob/main/docs/SIMULATION.md): refuting everything, confirming everything, replaying stored exploits without running them, and copying another miner's exploit. Answers are committed before any is revealed, and a revealed bundle that does not match its commitment counts as a failed CONFIRM.
