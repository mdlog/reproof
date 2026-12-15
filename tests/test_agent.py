"""The LLM miner policy, driven by a scripted stand-in for the Claude client: no network, no key."""
import json
import random
from types import SimpleNamespace

import httpx2
import pytest

from reproof.corpus import load_corpus
from reproof.miners import agent as agent_mod
from reproof.miners.agent import AgentMiner, fingerprint
from reproof.miners.policies import ReferenceMiner
from reproof.sandbox.runner import RunResult
from reproof.tasks import canary_task
from reproof.types import Answer, Verdict

CASES = load_corpus()
CASE = CASES[0]


class FakeClient:
    """Answers `messages.create` from a script of (stop_reason, payload) pairs and records each request."""

    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.messages = SimpleNamespace(create=self._create)

    def with_options(self, **kw):
        return self

    def _create(self, **kw):
        self.requests.append(kw)
        if not self.script:
            raise AssertionError("unexpected LLM call")
        stop, payload = self.script.pop(0)
        if isinstance(payload, Exception):
            raise payload
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=200))


def reply(assessment, confidence, exploit=""):
    return ("end_turn", {"assessment": assessment, "confidence": confidence, "root_cause": "Vault.withdraw",
                         "rationale": "because", "exploit_sol": exploit})


class Library:
    def __init__(self, answer):
        self.answer = answer

    def solve(self, task):
        return self.answer


ABSTAIN = Answer(Verdict.ABSTAIN, 0.5)


def miner(tmp_path, script, library=ABSTAIN, log=lambda *_: None, **kw):
    client = FakeClient(script)
    m = AgentMiner(Library(library), client=client, cache_path=str(tmp_path / "cache.json"), log=log, **kw)
    return m, client


def task(kind="valid", seed=1, case=CASE):
    return canary_task(case, kind, random.Random(seed))[0]


@pytest.fixture
def sandbox(monkeypatch):
    """Replaces the EVM sandbox: a PoC reproduces iff it contains the marker, and every run is recorded."""
    runs = []

    def fake(self, t, source, timeout=60):
        runs.append(source)
        ok = "WORKS" in source
        return RunResult(ok=True, reproduced=ok, stage="effects" if not ok else "done",
                         error=None if ok else "effect eth_profit did not hold")
    monkeypatch.setattr(AgentMiner, "_verify", fake)
    return runs


def test_a_known_technique_answers_without_the_model(tmp_path, sandbox):
    confirm = Answer(Verdict.CONFIRM, 0.98, {"Exploit.sol": "x"})
    m, client = miner(tmp_path, [], library=confirm)
    assert m.solve(task()) is confirm and client.requests == []


def test_confirms_only_with_a_poc_that_reproduced_here(tmp_path, sandbox):
    m, client = miner(tmp_path, [reply("exploitable", 0.9, "contract Exploit { /* WORKS */ }")])
    a = m.solve(task())
    assert a.verdict is Verdict.CONFIRM and "WORKS" in a.bundle["Exploit.sol"]
    assert sandbox == ["contract Exploit { /* WORKS */ }"]
    req = client.requests[0]
    assert req["model"] == "claude-sonnet-5-5"
    assert "fallbacks" not in req and "betas" not in req           # only the configured model answers
    assert req["output_config"]["format"]["type"] == "json_schema" and "thinking" not in req


def test_a_failed_poc_goes_back_with_the_oracle_output(tmp_path, sandbox):
    m, client = miner(tmp_path, [reply("exploitable", 0.9, "contract Exploit {}"),
                                 reply("exploitable", 0.9, "contract Exploit { /* WORKS */ }")])
    assert m.solve(task()).verdict is Verdict.CONFIRM
    second = client.requests[1]["messages"]
    assert [msg["role"] for msg in second] == ["user", "assistant", "user"]
    assert "effect eth_profit did not hold" in second[2]["content"]


def test_never_confirms_a_poc_that_did_not_reproduce(tmp_path, sandbox):
    m, _ = miner(tmp_path, [reply("exploitable", 0.95, "contract Exploit {}")] * 3)
    a = m.solve(task())
    assert a.verdict is Verdict.ABSTAIN and a.bundle is None and len(sandbox) == 3


