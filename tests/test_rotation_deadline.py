"""Rotation rules, job-day clock, and the deadline ladder (which can never produce a still or a zoom)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from pipeline import deadline, rotation
from pipeline.clock import IST, creation_job_date, deadline_for, iso
from pipeline.testkit import FAKE_CAPS, REPO

SETTINGS = {
    "rotation": {
        "weekly_rhythm": {
            "mon": ["skill"],
            "tue": ["product"],
            "wed": ["story"],
            "thu": ["skill"],
            "fri": ["brand", "product"],
            "sat": ["story"],
            "sun": ["skill"],
        },
        "product_order": ["product_crm", "product_app", "product_website"],
        "product_gap_days": 7,
        "active_series": "onnara-lakshathinte-swapnam",
    }
}


def test_never_the_same_type_two_days_running() -> None:
    day = date(2026, 12, 14)  # Monday: rhythm says skill
    history = [rotation.PastJob(day - timedelta(days=1), "skill")]
    got = rotation.pick(day, history, SETTINGS, [], (True, ""))
    assert got.type != "skill"
    assert any("yesterday" in r for r in got.reasons)


def test_product_line_at_most_once_in_seven_days() -> None:
    day = date(2026, 12, 15)  # Tuesday: product
    history = [
        rotation.PastJob(day - timedelta(days=3), "product", "product_crm"),
        rotation.PastJob(day - timedelta(days=1), "skill"),
    ]
    got = rotation.pick(day, history, SETTINGS, [], (True, ""))
    assert got.type == "product" and got.product == "product_app"
    # "yesterday" means the previous video: a product right before is never followed by another product
    again = rotation.pick(day, history[:1], SETTINGS, [], (True, ""))
    assert again.type != "product"


def test_story_skipped_when_series_not_ready() -> None:
    day = date(2026, 12, 16)  # Wednesday: story
    got = rotation.pick(day, [], SETTINGS, [], (False, "refs missing"))
    assert got.type != "story"
    assert any("refs missing" in r for r in got.reasons)


def test_pinned_queue_topic_wins_for_its_day() -> None:
    day = date(2026, 12, 15)
    queue = [{"type": "brand", "topic": "our studio", "date": "2026-12-15"}]
    got = rotation.pick(day, [], SETTINGS, queue, (True, ""))
    assert got.type == "brand" and got.topic and got.topic["topic"] == "our studio"


def test_job_day_runs_2200_to_2200_ist_and_new_job_after_2130() -> None:
    assert creation_job_date(datetime(2026, 12, 14, 21, 29, tzinfo=IST)) == date(2026, 12, 14)
    assert creation_job_date(datetime(2026, 12, 14, 21, 31, tzinfo=IST)) == date(2026, 12, 15)
    assert deadline_for(date(2026, 12, 15)) == datetime(2026, 12, 15, 22, 0, tzinfo=IST)


def _inp(now: datetime, *, seen_h: float | None, open_shots: int, modal: bool = False) -> deadline.LadderInput:
    shots = {
        f"s{i}": {
            "id": f"s{i}",
            "status": "pending",
            "tier": "standard",
            "kind": "clip",
            "owner": "ipad",
            "plan": {"gen_frames": 89, "keyframe": {"mode": "txt2img"}},
        }
        for i in range(open_shots)
    }
    return deadline.LadderInput(
        now=now,
        deadline=deadline_for(date(2026, 12, 15)),
        shots=shots,
        caps=FAKE_CAPS,
        ipad_last_seen=None if seen_h is None else now - timedelta(hours=seen_h),
        ipad_status="ok",
        settings={"behind_margin_h": 6, "modal_margin_h": 4, "ipad_unreachable_h": 3},
        modal_ready=modal,
    )


def test_ladder_levels() -> None:
    early = datetime(2026, 12, 14, 23, 0, tzinfo=IST)
    assert deadline.decide(_inp(early, seen_h=0.5, open_shots=3)).level == 1
    assert deadline.decide(_inp(early, seen_h=0.5, open_shots=0)).actions == ["normal"]
    behind = deadline.decide(_inp(datetime(2026, 12, 15, 13, 0, tzinfo=IST), seen_h=0.5, open_shots=6))
    assert behind.level == 2 and "speed_up_standard" in behind.actions and "replan_fewer_longer" in behind.actions
    gone = deadline.decide(_inp(early, seen_h=5, open_shots=3))
    assert gone.level == 4 and gone.actions == ["wait_for_ipad"]
    late = deadline.decide(_inp(datetime(2026, 12, 15, 19, 0, tzinfo=IST), seen_h=8, open_shots=6))
    assert late.level == 4 and "late_email" in late.actions
    assert iso(late.predicted_finish) > iso(deadline_for(date(2026, 12, 15)))


def test_modal_level_only_when_credit_confirmed() -> None:
    now = datetime(2026, 12, 14, 23, 0, tzinfo=IST)
    assert deadline.decide(_inp(now, seen_h=5, open_shots=3, modal=False)).level == 4
    assert deadline.decide(_inp(now, seen_h=5, open_shots=3, modal=True)).actions == ["modal_fallback"]


def test_ladder_never_makes_ken_burns_zoom_or_stills() -> None:
    for action in deadline.ACTIONS:
        assert not re.search(r"zoom|ken|burns|still|slide|freeze|pan_image", action)
    now = datetime(2026, 12, 15, 20, 0, tzinfo=IST)
    for seen in (None, 0.5, 2, 9):
        for count in (0, 1, 6):
            for modal in (False, True):
                assert (
                    set(deadline.decide(_inp(now, seen_h=seen, open_shots=count, modal=modal)).actions)
                    <= deadline.ACTIONS
                )


def test_no_zoompan_or_ken_burns_anywhere_in_code() -> None:
    pattern = re.compile(r"zoompan|kenburns|ken_burns|ken-burns", re.I)
    offenders = []
    for folder in ("pipeline", "ipad", "scripts"):
        for file in (REPO / folder).rglob("*"):
            if file.suffix in (".py", ".js", ".sh") and pattern.search(file.read_text(encoding="utf-8")):
                offenders.append(str(file.relative_to(REPO)))
    assert offenders == []
