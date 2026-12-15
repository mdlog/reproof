"""A miner that solves reports it has not seen: the reference library first, then Claude.

For an EVM task the policy
1. tries every known technique, exactly like the reference miner, and answers at once if one reproduces;
2. otherwise asks Claude to judge the report and, if it is real, to write `Exploit.sol`;
3. runs that PoC in this miner's own sandbox under the task's effect spec, and on failure sends the
   oracle's output back to Claude for another attempt, within the task's deadline;
4. CONFIRMs only with a PoC that reproduced here, REFUTEs only when Claude judged the report false with
   high confidence, and ABSTAINs otherwise.

Cost control. Each Claude call costs cents and the validator sends hundreds of canaries an hour, so the
miner remembers every snapshot it has judged, keyed by a fingerprint that ignores the per-task salt and
the per-canary renaming (`fingerprint`), and caps Claude calls per hour. A snapshot is therefore paid for
once. Cached PoCs are re-run in the sandbox before they are used, like the reference miner's library.

Only the configured model answers: there is no server-side fallback to another model. A request the
model declines is counted as a refusal, and the task gets the reference library's answer (which is a
REFUTE when the library's techniques fit and failed), exactly as when the hourly budget is spent.

Logging. Every task gets one line saying where its answer came from, before the server's own
`task <id> from <validator>: <verdict>` line:
`agent: task <id> source=<library|cache|budget|model|refusal|no-answer|error> [field=value ...]`.
`library` means the model was not needed (a known technique reproduced, or `domain=c`); `budget` means
the hourly cap was reached; `refusal`, `no-answer` (with `end=max_tokens|bad_json|no_time`) and
`error` mean the model was asked but the library answered. `model` lines carry the model's
`assessment`, `confidence` (its certainty in that assessment), `p_real` (the probability the report
is real, derived from the two), `reproduced`, `attempts` and `end`. Lines that cost an API call carry
`calls=<used>/<cap>` for the current hour. Count them with
`grep -o 'source=[a-z-]*' agent.log | sort | uniq -c`.

Two providers answer, chosen by `REPROOF_AGENT_PROVIDER` (default `anthropic`):
`anthropic` (default model `claude-sonnet-5-5`, no fallback to another model) and `subq`
(SubQ Savant, default model `subq-savant-1.4`, an OpenAI-compatible chat-completions API served by
`https://api.subq.ai/v1`; its reasoning cannot be turned off and bills as output tokens, and the
miner's `medium` effort becomes Savant's `high`).

Credentials come from the environment (`ANTHROPIC_API_KEY`, a profile from `ant auth login`, or
`SUBQ_API_KEY` for subq). Whatever is missing is read from the file named by `REPROOF_LLM_ENV`
(default `~/.config/reproof/llm.env`, lines of `NAME=value`), which is read for `ANTHROPIC_*` and
`SUBQ_*` variables only. A key read from that file is sent only to the file's own
`ANTHROPIC_BASE_URL` / `SUBQ_BASE_URL`, or to the provider's own api host: never to a gateway the
shell happens to set. Settings: `REPROOF_AGENT_MODEL`, `REPROOF_AGENT_EFFORT` (default `medium`),
`REPROOF_AGENT_MAX_PER_HOUR` (default 20), `REPROOF_AGENT_MAX_TOKENS` (default 16000; with subq the
reasoning and the answer share this budget), `REPROOF_AGENT_CACHE` (default
`~/.cache/reproof/agent-cache.json`).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import deque
from types import SimpleNamespace

from ..sandbox.runner import run_evm
from ..types import Answer, Task, Verdict

SYSTEM = """You are the exploit writer of a security triage network. A task is a bug report about a \
Solidity code snapshot. You decide whether the reported bug is real and, if it is, you write a minimal \
proof of concept that demonstrates exactly the effect the task's spec asks for. Your PoC is compiled and \
run in an isolated sandbox against the snapshot on a throwaway local chain, and it is judged only on \
chain state observed before and after it runs, never on what it claims.

