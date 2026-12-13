"""Time: an injectable clock (the simulator uses a fake one) and the IST job-day rules.

Job day = 22:00 IST to the next 22:00 IST. The job for date D runs from (D-1) 22:00 IST to D 22:00 IST, which
is its deadline. A new job is created at the first cloud run after 21:30 IST (for the next date).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Protocol

IST = timezone(timedelta(hours=5, minutes=30), "IST")
DEADLINE_TIME = time(22, 0)
CREATE_AFTER = time(21, 30)


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FakeClock:
    """A clock the tests and the simulator move by hand."""

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("FakeClock needs an aware datetime")
        self._now = start.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)

    def set(self, when: datetime) -> None:
        self._now = when.astimezone(UTC)


def iso(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_iso(text: str) -> datetime:
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def to_ist(when: datetime) -> datetime:
    return when.astimezone(IST)


def creation_job_date(now: datetime) -> date:
    """The job date a run at ``now`` should make sure exists (tomorrow's job from 21:30 IST)."""
    local = to_ist(now)
    if local.time() >= CREATE_AFTER:
        return local.date() + timedelta(days=1)
    return local.date()


def deadline_for(job_date: date) -> datetime:
    return datetime.combine(job_date, DEADLINE_TIME, tzinfo=IST).astimezone(UTC)


def window_start(job_date: date) -> datetime:
    return deadline_for(job_date) - timedelta(days=1)


def parse_date(text: str) -> date:
    return date.fromisoformat(text)


def hours_between(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 3600.0
