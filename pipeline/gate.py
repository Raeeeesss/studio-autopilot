"""The playbook gate (hard rule 8).

``state.json`` must hold ``playbook_read`` = the sha256 of ``VIDEO_PLAYBOOK.md``, ``playbook/learnings.md`` and
``ROCDUERT_CONTEXT.md`` as read in *this* run (cloud session), plus the playbook's section 11 checklist.

Two checks:
- leaving RESEARCH: the hashes match the files now, were recorded in this session, and checklist items for
  reading, type pick and research are ticked;
- releasing work to the iPad (end of REFS): every section 11 item is ticked.
(The checklist's hook/script/shot-list items can only be ticked after SCRIPT and SHOTLIST, so "fully ticked"
is enforced before generation starts, which is what section 11 calls the pre-generation checklist.)
"""

from __future__ import annotations

import re
from typing import Any

from pipeline.clock import Clock, iso
from pipeline.config import Paths
from pipeline.jsonio import sha256_file
from pipeline.state import Job

GATED_FILES = ("VIDEO_PLAYBOOK.md", "playbook/learnings.md", "ROCDUERT_CONTEXT.md")

# Checklist item -> internal key, matched by words in the item text (the owner may reword items slightly).
_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("read", ("read video_playbook", "learnings.md")),
    ("type", ("type chosen", "rotation")),
    ("research", ("research file",)),
    ("hook", ("hook written",)),
    ("script", ("script follows",)),
    ("shotlist", ("shot list",)),
    ("refs", ("reference sheet",)),
    ("brand", ("brand colours", "brand colors")),
)
RESEARCH_EXIT_KEYS = ("read", "type", "research")


def file_hashes(paths: Paths) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in GATED_FILES:
        file = paths.root / name
        out[name] = sha256_file(file) if file.is_file() else "missing"
    return out


def checklist_items(playbook_text: str) -> list[tuple[str, str]]:
    """(key, text) for every '- [ ]' line in section 11. Unknown items get keys 'extra-N'."""
    match = re.search(r"^## 11\..*?$(.*?)(?=^## |\Z)", playbook_text, flags=re.M | re.S)
    if not match:
        return []
    items: list[tuple[str, str]] = []
    extra = 0
    for line in match.group(1).splitlines():
        found = re.match(r"\s*-\s*\[[ xX]\]\s*(.+)", line)
        if not found:
            continue
        text = found.group(1).strip()
        lowered = text.lower()
        key = next((k for k, words in _KEYWORDS if any(w in lowered for w in words)), None)
        if key is None or any(k == key for k, _ in items):
            extra += 1
            key = f"extra-{extra}"
        items.append((key, text))
    return items


def record_ack(job: Job, paths: Paths, clock: Clock, session: str, hashes: dict[str, str]) -> None:
    job.state["playbook_read"] = {
        **{name: hashes[name] for name in GATED_FILES},
        "session": session,
        "at": iso(clock.now()),
    }
    text = (paths.playbook).read_text(encoding="utf-8")
    for key, item in checklist_items(text):
        if key == "read":
            job.tick(clock, key, item, f"sha256 recorded in session {session}")


def ack_problems(job: Job, paths: Paths, session: str) -> list[str]:
    read: dict[str, Any] | None = job.state.get("playbook_read")
    if not read:
        return ["the playbook has not been read in this job (no playbook_read in state.json)"]
    problems: list[str] = []
    current = file_hashes(paths)
    for name in GATED_FILES:
        if read.get(name) != current[name]:
            problems.append(f"{name} changed since it was read (sha256 differs): read it again")
    if read.get("session") != session:
        problems.append("the playbook was read in an earlier run, not in this one: read it again")
    return problems


def gate_problems(job: Job, paths: Paths, session: str, through: str) -> list[str]:
    """Problems blocking the next step ('research' = leave RESEARCH; 'generation' = release to the iPad)."""
    problems = ack_problems(job, paths, session)
    items = checklist_items(paths.playbook.read_text(encoding="utf-8"))
    needed = [k for k, _ in items] if through == "generation" else list(RESEARCH_EXIT_KEYS)
    texts = dict(items)
    for key in needed:
        if not job.checklist_ticked(key):
            problems.append(f"checklist not ticked: {texts.get(key, key)}")
    return problems
