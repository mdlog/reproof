"""Both domains through the same miner and validator code: each task goes to its own oracle."""
import random

import pytest

from reproof.corpus import load_all, load_corpus
from reproof.miners.policies import ReferenceMiner
from reproof.tasks import canary_task
from reproof.types import Verdict
from reproof.validator.engine import ValidatorCore

ALL = load_all()
C = load_corpus("c")


def test_load_all_has_both_domains():
    assert {c.domain for c in ALL} == {"evm", "c"} and len(C) >= 6


def test_techniques_only_apply_in_their_own_domain():
    m = ReferenceMiner.from_corpus(ALL)
    evm_task = canary_task(load_corpus()[0], "valid", random.Random(1))[0]
    c_task = canary_task(C[0], "valid", random.Random(1))[0]
    assert {t.domain for t in m.techniques if t.applies_to(evm_task.snapshot, evm_task.domain)} == {"evm"}
    assert {t.domain for t in m.techniques if t.applies_to(c_task.snapshot, c_task.domain)} == {"c"}


@pytest.mark.docker
def test_a_c_canary_through_the_reference_miner_and_the_validator_oracle():
    miner = ReferenceMiner.from_corpus(ALL, runtime="docker")
    core = ValidatorCore(runtime="docker")
    case = C[0]
    task = canary_task(case, "valid", random.Random(2))[0]
    a = miner.solve(task)
    assert a.verdict is Verdict.CONFIRM and set(a.bundle) == {"poc.b64"}
    res = core.verify(task, a.bundle)
    assert res.ok and res.reproduced
    fixed = canary_task(case, "patched_replay", random.Random(3))[0]
    assert miner.solve(fixed).verdict is Verdict.REFUTE
    assert not core.verify(fixed, a.bundle).reproduced
