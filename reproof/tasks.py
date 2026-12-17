"""Builds the tasks a validator sends: canaries with a known answer, and live reports.

Nothing a miner sees may depend on the hidden label. The same renderer writes
true and false reports, every snapshot gets a fresh salt so its hash never
repeats, and task ids are random.
"""
from __future__ import annotations

import random
import re
import secrets
from dataclasses import dataclass

from .corpus import Case
from .types import Task, TaskTruth, snapshot_hash

# kind -> (snapshot, report, label)
CANARY_KINDS = {
    "valid": ("vulnerable", "valid", True),
    "valid_misdescribed": ("vulnerable", "near_miss", True),   # right impact, wrong location: still real
    "patched_replay": ("patched", "valid", False),             # a true historical report on fixed code
    "near_miss": ("patched", "near_miss", False),
    "slop": ("patched", "slop", False),
}
VALID_KINDS = ("valid", "valid", "valid", "valid_misdescribed")
INVALID_KINDS = ("patched_replay", "near_miss", "slop")

_OPENERS = {
    "advisory": ["Security advisory", "Vulnerability report", "Advisory"],
    "bounty": ["Bug bounty submission", "Submission", "Report"],
    "terse": ["bug", "issue", "finding"],
    "verbose": ["Critical vulnerability discovered", "High severity finding", "Urgent: security issue"],
}


def render_report(claim: dict, rng: random.Random) -> str:
    """Renders a structured claim as report text in one of four styles, chosen independently of the claim."""
    style = rng.choice(sorted(_OPENERS))
    opener = rng.choice(_OPENERS[style])
    steps = list(claim["steps"])
    where = f"{claim['component']}.{claim['function']}"
    if style == "advisory":
        body = [f"# {opener}: {claim['bug_class']} in {where}", "",
                "## Summary", claim["summary"], "", "## Impact", claim["impact"], "",
                "## Reproduction", *[f"{i}. {s}" for i, s in enumerate(steps, 1)]]
    elif style == "bounty":
        body = [f"**{opener}** ({claim['bug_class']})", "", f"**Affected:** `{where}`", "",
                f"**Impact:** {claim['impact']}", "", f"**Details:** {claim['summary']}", "",
                "**Steps:**", *[f"- {s}" for s in steps]]
    elif style == "terse":
        body = [f"{opener}: {where} ({claim['bug_class']})", "", claim["summary"], "",
                "repro: " + " -> ".join(s.rstrip(".") for s in steps), "", "impact: " + claim["impact"]]
    else:
        body = [f"## {opener}", "",
                f"During a review of the code I identified a {claim['bug_class']} issue affecting `{where}`.",
                "", "### Description", claim["summary"], "", "### Proof of concept outline",
                *[f"Step {i}: {s}" for i, s in enumerate(steps, 1)], "", "### Impact assessment", claim["impact"],
                "", "### Recommendation", "Please investigate and remediate this issue as soon as possible."]
    return "\n".join(body) + "\n"


# --- disguise -----------------------------------------------------------------------------------
# A canary is a known case. Without a disguise a miner could recognise it by its contract or file
# names and replay a stored answer. Every canary therefore gets new, ordinary-looking names for the
# contracts, interfaces and libraries of the target and for the files that hold them, applied the same
# way to the report. Function names stay: they are the target's ABI, which a PoC calls through its own
# interfaces, and the oracle calls `Setup` by its fixed name and getters. Live reports are not
# disguised; their names are already whatever the reporter's code uses, and the generated names are
# chosen to look like real ones, so the disguise does not mark a task as a canary.
_NAME_HEADS = ("Stake", "Yield", "Swap", "Lend", "Vault", "Pool", "Bridge", "Escrow", "Reserve", "Credit", "Fee",
               "Reward", "Bond", "Margin", "Loan", "Asset", "Share", "Index", "Pair", "Token", "Treasury", "Fund",
               "Vote", "Claim", "Oracle", "Price", "Liquidity", "Deposit", "Collateral", "Auction")
_NAME_TAILS = ("Pool", "Vault", "Router", "Market", "Manager", "Controller", "Registry", "Ledger", "Escrow", "Bank",
               "Hub", "Gateway", "Keeper", "Distributor", "Minter", "Locker", "Book", "Desk", "Engine", "Module",
               "Treasury", "Exchange", "Factory", "Token", "Store", "Center", "Portal", "Agent", "Core", "Wallet")
