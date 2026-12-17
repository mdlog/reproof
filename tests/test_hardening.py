"""Defects found in the review of 17 December 2026: what a hostile, broken or absent miner could do to a
validator, and what a caller without a key could do to a miner."""
import random
import socket
import subprocess

import pytest

import reproof.miners.policies as policies
import reproof.sandbox.runner as runner
import reproof.validator.engine as engine
from reproof import check
from reproof.corpus import load_corpus
from reproof.miners.policies import LazyRefuter, ReferenceMiner, Technique
from reproof.sandbox.runner import RunResult, run_evm, run_poc
from reproof.scoring import Ledger
from reproof.tasks import canary_task
from reproof.types import Answer, Task, TaskScore, TaskTruth, Verdict
from reproof.validator.engine import LocalClient, ValidatorCore

EVM, C = load_corpus("evm"), load_corpus("c")
EXPLOIT = "contract Exploit { function run(address) external payable {} }"


class Sends:
    """CONFIRMs every task with one fixed bundle."""

    def __init__(self, bundle):
        self.bundle = bundle

    def solve(self, task):
        return Answer(Verdict.CONFIRM, 0.9, self.bundle)


class Offline(LocalClient):
    """Registered, with an endpoint on chain, and never answers."""
    contacted = 0

    def commit(self, task):
        self.contacted += 1
        return None


def slop(seed=1, case=EVM[0]):
    return canary_task(case, "slop", random.Random(seed))


# --- one miner's malformed bundle used to abort the whole round, and with it everybody's scores ----

MALFORMED = {
    "a file where another path needs a directory": {"Exploit.sol": EXPLOIT, "a.sol": "//", "a.sol/b.sol": "//"},
    "a name longer than the file system takes": {"Exploit.sol": EXPLOIT, "a" * 300 + ".sol": "//"},
    "text that is not valid Unicode": {"Exploit.sol": EXPLOIT + "//\ud800"},
}


@pytest.mark.parametrize("bundle", MALFORMED.values(), ids=MALFORMED)
def test_a_malformed_bundle_costs_its_sender_and_nobody_else(bundle):
    core = ValidatorCore(runtime="docker")              # never reached: the bundle is refused before it runs
    rec = core.run_task(*slop(), [LocalClient("bad", Sends(bundle)), LocalClient("good", LazyRefuter())])
    assert rec.scores["bad"].outcome == "confirm_failed" and rec.scores["good"].outcome == "refute_correct"


def test_a_c_bundle_that_is_not_valid_unicode_is_the_miners_failure():
    res = run_poc("c", C[0].vulnerable, {"poc.b64": "\ud800"}, C[0].spec, runtime="docker")
    assert res.ok and not res.reproduced and res.stage == "rejected"


def test_a_sandbox_that_raises_on_one_bundle_still_scores_the_other_miners(monkeypatch):
    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(engine, "run_poc", broken)
    rec = ValidatorCore().run_task(*slop(), [LocalClient("a", Sends({"Exploit.sol": EXPLOIT})),
                                             LocalClient("b", LazyRefuter())])
    assert rec.scores["a"].outcome == "oracle_fault" and rec.scores["b"].outcome == "refute_correct"
    assert "disk full" in rec.to_json()["results"]["a"]["error"]


def test_a_bad_snapshot_is_never_blamed_on_the_miner():
    with pytest.raises(ValueError, match="snapshot"):
        run_evm({**EVM[0].patched, "x.sol": "//", "x.sol/y.sol": "//"}, {"Exploit.sol": EXPLOIT}, EVM[0].spec,
                runtime="docker")


@pytest.mark.parametrize("extra", [{"x.sol": "//\ud800"}, {"x.sol": "//", "x.sol/y.sol": "//"}])
def test_the_intake_refuses_a_snapshot_the_sandbox_cannot_write(extra):
    with pytest.raises(check.CheckError):
        check.validate({"snapshot": {**EVM[0].patched, **extra}, "report_md": "r", "spec": EVM[0].spec})