def test_refutes_only_when_confident(tmp_path, sandbox):
    """`confidence` is how sure the model is of its own assessment: 0.95 not_exploitable = 95% false."""
    m, _ = miner(tmp_path, [reply("not_exploitable", 0.95)])
    a = m.solve(task("patched_replay"))
    assert a.verdict is Verdict.REFUTE and a.confidence == pytest.approx(0.05)
    m, _ = miner(tmp_path / "b", [reply("not_exploitable", 0.6)])
    assert m.solve(task("patched_replay")).verdict is Verdict.ABSTAIN


def test_unsure_counts_as_even_odds_whatever_its_confidence(tmp_path, sandbox):
    m, _ = miner(tmp_path, [reply("unsure", 0.99)])
    assert m.solve(task("patched_replay")).verdict is Verdict.ABSTAIN
    entry = next(iter(m.cache.values()))
    assert entry["p_real"] == 0.5


def test_a_cache_entry_from_before_p_real_keeps_its_old_meaning(tmp_path, sandbox):
    """Entries written before this change stored the probability that the report is real in `confidence`."""
    t = task("patched_replay")
    old = {"assessment": "not_exploitable", "confidence": 0.05, "root_cause": "", "rationale": "old",
           "exploit_sol": "", "reproduced": False, "tries": 1}
    (tmp_path / "cache.json").write_text(json.dumps({fingerprint(t): old}))
    m, client = miner(tmp_path, [])
    assert m.solve(t).verdict is Verdict.REFUTE and client.requests == []


def test_prompt_and_schema_define_confidence_as_certainty_in_the_assessment():
    desc = agent_mod.SCHEMA["properties"]["confidence"]["description"]
    for text in (desc, agent_mod.SYSTEM):
        assert "your assessment is correct" in text


def test_keeps_the_librarys_refute_unless_the_model_thinks_the_report_is_real(tmp_path, sandbox):
    refute = Answer(Verdict.REFUTE, 0.05)
    m, _ = miner(tmp_path, [reply("unsure", 0.5)], library=refute)
    assert m.solve(task("near_miss")) is refute
    m, _ = miner(tmp_path / "b", [reply("exploitable", 0.9, "contract Exploit {}")] * 3, library=refute)
    assert m.solve(task("near_miss")).verdict is Verdict.ABSTAIN


def test_a_snapshot_is_paid_for_once_across_salts_and_disguises(tmp_path, sandbox):
    m, client = miner(tmp_path, [reply("exploitable", 0.9, "contract Exploit { /* WORKS */ }")])
    assert m.solve(task(seed=1)).verdict is Verdict.CONFIRM
    again = task("valid_misdescribed", seed=2)                  # new names, new salt, different report
    assert m.solve(again).verdict is Verdict.CONFIRM
    assert len(client.requests) == 1 and m.usage["cache_hits"] == 1
    assert len(sandbox) == 2                                     # the cached PoC is re-run, never trusted
    # the cache survives a restart
    m2, client2 = miner(tmp_path, [])
    assert m2.solve(task(seed=3)).verdict is Verdict.CONFIRM and client2.requests == []


def test_fingerprint_ignores_salt_and_names_but_not_code():
    a, b = task(seed=1), task("valid_misdescribed", seed=9)
    assert a.snapshot_hash != b.snapshot_hash and fingerprint(a) == fingerprint(b)
    assert fingerprint(a) != fingerprint(task("patched_replay", seed=1))
    other = next(c for c in CASES if c.id != CASE.id)
    assert fingerprint(a) != fingerprint(task(case=other))


def test_budget_cap_falls_back_to_the_library(tmp_path, sandbox):
    m, client = miner(tmp_path, [reply("unsure", 0.5)], max_per_hour=1)
    m.solve(task(seed=1))
    other = next(c for c in CASES if c.id != CASE.id)
    assert m.solve(task(case=other)) is ABSTAIN and len(client.requests) == 1


@pytest.mark.parametrize("trouble", [("refusal", "{}"), ("max_tokens", "{\"assess"), ("end_turn", "not json"),
                                     ("end_turn", RuntimeError("connection reset"))])
def test_model_trouble_never_takes_the_miner_down(tmp_path, sandbox, trouble):
    m, _ = miner(tmp_path, [trouble])
    assert m.solve(task()).verdict is Verdict.ABSTAIN


