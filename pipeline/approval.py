"""Approval: the email text, the owner's reply parser (APPROVE / REGEN / REJECT) and the SHA-256 binding.

Hard rule 5: never publish without the owner's approval of that exact file. The approval email lists the
SHA-256 of every file to be posted; an APPROVE only counts when it came from the owner after that email and the
files on the Release still have those hashes when publishing starts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pipeline.clock import IST, iso, parse_iso, to_ist

COMMAND = re.compile(r"^\s*(APPROVE|REGEN|REJECT)\b[\s:]*(\d{4}-\d{2}-\d{2})?(?:\s+(.*))?$", re.I)
QUOTE_START = re.compile(r"^\s*(On .+wrote:|-----Original Message-----|From: .+|>)", re.I)


@dataclass(frozen=True)
class Reply:
    command: str  # APPROVE | REGEN | REJECT
    job: str
    note: str
    at: datetime
    sender: str


def subject_for(tag: str, job: str, what: str) -> str:
    return f"{tag} {job} — {what}"


def _fresh_lines(body: str) -> list[str]:
    """The reply's own lines: stop at the quoted original."""
    out: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n"):
        if QUOTE_START.match(line):
            break
        out.append(line)
    return out


def parse_reply(body: str, job: str) -> tuple[str, str] | None:
    """(COMMAND, note) from the first command line naming ``job`` (a bare command counts for the job too)."""
    for line in _fresh_lines(body):
        match = COMMAND.match(line)
        if not match:
            continue
        command, date, note = match.group(1).upper(), match.group(2), (match.group(3) or "").strip()
        if date and date != job:
            continue
        return command, note
    return None


def address_of(text: str) -> str:
    """The first e-mail address in ``text``, lower-case ('' when none)."""
    return _addr(text)


def _addr(text: str) -> str:
    found = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text or "")
    return found.group(0).lower() if found else ""


def decide(messages: list[dict[str, Any]], job: str, owner: str, requested_at: datetime) -> Reply | None:
    """The newest valid command from the owner sent after the approval request."""
    owner_addr = _addr(owner)
    best: Reply | None = None
    for msg in messages:
        if not owner_addr or _addr(str(msg.get("from", ""))) != owner_addr:
            continue
        try:
            sent = parse_iso(str(msg.get("date", "")))
        except ValueError:
            continue
        if sent <= requested_at:
            continue
        parsed = parse_reply(str(msg.get("body_text", "")), job)
        if parsed is None:
            continue
        reply = Reply(parsed[0], job, parsed[1], sent, owner_addr)
        if best is None or reply.at > best.at:
            best = reply
    return best


def reminder_due(now: datetime, requested_at: datetime, sent: list[str], hours: list[int]) -> bool:
    """At most one reminder at each listed IST hour (09:00 and 18:00), never in the first hour."""
    if (now - requested_at).total_seconds() < 3600:
        return False
    local = to_ist(now)
    for hour in sorted(hours, reverse=True):
        slot = local.replace(hour=hour, minute=0, second=0, microsecond=0)
        if local >= slot:
            key = f"{slot.date().isoformat()}T{hour:02d}"
            return key not in sent and slot > to_ist(requested_at)
    return False


def reminder_key(now: datetime, hours: list[int]) -> str:
    local = to_ist(now)
    for hour in sorted(hours, reverse=True):
        if local.hour >= hour:
            return f"{local.date().isoformat()}T{hour:02d}"
    return f"{local.date().isoformat()}T00"


def approval_body(
    job: dict[str, Any], files: list[dict[str, Any]], qa: dict[str, Any], post: dict[str, Any], links: dict[str, str]
) -> str:
    scores = qa.get("visual", {}).get("scores", {})
    tech = qa.get("technical", {})
    ladder = job.get("ladder", {}).get("log", [])
    lines = [
        f"Video for {job['job']} is ready for your approval.",
        "",
        f"Title: {job.get('title')}",
        f"Type: {job.get('type')}" + (f" ({job.get('product')})" if job.get("product") else ""),
        f"Hook archetype: {job.get('hook_archetype')}",
        f"Description: {job.get('description', '')}",
        f"Hashtags: {' '.join(job.get('hashtags') or [])}",
        f"Proposed posting time: {post.get('posting_time_ist')} IST",
        "",
        "Caption (English):",
        post.get("caption", ""),
        "",
        "QA (all must pass):",
        *[f"  {k}: {v}/10" for k, v in scores.items()],
        f"  technical: {'PASS' if tech.get('passed') else 'FAIL'} — {tech.get('summary', '')}",
        f"  real motion: every shot passed the motion check ({tech.get('motion_summary', '')})",
        "",
        "Files (SHA-256 — your APPROVE covers exactly these):",
        *[f"  {f['label']}: {f['name']} — {f['sha256']}" for f in files],
        "",
        f"Watch / download: {links.get('release')}",
        f"Thumbnail: {links.get('thumbnail', '')}",
        f"QA report: {links.get('qa', '')}",
    ]
    if ladder:
        lines += ["", "Deadline ladder escalations:"]
        lines += [f"  {e.get('at', '')} level {e.get('level')}: {e.get('reason')}" for e in ladder[-10:]]
    lines += [
        "",
        "Reply with ONE line:",
        f"  APPROVE {job['job']}",
        f"  REGEN {job['job']} <what to change>",
        f"  REJECT {job['job']}",
        "",
        "Nothing is posted or scheduled without your APPROVE.",
    ]
    return "\n".join(lines)


def late_body(job: str, reason: str, eta: datetime) -> str:
    return "\n".join(
        [
            f"Video will be late: {reason}.",
            f"ETA: {to_ist(eta).strftime('%Y-%m-%d %H:%M')} IST (earliest, if the iPad works from now on).",
            "",
            "Nothing is faked: every shot stays a real generated motion clip. Work continues automatically and",
            "tomorrow's job waits until this one is delivered.",
            "",
            "Check: iPad on charger + Wi-Fi, Draw Things open with the API Server started, Scriptable automation on.",
            f"Job: {job}",
        ]
    )


def eta_text(eta: datetime) -> str:
    return to_ist(eta).astimezone(IST).strftime("%Y-%m-%d %H:%M IST")


def stamp(now: datetime) -> str:
    return iso(now)
