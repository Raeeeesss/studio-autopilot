"""Email tasks through the Gmail connector: send an exact email, or check the inbox for the owner's replies.

The pipeline writes every word of the email; Claude only sends it (to the owner's own address: the account the
Gmail connector is signed in to, or ``email.owner`` in topics.json) and reports back.
"""

from __future__ import annotations

from typing import Any

from pipeline import approval
from pipeline.clock import iso, parse_iso
from pipeline.state import Job
from pipeline.tasks.core import Ctx, TaskDef, register, with_task_id

PURPOSES = ["approval", "reminder", "late", "voice_test", "voice_needed", "refs_needed", "manual_upload", "notice"]

EMAIL_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["sent", "to", "subject"],
        "properties": {
            "sent": {"const": True},
            "to": {"type": "string", "pattern": "@"},
            "subject": {"type": "string"},
            "message_id": {"type": "string"},
            "thread_id": {"type": "string"},
            "notes": {"type": "string"},
        },
    }
)


def _build_email(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    owner = ctx.settings.get("email", "owner", default="") or ""
    to = owner or "the owner's own address (the Gmail account the connector is signed in to)"
    return {
        "title": f"Send the {params['purpose']} email",
        "instructions": (
            f"Use the Gmail connector to send ONE email to {to}. Use exactly this subject and body (plain "
            "text, no changes, no attachments unless listed). Do not send it to anyone else. Then report the "
            "recipient address, the subject and the message/thread ids if the connector returns them.\n\n"
            f"SUBJECT: {params['subject']}\n\nBODY:\n{params['body']}"
        ),
        "context": {"purpose": params["purpose"]},
    }


def _check_email(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if out["subject"].strip() != params["subject"].strip():
        problems.append("send the email with exactly the given subject")
    owner = ctx.settings.get("email", "owner", default="") or ""
    if owner and owner.lower() not in out["to"].lower():
        problems.append("the email must go to the owner's address only")
    return problems


def _apply_email(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    now = iso(ctx.clock.now())
    record = {
        "purpose": params["purpose"],
        "subject": out["subject"],
        "to": out["to"],
        "at": now,
        "thread_id": out.get("thread_id"),
    }
    job.state.setdefault("emails", []).append(record)
    del job.state["emails"][:-60]
    purpose = params["purpose"]
    appr = job.state["approval"]
    if purpose == "approval":
        appr["requested_at"] = now
        appr["owner"] = out["to"]
        appr["thread_id"] = out.get("thread_id")
        appr["requested_sha"] = params.get("files", [])
        appr["reminders"] = []
    elif purpose == "reminder":
        appr.setdefault("reminders", []).append(params.get("slot", now))
    elif purpose == "late":
        job.state["late"]["emailed_at"] = now
        job.state["late"]["eta"] = params.get("eta")
        job.state["late"]["reason"] = params.get("reason")
        job.state["late"]["pending_email"] = None
    # every sent email's key is remembered, so queue_email never sends the same one twice
    job.state.setdefault("notices", {})[params.get("key", purpose)] = now


register(TaskDef("email", EMAIL_SCHEMA, _build_email, _check_email, _apply_email))


GMAIL_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["account_email", "query", "messages"],
        "properties": {
            "account_email": {"type": "string", "pattern": "@"},
            "query": {"type": "string"},
            "messages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["from", "date", "body_text"],
                    "properties": {
                        "from": {"type": "string"},
                        "date": {"type": "string"},
                        "subject": {"type": "string"},
                        "body_text": {"type": "string"},
                    },
                },
            },
        },
    }
)


def _build_gmail(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    about = "the voice test" if params.get("mode") == "voices" else job.date
    return {
        "title": f"Check Gmail for the owner's reply about {about}",
        "instructions": (
            "Use the Gmail connector (search_threads, then get_thread) with this query: "
            f"{params['query']!r}. Report EVERY message in the matching threads sent after "
            f"{params['since']} (ISO time, UTC), including the owner's replies: the From header, the date as ISO "
            "8601 with timezone, the subject, and the plain-text body (the reply part is enough). Report "
            "account_email = the address the Gmail connector is signed in to. Report an empty list if there "
            "are none. Do not reply to, label or delete anything."
        ),
        "context": params,
    }


def _check_gmail(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for msg in out["messages"]:
        try:
            parse_iso(msg["date"])
        except ValueError:
            problems.append(f"message date {msg['date']!r} is not ISO 8601")
    return problems


def _apply_voices_reply(ctx: Ctx, out: dict[str, Any], params: dict[str, Any]) -> None:
    from pipeline.voice import voicetest

    state = voicetest.load_state(ctx.paths)
    state["last_checked"] = iso(ctx.clock.now())
    owner = approval.address_of(state.get("owner") or out["account_email"])
    since = parse_iso(params["since"])
    characters = list(state.get("characters", []))
    best: tuple[Any, Any] | None = None
    for msg in out["messages"]:
        if approval.address_of(str(msg.get("from", ""))) != owner:
            continue
        sent = parse_iso(msg["date"])
        if sent <= since:
            continue
        parsed = voicetest.parse_voices(str(msg.get("body_text", "")), characters)
        if parsed is None:
            continue
        if best is None or sent > best[0]:
            best = (sent, parsed)
    if best is not None:
        state["reply"] = {"at": iso(best[0]), "value": best[1]}
    voicetest.save_state(ctx.paths, state)


def _apply_gmail(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    if params.get("mode") == "voices":
        _apply_voices_reply(ctx, out, params)
        return
    appr = job.state["approval"]
    appr["last_checked"] = iso(ctx.clock.now())
    owner = appr.get("owner") or out["account_email"]
    since = parse_iso(params["since"])
    reply = approval.decide(out["messages"], job.date, owner, since)
    if reply is not None:
        appr["reply"] = {"command": reply.command, "note": reply.note, "at": iso(reply.at), "from": reply.sender}


register(TaskDef("gmail_check", GMAIL_SCHEMA, _build_gmail, _check_gmail, _apply_gmail))
