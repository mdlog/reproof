"""Canary construction: the disguise must hide a case's names without breaking an honest PoC."""
import random
import re

import pytest

from reproof.corpus import load_corpus
from reproof.miners.policies import Memorizer
from reproof.tasks import (CANARY_KINDS, apply_disguise, canary_task, disguise_claim, disguise_names,
                           render_report)

CASES = load_corpus()
NATURAL = re.compile(r"^[A-Z][a-z]+[A-Z][a-z]+$")


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_disguise_renames_every_declared_name_but_setup(case):
    rng = random.Random(7)
    mapping = disguise_names(case.vulnerable, rng)
    assert mapping and "Setup" not in mapping
    assert all(NATURAL.match(new) for new in mapping.values()), mapping
    assert len(set(mapping.values())) == len(mapping)
    words = {w for text in case.vulnerable.values() for w in re.findall(r"[A-Za-z_]\w*", text)}
    assert not set(mapping.values()) & words                    # never collides with an existing identifier

    files = apply_disguise(case.vulnerable, mapping)
    assert "Setup.sol" in files
    text = "\n".join(files.values())
    for old, new in mapping.items():
        assert not re.search(rf"\b{old}\b", text), old
        assert f"{old}.sol" not in files and (f"{new}.sol" in files or f"{old}.sol" not in case.vulnerable)
    # function names are the target's ABI: a PoC calls them through its own interface, so they stay
    functions = lambda t: set(re.findall(r"function\s+(\w+)", t))
    assert functions("\n".join(case.vulnerable.values())) == functions(text)


def test_disguised_report_names_the_disguised_component():
    case = CASES[0]
    rng = random.Random(3)
    mapping = disguise_names(case.vulnerable, rng)
    claim = disguise_claim(case.reports["valid"], mapping)
    component = case.reports["valid"]["component"]
    if component in mapping:
        assert claim["component"] == mapping[component]
    assert claim["steps"] and isinstance(claim["steps"], list)
    assert render_report(claim, random.Random(1))


def test_every_canary_gets_different_names_and_the_label_is_unchanged():
    case = CASES[0]
    rng = random.Random(11)
    seen = set()
    for kind in CANARY_KINDS:
        task, truth = canary_task(case, kind, rng)
        assert truth.label == CANARY_KINDS[kind][2]
        seen.add(tuple(sorted(task.snapshot)))
    assert len(seen) > 1


def test_memorizer_no_longer_recognises_a_disguised_canary():
    rng = random.Random(5)
    memo = Memorizer(CASES)
    for case in CASES:
        task, _ = canary_task(case, "valid", rng)
        assert memo.solve(task).bundle is None


@pytest.mark.docker
@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_reference_exploit_still_reproduces_on_a_disguised_snapshot(case):
    from reproof.sandbox.runner import run_evm
    rng = random.Random(23)
    vuln = apply_disguise(case.vulnerable, disguise_names(case.vulnerable, rng))
    patched = apply_disguise(case.patched, disguise_names(case.patched, rng))
    ok = run_evm(vuln, case.exploit, case.spec, runtime="docker")
    assert ok.ok and ok.reproduced, ok
    fixed = run_evm(patched, case.exploit, case.spec, runtime="docker")
    assert fixed.ok and not fixed.reproduced, fixed