# --- a bundle the chain refuses used to count as an oracle fault: no penalty, and 30 s of sandbox time

def test_an_exploit_too_large_to_deploy_is_a_failed_confirm():
    big = ("// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\ncontract Exploit { bytes public b = hex\""
           + "ab" * 60000 + "\"; function run(address) external payable {} }")
    res = run_evm(EVM[0].patched, {"Exploit.sol": big}, EVM[0].spec, runtime="local")
    assert res.ok and res.fault == "miner" and not res.reproduced
    assert res.elapsed_s < 20


# --- a miner that stops answering used to keep its weight for ever ---------------------------------

def test_a_miner_that_goes_offline_loses_its_weight():
    core = ValidatorCore(runtime="docker", rng=random.Random(1))
    for hk in ("gone", "here"):
        core.ledger.state(hk).ema, core.ledger.state(hk).tasks = 0.8, 500
    clients = [Offline("gone", LazyRefuter()), LocalClient("here", LazyRefuter())]
    assert core.ledger.weights(["gone", "here"])["gone"] == 0.5
    for i in range(300):
        core.run_task(*slop(i), clients)
    assert core.close_epoch(["gone", "here"])["gone"] < 0.01


def test_a_hotkey_that_never_answers_stops_getting_the_newcomer_share():
    core = ValidatorCore(runtime="docker", rng=random.Random(1))
    clients = [Offline("silent", LazyRefuter()), LocalClient("here", LazyRefuter())]
    for i in range(core.params.newcomer_tasks):
        core.run_task(*slop(i), clients)
    assert core.close_epoch(["silent", "here"]) == {"silent": 0.0, "here": 1.0}


def test_a_silent_miner_is_rarely_contacted_and_another_takes_its_place():
    core = ValidatorCore(runtime="docker", fanout=2, rng=random.Random(1))
    gone = Offline("gone", LazyRefuter())
    clients = [gone] + [LocalClient(f"m{i}", LazyRefuter()) for i in range(3)]
    for i in range(200):
        rec = core.run_task(*slop(i), clients)
        assert len(rec.asked) == 2
    assert gone.contacted < 30                          # about 100 without the bench
    assert core.ledger.state("gone").epoch_tasks > 60   # the tasks it would have been drawn for still count


def test_a_miner_that_comes_back_is_asked_normally_again():
    core = ValidatorCore(runtime="docker", rng=random.Random(1))
    for i in range(20):
        core.run_task(*slop(i), [Offline("m", LazyRefuter()), LocalClient("here", LazyRefuter())])
    back, answered = LocalClient("m", LazyRefuter()), 0
    for i in range(100):
        answered += "m" in core.run_task(*slop(i), [back, LocalClient("here", LazyRefuter())]).scores
    assert answered > 50


# --- `likely_invalid` used to rest on skill measured on cases every miner has in its library --------

def verdicts(ledger, hk, n, *, correct_on_real, held_out, domain="evm"):
    """n real and n false canaries. The false ones are always refuted; the real ones are proved or refuted."""
    for _ in range(n):
        real, false = (TaskTruth("t", "valid", True, "c", held_out=held_out, domain=domain),
                       TaskTruth("t", "slop", False, "c", held_out=held_out, domain=domain))
        ledger.record(real, {hk: TaskScore(hk, Verdict.REFUTE, "x", 0.0, 0.0, correct_on_real)})
        ledger.record(false, {hk: TaskScore(hk, Verdict.REFUTE, "x", 0.0, 0.0, True)})


def test_a_miner_that_only_knows_the_public_cases_cannot_dismiss_a_report():
    """uid 5 on testnet: near-perfect overall, and wrong on every real bug outside its library."""
    ledger = Ledger()
    verdicts(ledger, "memorizer", 1000, correct_on_real=True, held_out=False)
    verdicts(ledger, "memorizer", 50, correct_on_real=False, held_out=True)
    assert ledger.skills()["memorizer"] > 0.9
    assert ledger.triage_skills("evm", held_out=True)["memorizer"] == 0.0