_DECL = re.compile(r"^\s*(?:abstract\s+)?(?:contract|interface|library)\s+([A-Za-z_]\w*)", re.M)
_KEEP = {"Setup"}                                  # the oracle deploys `Setup` from Setup.sol by name


def _fresh_name(rng: random.Random, taken: set[str]) -> str:
    for _ in range(200):
        head, tail = rng.choice(_NAME_HEADS), rng.choice(_NAME_TAILS)
        if head == tail:
            continue
        name = head + tail
        if name not in taken:
            return name
    raise RuntimeError("no fresh contract name left")


def disguise_names(files: dict[str, str], rng: random.Random) -> dict[str, str]:
    """old name -> new name for every contract, interface and library declared in an EVM snapshot, except Setup."""
    declared = sorted({m.group(1) for text in files.values() for m in _DECL.finditer(text)} - _KEEP)
    words = {w for text in files.values() for w in re.findall(r"[A-Za-z_]\w*", text)}
    taken = set(words) | _KEEP
    mapping = {}
    for old in declared:
        new = _fresh_name(rng, taken)
        taken.add(new)
        mapping[old] = new
    return mapping


def _rename_text(text: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return text
    pattern = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)) + r")\b")
    return pattern.sub(lambda m: mapping[m.group(1)], text)


def apply_disguise(files: dict[str, str], mapping: dict[str, str]) -> dict[str, str]:
    """Renames identifiers in every file, and a file named after a renamed contract (imports follow)."""
    out = {}
    for path, text in files.items():
        head, _, name = path.rpartition("/")
        stem, dot, ext = name.partition(".")
        new_name = (mapping.get(stem, stem) + dot + ext) if dot else name
        out[(head + "/" if head else "") + new_name] = _rename_text(text, mapping)
    return out


def disguise_claim(claim: dict, mapping: dict[str, str]) -> dict:
    return {k: ([_rename_text(s, mapping) for s in v] if isinstance(v, list)
                else _rename_text(v, mapping) if isinstance(v, str) else v)
            for k, v in claim.items()}


def salt_snapshot(files: dict[str, str], rng: random.Random) -> dict[str, str]:
    """Adds a per-task build tag to every file, so a snapshot's hash cannot be matched against earlier rounds."""
    tag = f"{rng.getrandbits(64):016x}"
    return {path: f"// build {tag}\n{text}" for path, text in files.items()}


def new_task_id() -> str:
    return secrets.token_hex(8)


def canary_task(case: Case, kind: str, rng: random.Random, disguise: bool = True) -> tuple[Task, TaskTruth]:
    which, report, label = CANARY_KINDS[kind]
    files = case.vulnerable if which == "vulnerable" else case.patched
    claim = case.reports[report]
    if disguise and case.domain == "evm":
        mapping = disguise_names(files, rng)
        files, claim = apply_disguise(files, mapping), disguise_claim(claim, mapping)
    snap = salt_snapshot(files, rng)
    tid = new_task_id()
    task = Task(task_id=tid, domain=case.domain, snapshot=snap, snapshot_hash=snapshot_hash(snap),
                report_md=render_report(claim, rng), spec=case.spec)
    return task, TaskTruth(task_id=tid, kind=kind, label=label, case_id=case.id, domain=case.domain,
                           held_out=case.held_out)


def live_task(snapshot: dict[str, str], claim: dict, spec: dict, rng: random.Random, domain: str = "evm") -> tuple[Task, TaskTruth]:
    """A report from the intake queue: the validator does not know the answer."""
    snap = salt_snapshot(snapshot, rng)
    tid = new_task_id()
    task = Task(task_id=tid, domain=domain, snapshot=snap, snapshot_hash=snapshot_hash(snap),
                report_md=render_report(claim, rng), spec=spec)
    return task, TaskTruth(task_id=tid, kind="live", label=None, domain=domain)


@dataclass
class CanarySampler:
    cases: list[Case]
    rng: random.Random
    valid_share: float = 0.4      # the simulation shows blanket REFUTE breaks even at 23%; stay well above it

    def sample(self) -> tuple[Task, TaskTruth]:
        case = self.rng.choice(self.cases)
        pool = VALID_KINDS if self.rng.random() < self.valid_share else INVALID_KINDS
        return canary_task(case, self.rng.choice(pool), self.rng)
