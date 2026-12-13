"""Gmail reply parsing (APPROVE/REGEN/REJECT, VOICES), reminders, approval body, owner-only rule."""

from __future__ import annotations

from datetime import datetime

from pipeline import approval
from pipeline.clock import IST, iso
from pipeline.voice import voicetest

JOB = "2026-12-15"
REQUESTED = datetime(2026, 12, 15, 12, 0, tzinfo=IST)


def test_parse_reply_variants() -> None:
    assert approval.parse_reply(f"APPROVE {JOB}", JOB) == ("APPROVE", "")
    assert approval.parse_reply("approve", JOB) == ("APPROVE", "")
    assert approval.parse_reply(f"REGEN {JOB} music quieter please", JOB) == ("REGEN", "music quieter please")
    assert approval.parse_reply(f"Reject: {JOB}", JOB) == ("REJECT", "")
    assert approval.parse_reply("APPROVE 2026-12-14", JOB) is None  # a different day's video
    assert approval.parse_reply("looks good!", JOB) is None


def test_quoted_text_is_ignored() -> None:
    body = f"thanks\n\nOn Mon, 15 Dec 2026 the autopilot wrote:\n> APPROVE {JOB}\n"
    assert approval.parse_reply(body, JOB) is None
    body2 = f"REGEN {JOB} captions higher\n\nOn Mon wrote:\n> APPROVE {JOB}"
    assert approval.parse_reply(body2, JOB) == ("REGEN", "captions higher")


def test_decide_owner_only_after_request_newest_wins() -> None:
    def msg(sender: str, minutes: int, body: str) -> dict:
        return {"from": sender, "date": iso(REQUESTED.replace(minute=minutes)), "body_text": body}

    messages = [
        msg("Someone <evil@example.com>", 10, f"APPROVE {JOB}"),
        msg("Owner <owner@example.com>", 5, f"REGEN {JOB} music louder"),
        msg("Owner <owner@example.com>", 20, f"APPROVE {JOB}"),
        {"from": "Owner <owner@example.com>", "date": iso(REQUESTED.replace(hour=11)), "body_text": f"REJECT {JOB}"},
    ]
    reply = approval.decide(messages, JOB, "owner@example.com", REQUESTED)
    assert reply is not None and reply.command == "APPROVE"
    assert approval.decide(messages[:1], JOB, "owner@example.com", REQUESTED) is None


def test_reminders_at_most_at_0900_and_1800() -> None:
    hours = [9, 18]
    requested = datetime(2026, 12, 15, 7, 0, tzinfo=IST)
    assert not approval.reminder_due(datetime(2026, 12, 15, 7, 30, tzinfo=IST), requested, [], hours)  # first hour
    assert approval.reminder_due(datetime(2026, 12, 15, 9, 10, tzinfo=IST), requested, [], hours)
    key = approval.reminder_key(datetime(2026, 12, 15, 9, 10, tzinfo=IST), hours)
    assert key == "2026-12-15T09"
    assert not approval.reminder_due(datetime(2026, 12, 15, 10, 0, tzinfo=IST), requested, [key], hours)
    assert approval.reminder_due(datetime(2026, 12, 15, 18, 1, tzinfo=IST), requested, [key], hours)
    assert not approval.reminder_due(datetime(2026, 12, 15, 17, 59, tzinfo=IST), requested, [key], hours)


def test_approval_body_has_qa_report_scores_and_reply_lines() -> None:
    state = {
        "job": JOB,
        "type": "skill",
        "title": "Two branches at once",
        "hook_archetype": "bold_claim",
        "description": "Git worktrees in 15 seconds",
        "hashtags": ["#git", "#developers", "#codingtips"],
    }
    files = [{"label": "reel cut", "name": "r.mp4", "sha256": "ab" * 32}]
    qa = {
        "technical": {"passed": True, "summary": "all technical checks pass", "motion_summary": "6 shots moved"},
        "visual": {"scores": {"hook_strength": 9, "real_motion": 9}, "summary": "ok"},
        "rounds": 1,
    }
    body = approval.approval_body(
        state,
        files,
        qa,
        {"caption": "cap", "posting_time_ist": "19:00"},
        {"release": "https://example/rel", "qa": "jobs/x/qa/report.json"},
    )
    for needed in (
        "APPROVE",
        "REGEN",
        "REJECT",
        JOB,
        "ab" * 32,
        "QA",
        "hook_strength",
        "real motion",
        "Two branches at once",
        "bold_claim",
        "Git worktrees in 15 seconds",
        "#codingtips",
        "https://example/rel",
        "Type: skill",
    ):
        assert needed.lower() in body.lower(), needed


def test_voices_reply() -> None:
    chars = ["Arjun", "Raghavan"]
    assert voicetest.parse_voices("VOICES Arjun=A3 raghavan=a5", chars) == {"Arjun": "A3", "Raghavan": "A5"}
    assert voicetest.parse_voices("VOICES NONE", chars) == "NONE"
    assert voicetest.parse_voices("hello\n> VOICES Arjun=A1", chars) is None