Sandbox rules:
- The snapshot is in src/. src/Setup.sol defines `contract Setup`, deployed first with the spec's \
setup_value_wei. Its getters (for example `target()`) return the addresses of the contracts under test.
- You write exploit/Exploit.sol: `contract Exploit` with `function run(address setup) external payable`. \
It is deployed by the attacker account and `run` is called once from that account with the spec's \
run_value_wei. The attacker account holds attacker_budget_wei. A receive() or fallback() may be needed.
- Solidity 0.8.28, EVM cancun, optimizer on. No forge-std, no cheatcodes, no imports from src/: declare \
the interfaces you call yourself and reach the targets through Setup's getters.
- Effects: eth_profit (attacker account plus Exploit contract gain at least min_wei), erc20_profit \
(token from Setup.<token_getter>, gain at least min), eth_drained / erc20_drained (balance of \
Setup.<of_getter> at most the cap), storage_changed (slot of Setup.<of_getter> changes), predicate \
(Setup's predicate returns true). Every listed effect must hold.

Judge the code, not the report's confidence: reports are often wrong about where a bug is or invent bugs \
the code does not have. If the claimed effect cannot be produced on this code, say not_exploitable. \
`confidence` is how sure you are that your assessment is correct, from 0 to 1: not_exploitable with \
0.95 means you are 95% sure the report is false; exploitable with 0.9 means you are 90% sure the bug \
is real and produces the spec's effect on this snapshot. If you cannot decide, say unsure."""

CONFIDENCE_HELP = ("How sure you are that your assessment is correct, from 0 to 1. "
                   "not_exploitable with 0.95 means 95% sure the report is false.")

SCHEMA = {
    "type": "object",
    "properties": {
        "assessment": {"type": "string", "enum": ["exploitable", "not_exploitable", "unsure"]},
        "confidence": {"type": "number", "description": CONFIDENCE_HELP},
        "root_cause": {"type": "string"},
        "rationale": {"type": "string"},
        "exploit_sol": {"type": "string"},
    },
    "required": ["assessment", "confidence", "root_cause", "rationale", "exploit_sol"],
    "additionalProperties": False,
}

_DECL = re.compile(r"^\s*(?:abstract\s+)?(?:contract|interface|library)\s+([A-Za-z_]\w*)", re.M)
_SALT = re.compile(r"^// build [0-9a-f]{16}\n", re.M)


def fingerprint(task: Task) -> str:
    """Identifies a snapshot and spec up to the per-task salt and the renaming of declared names."""
    names = {m.group(1) for t in task.snapshot.values() for m in _DECL.finditer(t)} - {"Setup"}
    pat = re.compile(r"\b(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")\b") if names else None
    parts = []
    for path, text in task.snapshot.items():
        text = _SALT.sub("", text)
        stem = path.rsplit("/", 1)[-1].split(".")[0]
        if pat:
            text = pat.sub("C", text)
        parts.append(("C" if stem in names else stem, text))
    blob = json.dumps({"files": sorted(parts, key=lambda p: p[1]), "spec": task.spec}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


DEFAULT_BASE_URL = "https://api.anthropic.com"
SUBQ_DEFAULT_BASE_URL = "https://api.subq.ai/v1"
_SUBQ_EFFORT = {"low": "low", "medium": "high", "high": "high", "max": "max"}


def _load_env_file() -> dict[str, str]:
    """The `ANTHROPIC_*` and `SUBQ_*` lines of the reproof credentials file. A provider's credentials
    are exported only when the environment does not already hold them; nothing else is ever exported."""
    path = os.path.expanduser(os.environ.get("REPROOF_LLM_ENV", "~/.config/reproof/llm.env"))
    if not os.path.isfile(path):
        return {}
    found: dict[str, str] = {}
    with open(path) as fh:
        for line in fh:
            name, sep, value = line.strip().partition("=")
            name = name.removeprefix("export ").strip()
            if sep and (name.startswith("ANTHROPIC_") or name.startswith("SUBQ_")):
                found[name] = value.strip().strip('"').strip("'")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SUBQ_API_KEY", "SUBQ_BASE_URL"):
        if name in found and not os.environ.get(name):
            os.environ[name] = found[name]
    return found


class SubQClient:
    """The SubQ Savant API (OpenAI-compatible chat completions at `https://api.subq.ai/v1`) behind the
    same surface the miner speaks to the Anthropic SDK: `.with_options(...).messages.create(...)`.
    A key given here is sent only to this base URL, nowhere else.

    Mappings: the miner's effort levels become Savant's `reasoning_effort` (always on; its `medium`
    has no equivalent and becomes `high`), `output_config.format` becomes `response_format`, and
    `finish_reason` becomes the SDK's stop reasons (`content_filter` → refusal, `length` →
    max_tokens). Assistant turns kept as content blocks are flattened to plain text. `cache_control`
    is accepted and ignored; temperature is never sent, Savant fixes it at 1."""

    def __init__(self, api_key: str, base_url: str = SUBQ_DEFAULT_BASE_URL, http=None):
        self.api_key, self.base_url = api_key, base_url.rstrip("/")
        if http is None:
            import httpx2
            http = httpx2.Client(timeout=httpx2.Timeout(60.0))
        self._http, self._timeout = http, None

    def with_options(self, timeout=None, max_retries=0) -> "SubQClient":
        view = SubQClient(self.api_key, self.base_url, self._http)
        view._timeout = timeout
        return view

    @property
    def messages(self) -> "SubQClient":
        return self

    def create(self, *, model, max_tokens, system, messages, output_config=None, cache_control=None):
        config = output_config or {}
        body = {"model": model, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system},
                             *({"role": m["role"], "content": self._text(m["content"])} for m in messages)],
                "reasoning_effort": _SUBQ_EFFORT.get(config.get("effort", "medium"), "high")}
        fmt = config.get("format") or {}
        if fmt.get("type") == "json_schema":
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "judgement", "strict": True, "schema": fmt["schema"]}}
        resp = self._http.post(f"{self.base_url}/chat/completions", json=body, timeout=self._timeout,
                               headers={"Authorization": f"Bearer {self.api_key}"})
        resp.raise_for_status()
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        stop = {"content_filter": "refusal", "length": "max_tokens"}.get(choice.get("finish_reason"), "end_turn")
        message, usage = choice.get("message") or {}, data.get("usage") or {}
        return SimpleNamespace(stop_reason=stop,
                               content=[SimpleNamespace(type="text", text=message.get("content") or "")],
                               usage=SimpleNamespace(input_tokens=usage.get("prompt_tokens") or 0,
                                                     output_tokens=usage.get("completion_tokens") or 0))

    @staticmethod
    def _text(content) -> str:
        if isinstance(content, list):            # assistant turns kept as SDK content blocks
            return "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "") for b in content)
        return content


class AgentMiner:
    def __init__(self, library, *, runtime: str = "auto", client=None, model: str | None = None,
                 effort: str | None = None, max_per_hour: int | None = None, cache_path: str | None = None,
                 max_attempts: int = 3, margin_s: float = 20.0, provider: str | None = None,
                 max_tokens: int | None = None, log=print):
        self.library, self.runtime, self.log = library, runtime, log
        self.provider = (provider or os.environ.get("REPROOF_AGENT_PROVIDER") or "anthropic").lower()
        self.model = (model or os.environ.get("REPROOF_AGENT_MODEL")
                      or ("subq-savant-1.4" if self.provider == "subq" else "claude-sonnet-5-5"))
        self.effort = effort or os.environ.get("REPROOF_AGENT_EFFORT", "medium")
        self.max_per_hour = int(max_per_hour if max_per_hour is not None else os.environ.get("REPROOF_AGENT_MAX_PER_HOUR", 20))
        self.max_tokens = int(max_tokens if max_tokens is not None else os.environ.get("REPROOF_AGENT_MAX_TOKENS", 16000))
        self.max_attempts, self.margin_s = max_attempts, margin_s
        self.cache_path = os.path.expanduser(cache_path or os.environ.get("REPROOF_AGENT_CACHE", "~/.cache/reproof/agent-cache.json"))
        self.cache: dict[str, dict] = {}
        if os.path.exists(self.cache_path):
            with open(self.cache_path) as fh:
                self.cache = json.load(fh)
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()
        self.usage = {"llm_tasks": 0, "input_tokens": 0, "output_tokens": 0, "cache_hits": 0, "refusals": 0}
        self._client = client

    # --- plumbing -------------------------------------------------------------------------------
    def client(self):
        if self._client is None:
            if self.provider == "subq":
                if not os.environ.get("SUBQ_API_KEY"):
                    _load_env_file()
                key = os.environ.get("SUBQ_API_KEY")
                if not key:
                    raise RuntimeError("REPROOF_AGENT_PROVIDER=subq needs SUBQ_API_KEY, in the environment "
                                       "or in the credentials file named by REPROOF_LLM_ENV")
                self._client = SubQClient(key, base_url=os.environ.get("SUBQ_BASE_URL") or SUBQ_DEFAULT_BASE_URL)
            else:
                from_file = (None if (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
                             else _load_env_file())
                import anthropic
                if from_file is None:              # credentials from the environment go where it says
                    self._client = anthropic.Anthropic()
                else:                              # a key from our file goes where the file says, nowhere else
                    self._client = anthropic.Anthropic(base_url=from_file.get("ANTHROPIC_BASE_URL") or DEFAULT_BASE_URL)
        return self._client

    def _budget_left(self) -> bool:
        now = time.time()
        while self._calls and now - self._calls[0] > 3600:
            self._calls.popleft()
        return len(self._calls) < self.max_per_hour

    def _remember(self, key: str, entry: dict) -> None:
        self.cache[key] = entry
        os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
        tmp = self.cache_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.cache, fh)
        os.replace(tmp, self.cache_path)

    def _verify(self, task: Task, source: str, timeout: int = 60):
        return run_evm(task.snapshot, {"Exploit.sol": source}, task.spec, runtime=self.runtime, timeout=timeout)

    # --- the policy -----------------------------------------------------------------------------
    def solve(self, task: Task) -> Answer:
        """Answers one task and logs one line saying where the answer came from:
        `agent: task <id> source=<library|cache|budget|model|refusal|no-answer|error> ...`."""
        known = self.library.solve(task)
        if task.domain != "evm":
            self._note(task, "library", f"domain={task.domain}")
            return known
        if known.verdict is Verdict.CONFIRM:
            self._note(task, "library")
            return known
        key = fingerprint(task)
        with self._lock:
            hit = self.cache.get(key)
        if hit:
            self.usage["cache_hits"] += 1
            if hit.get("exploit_sol"):
                res = self._verify(task, hit["exploit_sol"])
                if res.ok and res.reproduced:
                    self._note(task, "cache", f"assessment={hit['assessment']}", "reproduced=yes")
                    return self._confirm(hit)
            if not self._worth_retry(hit):
                self._note(task, "cache", f"assessment={hit['assessment']}", "reproduced=no")
                return self._judgement(hit, known)
        with self._lock:
            if not self._budget_left():
                self._note(task, "budget", f"calls={len(self._calls)}/{self.max_per_hour}")
                return known
            self._calls.append(time.time())
            calls = f"calls={len(self._calls)}/{self.max_per_hour}"
        deadline = time.time() + max(10.0, task.deadline_s - self.margin_s)
        try:
            entry, end, attempts = self._ask(task, deadline)
        except Exception as e:                      # API trouble must never take the miner down
            self._note(task, "error", calls, f"error={type(e).__name__}: {' '.join(str(e).split())[:200]}")
            return known
        if entry is None:
            if end == "refusal":
                self._note(task, "refusal", calls)
            else:
                self._note(task, "no-answer", f"end={end}", calls)
            return known
        self._note(task, "model", f"assessment={entry['assessment']}",
                   f"confidence={float(entry['confidence']):.2f}", f"p_real={entry['p_real']:.2f}",
                   f"reproduced={'yes' if entry['reproduced'] else 'no'}",
                   f"attempts={attempts}", f"end={end}", calls)
        entry["tries"] = (hit or {}).get("tries", 0) + 1
        with self._lock:
            self._remember(key, entry)
        return self._confirm(entry) if entry["reproduced"] else self._judgement(entry, known)

    def _note(self, task: Task, source: str, *fields: str) -> None:
        self.log(" ".join([f"agent: task {task.task_id} source={source}", *fields]))

    @staticmethod
    def _worth_retry(entry: dict) -> bool:
        """A PoC that was judged real but did not reproduce in time gets one more paid attempt."""
        return entry["assessment"] == "exploitable" and not entry["reproduced"] and entry.get("tries", 1) < 2

    @staticmethod
    def _confirm(entry: dict) -> Answer:
        return Answer(Verdict.CONFIRM, 0.97, {"Exploit.sol": entry["exploit_sol"]}, entry["root_cause"],
                      entry["rationale"])

    @staticmethod
    def _p_real(assessment: str, confidence) -> float:
        """The probability that the report is real, from the model's assessment and its certainty in it."""
        c = min(1.0, max(0.0, float(confidence)))
        return c if assessment == "exploitable" else 1.0 - c if assessment == "not_exploitable" else 0.5

    @staticmethod
    def _judgement(entry: dict, known: Answer) -> Answer:
        """No PoC reproduced. REFUTE when the model is confident the report is false, or when the library's
        techniques fit and failed and the model does not think the report is real; ABSTAIN otherwise.
        Cache entries written before `p_real` existed stored that probability in `confidence`."""
        p = min(1.0, max(0.0, float(entry["p_real"] if "p_real" in entry else entry.get("confidence", 0.5))))
        if entry["assessment"] == "not_exploitable" and p <= 0.15:
            return Answer(Verdict.REFUTE, max(0.02, p), None, "", entry.get("rationale", "")[:2000])
        if known.verdict is Verdict.REFUTE and entry["assessment"] != "exploitable":
            return known
        return Answer(Verdict.ABSTAIN, 0.5, None, "", "Not reproduced; no confident judgement either way.")

    def _ask(self, task: Task, deadline: float) -> tuple[dict | None, str, int]:
        """Returns (the model's last judgement or None, why the exchange ended, how many calls it took).
        Ends: answer, reproduced, oracle_fault, attempts, no_time, refusal, max_tokens, bad_json."""
        files = "\n\n".join(f"=== src/{path} ===\n{text}" for path, text in sorted(task.snapshot.items()))
        prompt = (f"Report:\n\n{task.report_md}\n\nSpec (validator-owned):\n{json.dumps(task.spec, indent=1)}\n\n"
                  f"Snapshot:\n\n{files}\n\nJudge the report and, if it is real, write the full exploit/Exploit.sol.")
        messages = [{"role": "user", "content": prompt}]
        self.usage["llm_tasks"] += 1
        last, calls = None, 0
        for attempt in range(self.max_attempts):
            left = deadline - time.time()
            if left < 8:
                return last, "no_time", calls
            calls += 1
            resp = self.client().with_options(timeout=left, max_retries=0).messages.create(
                model=self.model, max_tokens=self.max_tokens, system=SYSTEM, messages=messages,
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
                cache_control={"type": "ephemeral"})
            self.usage["input_tokens"] += getattr(resp.usage, "input_tokens", 0) or 0
            self.usage["output_tokens"] += getattr(resp.usage, "output_tokens", 0) or 0
            if resp.stop_reason == "refusal":
                self.usage["refusals"] += 1
                return last, "refusal", calls
            if resp.stop_reason == "max_tokens":
                return last, "max_tokens", calls
            text = next((b.text for b in resp.content if b.type == "text"), "")
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                return last, "bad_json", calls
            last = {"assessment": data["assessment"], "confidence": data["confidence"],
                    "p_real": self._p_real(data["assessment"], data["confidence"]),
                    "root_cause": data["root_cause"][:500], "rationale": data["rationale"][:2000],
                    "exploit_sol": "", "reproduced": False}
            if data["assessment"] != "exploitable" or not data["exploit_sol"].strip():
                return last, "answer", calls
            res = self._verify(task, data["exploit_sol"], timeout=max(10, int(deadline - time.time())))
            if res.ok and res.reproduced:
                last.update(exploit_sol=data["exploit_sol"], reproduced=True)
                return last, "reproduced", calls
            if not res.ok and res.fault == "oracle":
                return last, "oracle_fault", calls    # the task itself is broken; another attempt will not help
            feedback = {"stage": res.stage, "error": (res.error or "")[:3000], "effects": res.effects,
                        "exploit_reverted": res.exploit_reverted}
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": "The PoC did not reproduce in the sandbox. Oracle output:\n"
                          + json.dumps(feedback, indent=1, default=str)
                          + "\nFix it and return the full corrected Exploit.sol, or change your assessment."}]
        return last, "attempts", calls