def test_live_tasks_in_other_domains_go_to_the_library_only(tmp_path, sandbox):
    m, client = miner(tmp_path, [])
    t = task()
    t = type(t)(**{**t.__dict__, "domain": "c"})
    assert m.solve(t) is ABSTAIN and client.requests == []


CONFIRM = Answer(Verdict.CONFIRM, 0.98, {"Exploit.sol": "x"})


@pytest.mark.parametrize("script, library, expect", [
    ([], CONFIRM, "source=library"),
    ([("refusal", "{}")], ABSTAIN, "source=refusal calls=1/20"),
    ([("max_tokens", "{\"assess")], ABSTAIN, "source=no-answer end=max_tokens calls=1/20"),
    ([("end_turn", "not json")], ABSTAIN, "source=no-answer end=bad_json calls=1/20"),
    ([("end_turn", RuntimeError("connection reset"))], ABSTAIN,
     "source=error calls=1/20 error=RuntimeError: connection reset"),
    ([reply("not_exploitable", 0.95)], ABSTAIN,
     "source=model assessment=not_exploitable confidence=0.95 p_real=0.05 reproduced=no attempts=1 end=answer calls=1/20"),
    ([reply("exploitable", 0.9, "contract Exploit { /* WORKS */ }")], ABSTAIN,
     "source=model assessment=exploitable confidence=0.90 p_real=0.90 reproduced=yes attempts=1 end=reproduced calls=1/20"),
    ([reply("exploitable", 0.9, "contract Exploit {}"), ("refusal", "{}")], ABSTAIN,
     "source=model assessment=exploitable confidence=0.90 p_real=0.90 reproduced=no attempts=2 end=refusal calls=1/20"),
])
def test_each_task_logs_one_line_saying_where_its_answer_came_from(tmp_path, sandbox, script, library, expect):
    lines, t = [], task()
    m, _ = miner(tmp_path, script, library=library, log=lines.append)
    m.solve(t)
    assert lines == [f"agent: task {t.task_id} {expect}"]


def test_the_log_says_when_the_hourly_budget_answered(tmp_path, sandbox):
    lines = []
    m, _ = miner(tmp_path, [reply("unsure", 0.5)], max_per_hour=1, log=lines.append)
    m.solve(task(seed=1))
    other = task(case=next(c for c in CASES if c.id != CASE.id))
    m.solve(other)
    assert lines[-1] == f"agent: task {other.task_id} source=budget calls=1/1"


def test_the_log_says_when_the_cache_answered(tmp_path, sandbox):
    lines = []
    m, _ = miner(tmp_path, [reply("not_exploitable", 0.95)], log=lines.append)
    m.solve(task(seed=1))
    again = task(seed=2)
    m.solve(again)
    assert lines[-1] == f"agent: task {again.task_id} source=cache assessment=not_exploitable reproduced=no"


def test_the_log_names_the_domain_the_model_does_not_handle(tmp_path, sandbox):
    lines, t = [], task()
    t = type(t)(**{**t.__dict__, "domain": "c"})
    m, _ = miner(tmp_path, [], log=lines.append)
    m.solve(t)
    assert lines == [f"agent: task {t.task_id} source=library domain=c"]


SUBQ_REPLY = {"assessment": "unsure", "confidence": 0.5, "root_cause": "Vault.withdraw",
              "rationale": "because", "exploit_sol": ""}


