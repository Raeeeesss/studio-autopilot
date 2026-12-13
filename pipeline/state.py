"""Job state: ``jobs/<YYYY-MM-DD>/state.json`` (cloud-owned) and the job queue.

Stages: QUEUED -> PLAYBOOK -> TYPE_PICK -> RESEARCH -> SCRIPT -> SHOTLIST -> REFS -> WAIT_IPAD -> VOICE -> EDIT
-> QA -> AWAITING_APPROVAL -> PUBLISHING -> DONE -> ANALYTICS -> FINISHED (or REJECTED).

Only one job is in production (QUEUED excluded, before AWAITING_APPROVAL) at a time, so the iPad never gets two
active jobs. A job counts as delivered once it reaches AWAITING_APPROVAL; then the next queued job starts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pipeline.clock import Clock, creation_job_date, deadline_for, iso, parse_date, window_start
from pipeline.config import Paths
from pipeline.jsonio import read_json, write_json

STAGES: tuple[str, ...] = (
    "QUEUED",
    "PLAYBOOK",
    "TYPE_PICK",
    "RESEARCH",
    "SCRIPT",
    "SHOTLIST",
    "REFS",
    "WAIT_IPAD",
    "VOICE",
    "EDIT",
    "QA",
    "AWAITING_APPROVAL",
    "PUBLISHING",
    "DONE",
    "ANALYTICS",
    "FINISHED",
    "REJECTED",
)
PRODUCTION: frozenset[str] = frozenset(STAGES[1 : STAGES.index("AWAITING_APPROVAL")])
DELIVERED: frozenset[str] = frozenset(STAGES[STAGES.index("AWAITING_APPROVAL") :])
TERMINAL: frozenset[str] = frozenset({"FINISHED", "REJECTED"})
HISTORY_LIMIT = 400


def new_state(job_date: date, now: datetime) -> dict[str, Any]:
    return {
        "job": job_date.isoformat(),
        "created_at": iso(now),
        "window_start": iso(window_start(job_date)),
        "deadline": iso(deadline_for(job_date)),
        "stage": "QUEUED",
        "type": None,
        "product": None,
        "topic": None,
        "series": None,
        "episode": None,
        "language": "en",
        "playbook_read": None,
        "checklist": {},
        "llm": {"pending": None, "done": []},
        "ladder": {"level": 1, "log": []},
        "late": {"emailed_at": None, "eta": None, "reason": None, "pending_email": None, "missed": 0},
        "voice": {},
        "edit": {},
        "qa": {"rounds": 0, "history": []},
        "approval": {},
        "publish": {},
        "analytics": {},
        "blocked": None,
        "errors": [],
        "history": [],
    }


@dataclass
class Job:
    paths: Paths
    date: str
    state: dict[str, Any]

    @property
    def dir(self) -> Path:
        return self.paths.job_dir(self.date)

    @property
    def state_path(self) -> Path:
        return self.dir / "state.json"

    @property
    def stage(self) -> str:
        return str(self.state["stage"])

    @property
    def deadline(self) -> datetime:
        return deadline_for(parse_date(self.date))

    def save(self) -> None:
        if len(self.state["history"]) > HISTORY_LIMIT:
            self.state["history"] = self.state["history"][-HISTORY_LIMIT:]
        write_json(self.state_path, self.state)

    def log(self, clock: Clock, event: str, **details: Any) -> None:
        entry: dict[str, Any] = {"at": iso(clock.now()), "event": event}
        entry.update(details)
        self.state["history"].append(entry)

    def error(self, clock: Clock, message: str) -> None:
        errors: list[dict[str, Any]] = self.state["errors"]
        errors.append({"at": iso(clock.now()), "message": message[:500]})
        del errors[:-50]

    def set_stage(self, clock: Clock, stage: str, reason: str = "") -> None:
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage}")
        previous = self.stage
        if previous == stage:
            return
        self.state["stage"] = stage
        self.log(clock, "stage", previous=previous, stage=stage, reason=reason)

    def checklist_ticked(self, key: str) -> bool:
        return bool(self.state["checklist"].get(key, {}).get("ticked"))

    def tick(self, clock: Clock, key: str, text: str, evidence: str) -> None:
        self.state["checklist"][key] = {
            "ticked": True,
            "text": text,
            "evidence": evidence[:300],
            "at": iso(clock.now()),
        }

    def untick(self, key: str) -> None:
        self.state["checklist"].pop(key, None)


def load_job(paths: Paths, job_date: str) -> Job:
    data = read_json(paths.job_dir(job_date) / "state.json")
    return Job(paths, job_date, data)


def list_jobs(paths: Paths) -> list[str]:
    if not paths.jobs.is_dir():
        return []
    out: list[str] = []
    for child in paths.jobs.iterdir():
        if child.is_dir() and (child / "state.json").is_file():
            try:
                parse_date(child.name)
            except ValueError:
                continue
            out.append(child.name)
    return sorted(out)


def load_all(paths: Paths) -> list[Job]:
    return [load_job(paths, name) for name in list_jobs(paths)]


def production_job(jobs: list[Job]) -> Job | None:
    for job in jobs:
        if job.stage in PRODUCTION:
            return job
    return None


def ensure_jobs(paths: Paths, clock: Clock, *, create: bool = True) -> list[str]:
    """Create today's/tomorrow's job when due and start the oldest queued job when nothing is in production.

    ``create=False`` (topics.json ``pause_new_jobs``) creates no new job; jobs already made still finish.
    Returns human-readable events. Missed days (no cloud run for a whole job day) are not back-filled.
    """
    events: list[str] = []
    now = clock.now()
    target = creation_job_date(now)
    existing = list_jobs(paths)
    latest = parse_date(existing[-1]) if existing else None
    if create and (latest is None or target > latest):
        job = Job(paths, target.isoformat(), new_state(target, now))
        job.log(clock, "created")
        job.save()
        events.append(f"created job {job.date}")
    jobs = load_all(paths)
    if production_job(jobs) is None:
        for job in jobs:
            if job.stage == "QUEUED":
                job.set_stage(clock, "PLAYBOOK", "started: no other job in production")
                job.save()
                events.append(f"started job {job.date}")
                break
    return events


def previous_jobs(jobs: list[Job], job_date: str) -> list[Job]:
    """Jobs before ``job_date`` that got a type, newest first."""
    return [job for job in reversed(jobs) if job.date < job_date and job.state.get("type")]