def test_a_miner_that_solves_held_out_cases_counts_in_that_domain_only():
    ledger = Ledger()
    verdicts(ledger, "solver", 50, correct_on_real=True, held_out=True)
    assert ledger.triage_skills("evm", held_out=True)["solver"] > 0.9
    assert ledger.triage_skills("c", held_out=True)["solver"] == 0.0
    restored = Ledger().load_json(ledger.to_json())
    assert restored.triage_skills("evm", held_out=True) == ledger.triage_skills("evm", held_out=True)


def test_a_ledger_from_before_held_out_counts_still_loads():
    old = {"version": 1, "miners": {"m": {"ema": 0.8, "tasks": 500, "canary": [200, 0, 300, 0]}}}
    ledger = Ledger().load_json(old)
    assert ledger.skills()["m"] > 0.9 and ledger.triage_skills("evm", held_out=True)["m"] == 0.0
    assert ledger.triage_skills("evm", held_out=False) == ledger.skills()     # a validator without private cases


def test_a_task_built_from_a_held_out_case_says_so_to_the_validator_only():
    case = load_corpus("evm")[0]
    case.held_out = True
    task, truth = slop(case=case)
    assert truth.held_out and truth.domain == "evm" and not hasattr(task, "held_out")


# --- a run's result used to be kept for the life of the process, though no later task can match it ---

def test_the_validator_does_not_remember_old_runs():
    core = ValidatorCore(runtime="docker")
    for i in range(5):
        core.run_task(*slop(i), [LocalClient("bad", Sends(MALFORMED["text that is not valid Unicode"]))])
    assert len(core._cache) <= 1


# --- `--runtime auto` used to run untrusted code on the host when Docker was down -------------------

HARMLESS_C = {"harness.c": "#include <stddef.h>\n#include <stdint.h>\n"
                           "int LLVMFuzzerTestOneInput(const uint8_t *d, size_t n) { return 0; }\n"}