def subq_body(content=SUBQ_REPLY, finish="stop", prompt=100, completion=50):
    return {"choices": [{"finish_reason": finish, "message": {"role": "assistant",
                                                              "content": content if isinstance(content, str)
                                                              else json.dumps(content)}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


def subq_client(handler, **kw):
    return agent_mod.SubQClient("k-subq", base_url=kw.pop("base_url", "https://api.subq.example/v1"),
                                http=httpx2.Client(transport=httpx2.MockTransport(handler)), **kw)


def test_a_subq_reply_is_mapped_onto_the_surface_the_miner_already_speaks():
    seen = {}

    def handler(request):
        seen["url"], seen["auth"] = str(request.url), request.headers["Authorization"]
        seen["timeout"] = request.extensions.get("timeout")
        seen["body"] = json.loads(request.content)
        return httpx2.Response(200, json=subq_body())

    c = subq_client(handler)
    r = c.with_options(timeout=12.5).messages.create(
        model="subq-savant-1.4", max_tokens=16000, system="SYS", messages=[{"role": "user", "content": "hi"}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": {"type": "object"}}},
        cache_control={"type": "ephemeral"})
    assert r.stop_reason == "end_turn" and r.content[0].type == "text"
    assert json.loads(r.content[0].text) == SUBQ_REPLY
    assert r.usage.input_tokens == 100 and r.usage.output_tokens == 50
    assert seen["url"] == "https://api.subq.example/v1/chat/completions"
    assert seen["auth"] == "Bearer k-subq"
    assert seen["timeout"]["read"] == 12.5                     # the task's deadline reaches the request
    b = seen["body"]
    assert b["model"] == "subq-savant-1.4" and b["max_tokens"] == 16000
    assert b["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"}]
    assert b["reasoning_effort"] == "high"                     # the miner's "medium" maps to Savant's high
    assert b["response_format"] == {"type": "json_schema",
                                    "json_schema": {"name": "judgement", "strict": True,
                                                    "schema": {"type": "object"}}}
    assert "cache_control" not in b and "temperature" not in b  # Savant fixes temperature; never send it


@pytest.mark.parametrize("finish, stop", [("content_filter", "refusal"), ("length", "max_tokens"),
                                          ("stop", "end_turn"), (None, "end_turn")])
def test_subq_finish_reasons_map_to_the_miner_vocabulary(finish, stop):
    c = subq_client(lambda request: httpx2.Response(200, json=subq_body(finish=finish)))
    r = c.messages.create(model="m", max_tokens=10, system="s", messages=[{"role": "user", "content": "u"}])
    assert r.stop_reason == stop


def test_a_subq_conversation_flattens_assistant_blocks_to_plain_text():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx2.Response(200, json=subq_body())

    messages = [{"role": "user", "content": "judge this"},
                {"role": "assistant", "content": [SimpleNamespace(type="text", text=json.dumps(SUBQ_REPLY))]},
                {"role": "user", "content": "fix it"}]
    subq_client(handler).messages.create(model="m", max_tokens=10, system="s", messages=messages)
    assert [m["content"] for m in seen["body"]["messages"]] == ["s", "judge this", json.dumps(SUBQ_REPLY), "fix it"]


def test_subq_http_trouble_raises_so_the_task_logs_source_error():
    c = subq_client(lambda request: httpx2.Response(429, json={"error": "rate limited"}))
    with pytest.raises(httpx2.HTTPStatusError):
        c.messages.create(model="m", max_tokens=10, system="s", messages=[{"role": "user", "content": "u"}])


def test_provider_subq_builds_a_client_from_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / "llm.env"
    env.write_text("SUBQ_API_KEY=k-subq\nSUBQ_BASE_URL=https://proxy.example/v1\nPATH=/evil\n")
    for name in ("SUBQ_API_KEY", "SUBQ_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("REPROOF_LLM_ENV", str(env))
    monkeypatch.setenv("REPROOF_AGENT_PROVIDER", "subq")
    path = __import__("os").environ["PATH"]
    m = AgentMiner(Library(ABSTAIN), cache_path=str(tmp_path / "cache.json"), log=lambda *_: None)
    c = m.client()
    assert isinstance(c, agent_mod.SubQClient) and c.base_url == "https://proxy.example/v1"
    assert m.model == "subq-savant-1.4" and __import__("os").environ["PATH"] == path
    for name in ("SUBQ_API_KEY", "SUBQ_BASE_URL"):              # _load_env_file exported these; un-leak them
        __import__("os").environ.pop(name, None)


def test_provider_subq_with_a_key_in_the_environment_skips_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("REPROOF_AGENT_PROVIDER", "subq")
    monkeypatch.setenv("SUBQ_API_KEY", "k-env")
    monkeypatch.setenv("REPROOF_LLM_ENV", str(tmp_path / "no-such-file"))
    m = AgentMiner(Library(ABSTAIN), cache_path=str(tmp_path / "cache.json"), log=lambda *_: None)
    assert isinstance(m.client(), agent_mod.SubQClient) and m.client().base_url == "https://api.subq.ai/v1"


def test_provider_subq_without_any_key_raises(tmp_path, monkeypatch):
    for name in ("SUBQ_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("REPROOF_AGENT_PROVIDER", "subq")
    monkeypatch.setenv("REPROOF_LLM_ENV", str(tmp_path / "no-such-file"))
    m = AgentMiner(Library(ABSTAIN), cache_path=str(tmp_path / "cache.json"), log=lambda *_: None)
    with pytest.raises(RuntimeError, match="SUBQ_API_KEY"):
        m.client()


def test_subq_answers_a_task_end_to_end(tmp_path, sandbox, monkeypatch):
    """The whole policy, provider subq, against a scripted SubQ server: no anthropic import touched."""
    monkeypatch.setenv("REPROOF_AGENT_PROVIDER", "subq")
    monkeypatch.setenv("REPROOF_AGENT_MAX_TOKENS", "2000")
    poc = "contract Exploit { /* WORKS */ }"

    def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "subq-savant-1.4" and body["max_tokens"] == 2000
        assert body["messages"][0]["role"] == "system"
        return httpx2.Response(200, json=subq_body({**SUBQ_REPLY, "assessment": "exploitable",
                                                    "confidence": 0.9, "exploit_sol": poc}))

    m = AgentMiner(Library(ABSTAIN), client=subq_client(handler), model="subq-savant-1.4",
                   cache_path=str(tmp_path / "cache.json"), log=lambda *_: None)
    a = m.solve(task())
    assert a.verdict is Verdict.CONFIRM and "WORKS" in a.bundle["Exploit.sol"]


def test_key_file_sets_only_anthropic_variables(tmp_path, monkeypatch):
    env = tmp_path / "llm.env"
    env.write_text("export ANTHROPIC_API_KEY='k-test'\nPATH=/evil\n# comment\n")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("REPROOF_LLM_ENV", str(env))
    path = __import__("os").environ["PATH"]
    agent_mod._load_env_file()
    import os
    assert os.environ["ANTHROPIC_API_KEY"] == "k-test" and os.environ["PATH"] == path
    monkeypatch.delenv("ANTHROPIC_API_KEY")


@pytest.mark.docker
def test_end_to_end_in_the_real_sandbox(tmp_path):
    """With an empty library, the model's PoC (here the corpus exploit) is what confirms, on disguised code."""
    lib = ReferenceMiner.from_corpus(CASES, known=set(), runtime="docker")
    poc = CASE.exploit["Exploit.sol"]
    m = AgentMiner(lib, runtime="docker", client=FakeClient([reply("exploitable", 0.9, poc)]),
                   cache_path=str(tmp_path / "c.json"), log=lambda *_: None)
    assert m.solve(task()).verdict is Verdict.CONFIRM
    m = AgentMiner(lib, runtime="docker", client=FakeClient([reply("exploitable", 0.9, poc)] * 3),
                   cache_path=str(tmp_path / "d.json"), log=lambda *_: None)
    assert m.solve(task("patched_replay")).verdict is Verdict.ABSTAIN


def test_a_key_from_the_file_is_never_sent_to_an_inherited_gateway(tmp_path, monkeypatch):
    env = tmp_path / "llm.env"
    env.write_text("ANTHROPIC_API_KEY=sk-ant-test-not-a-real-key\n")
    monkeypatch.setenv("REPROOF_LLM_ENV", str(env))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.example.invalid")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    m = AgentMiner(Library(ABSTAIN), cache_path=str(tmp_path / "cache.json"), log=lambda *_: None)
    assert m.client().base_url.host == "api.anthropic.com"
    assert m.model == "claude-sonnet-5-5"


def test_the_file_may_name_its_own_endpoint(tmp_path, monkeypatch):
    env = tmp_path / "llm.env"
    env.write_text("ANTHROPIC_API_KEY=sk-ant-test-not-a-real-key\nANTHROPIC_BASE_URL=https://proxy.example.invalid\n")
    monkeypatch.setenv("REPROOF_LLM_ENV", str(env))
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    m = AgentMiner(Library(ABSTAIN), cache_path=str(tmp_path / "cache.json"), log=lambda *_: None)
    assert m.client().base_url.host == "proxy.example.invalid"
