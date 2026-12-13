"""Learning loop (playbook section 10): analytics 48 h and 7 days after posting -> ``playbook/learnings.md``.

Rules are numbered L1, L2, ... and never deleted: a replaced rule is marked ``[superseded by Lx]``.
Changing learnings.md changes its sha256, so the next run must read it again (playbook gate).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from pipeline.clock import parse_iso
from pipeline.config import Paths
from pipeline.jsonio import write_text

RULE = re.compile(r"^- (L\d+) \[(active|superseded[^\]]*)\] (.*)$")
HEADER = (
    "# Learnings — grows from analytics\n\n"
    "Every run reads this file with VIDEO_PLAYBOOK.md before any work and applies the active rules.\n"
    "Never delete a rule: mark it superseded.\n\n"
    "## Rules\n\n"
    "## Findings log\n"
)
CHECKPOINTS = (("48h", timedelta(hours=48)), ("7d", timedelta(days=7)))


def _text(paths: Paths) -> str:
    try:
        return paths.learnings.read_text(encoding="utf-8")
    except FileNotFoundError:
        return HEADER


def rule_ids(paths: Paths) -> list[str]:
    return [m.group(1) for line in _text(paths).splitlines() if (m := RULE.match(line))]


def active_rules(paths: Paths) -> list[str]:
    return [
        f"{m.group(1)}: {m.group(3)}"
        for line in _text(paths).splitlines()
        if (m := RULE.match(line)) and m.group(2) == "active"
    ]


def due(state: dict[str, Any], now: datetime) -> str | None:
    posted = state.get("publish", {}).get("posted_at")
    if not posted:
        return None
    start = parse_iso(posted)
    for name, delay in CHECKPOINTS:
        if name not in state.get("analytics", {}) and now >= start + delay:
            return name
    return None


def record(paths: Paths, job: str, state: dict[str, Any], out: dict[str, Any], now: str) -> str:
    text = _text(paths)
    if "## Rules" not in text or "## Findings log" not in text:
        text = HEADER + "\n" + text
    ids = [int(i[1:]) for i in rule_ids(paths)]
    new_id = f"L{(max(ids) + 1) if ids else 1}"
    superseded = set(out["rule_change"]["supersedes"])
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = RULE.match(line)
        if match and match.group(1) in superseded and match.group(2) == "active":
            lines[index] = f"- {match.group(1)} [superseded by {new_id}] {match.group(3)}"
    text = "\n".join(lines) + "\n"
    rule_line = f"- {new_id} [active] {out['rule_change']['rule']} (from {job}, {out['checkpoint']}, {now[:10]})"
    rules_at = text.index("## Rules") + len("## Rules")
    log_at = text.index("## Findings log")
    rules_block = text[rules_at:log_at].rstrip("\n")
    text = text[:rules_at] + rules_block + ("\n" if rules_block else "\n\n") + rule_line + "\n\n" + text[log_at:]
    metrics = "; ".join(
        f"{m['platform']}: views {m['views']}, 3s {m['hold_3s_pct']}%, 30s {m['hold_30s_pct']}%, avg {m['avg_pct_viewed']}%"
        for m in out["metrics"]
    )
    section = [
        "",
        f"### {job} — {out['checkpoint']} ({state.get('type')}, hook {state.get('hook_archetype')})",
        f"- metrics: {metrics or 'none available'}",
        *[f"- {f}" for f in out["findings"]],
        *[
            f"- drop at {d['t_s']} s ({m['platform']}): {d['on_screen']}"
            for m in out["metrics"]
            for d in m["drop_points"]
        ],
        f"- rule: {new_id}",
    ]
    text = text.rstrip("\n") + "\n" + "\n".join(section) + "\n"
    write_text(paths.learnings, text)
    return new_id