def test_a_docker_that_does_not_answer_never_moves_the_sandbox_to_the_host(monkeypatch):
    def guarded(cmd, *a, **k):
        raise AssertionError(f"ran on the host: {cmd}")
    monkeypatch.setattr(runner.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(runner, "docker_available", lambda image=None: False)
    monkeypatch.setattr(runner.subprocess, "run", guarded)
    for domain, snapshot, bundle in (("c", HARMLESS_C, {"poc.b64": ""}),
                                     ("evm", EVM[0].vulnerable, {"Exploit.sol": EXPLOIT})):
        res = run_poc(domain, snapshot, bundle, {}, runtime="auto")
        assert not res.ok and res.stage == "no_sandbox" and res.fault == "oracle"


def test_without_docker_auto_runs_evm_code_locally_and_c_code_never(monkeypatch):
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    assert runner.pick_runtime("auto", "evm", "img") == "local"
    with pytest.raises(runner.SandboxUnavailable):
        runner.pick_runtime("auto", "c", "img")
    assert runner.pick_runtime("local", "c", "img") == "local"              # only when asked for by name


def test_a_local_sandbox_does_not_inherit_credentials(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "SUBQ_API_KEY", "GH_TOKEN"):
        monkeypatch.setenv(name, "secret")
    seen = {}
    real = subprocess.run
    monkeypatch.setattr(runner.subprocess, "run", lambda cmd, **k: seen.update(k) or real(["true"], capture_output=True, text=True))
    run_evm(EVM[0].patched, {"Exploit.sol": EXPLOIT}, EVM[0].spec, runtime="local")
    assert "PATH" in seen["env"] and "secret" not in seen["env"].values()


def test_a_miner_says_at_start_that_it_has_no_sandbox(monkeypatch):
    pytest.importorskip("bittensor")
    from reproof.neurons import miner

    class Stop(Exception):
        pass

    def no_chain(*a, **k):                  # stop before anything is registered
        raise Stop
    monkeypatch.setattr(miner, "Chain", no_chain)
    monkeypatch.setattr(runner.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(runner, "docker_available", lambda image=None: False)
    logs = []
    with pytest.raises(Stop):
        miner.run(network="test", netuid=1, wallet=None, host="0.0.0.0", port=8091, external_ip="8.8.8.8",
                  policy="reference", runtime="auto", min_validator_stake=0.0, refresh_s=60.0, register=False,
                  log=logs.append)
    assert any("warning" in line and "Docker" in line for line in logs)


# --- the reference miner used to refute every C report it had no technique for ----------------------

@pytest.mark.parametrize("case", C, ids=lambda c: c.id)
def test_a_c_technique_fits_its_own_target_and_no_other(case):
    tech = Technique.from_case(case)
    assert tech.applies_to(case.vulnerable, "c") and tech.applies_to(case.patched, "c")
    assert not [o.id for o in C if o.id != case.id and tech.applies_to(o.vulnerable, "c")]


def test_a_c_report_outside_the_library_is_not_refuted(monkeypatch):
    monkeypatch.setattr(policies, "run_poc", lambda *a, **k: RunResult(ok=True, reproduced=False, stage="done"))
    answer = ReferenceMiner.from_corpus(C).solve(Task("t", "c", HARMLESS_C, "h", "an unknown bug", {}))
    assert answer.verdict is Verdict.ABSTAIN


@pytest.mark.parametrize("inconclusive", [
    RunResult(ok=False, reproduced=False, stage="oracle_fault", fault="oracle"),
    RunResult(ok=True, reproduced=False, stage="timeout", error="exceeded 240s")], ids=["fault", "timeout"])
def test_a_run_that_proved_nothing_is_not_a_refutation(monkeypatch, inconclusive):
    monkeypatch.setattr(policies, "run_poc", lambda *a, **k: inconclusive)
    assert ReferenceMiner.from_corpus(EVM).solve(slop()[0]).verdict is Verdict.ABSTAIN


# --- callers without a key could hold every slot of a miner's server ---------------------------------

@pytest.fixture
def served():
    bt = pytest.importorskip("bittensor")
    from bittensor.keyfiles import Keypair

    from reproof.net import HttpMinerClient, MinerNode, MinerServer
    validator, miner = Keypair.create_from_uri("//TestValidator"), Keypair.create_from_uri("//TestMiner")
    node = MinerNode(miner, LazyRefuter(), allow=lambda hk: hk == validator.ss58_address, log=lambda m: None)
    node.set_trusted([validator.ss58_address])
    server = MinerServer(node, "127.0.0.1", 0).start()
    held = []

    def stall(source):
        s = socket.create_connection(("127.0.0.1", server.port), timeout=5, source_address=(source, 0))
        s.sendall(b"POST /v1/commit HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\n")   # and never the body
        held.append(s)
        return s
    yield stall, HttpMinerClient(miner.ss58_address, f"127.0.0.1:{server.port}", validator)
    for s in held:
        s.close()
    server.stop()
    bt.http_auth.clear_verifier(miner.ss58_address)


def closed_by_server(s):
    s.settimeout(0.5)
    try:
        return s.recv(1) == b""
    except TimeoutError:
        return False
    except OSError:
        return True


def test_unsigned_connections_do_not_keep_a_validator_out(served):
    from reproof.net import MAX_CONCURRENT
    stall, client = served
    for i in range(MAX_CONCURRENT + 8):
        stall(f"127.0.0.{20 + i % 4}")
    assert client.commit(slop()[0]) is not None, client.last_error


def test_one_address_cannot_hold_connections_without_limit(served):
    from reproof.net import MAX_PER_ADDRESS
    stall, client = served
    conns = []
    for _ in range(MAX_PER_ADDRESS + 5):
        try:
            conns.append(stall("127.0.0.30"))
        except OSError:
            pass
    assert sum(not closed_by_server(s) for s in conns) <= MAX_PER_ADDRESS
    assert client.commit(slop()[0]) is not None, client.last_error
