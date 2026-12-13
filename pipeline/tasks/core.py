"""LLM task plumbing: the pipeline describes a task, the Claude session does it and writes JSON, ``--validate``
checks it (schema + domain rules) and applies it to the job state.

A job has at most one pending LLM task (``state.llm.pending``). Task output files live in
``jobs/<date>/llm/<kind>.json`` and must echo the ``task_id``.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline import schema as jsonschema
from pipeline.brand import Brand
from pipeline.clock import Clock, iso
from pipeline.config import Paths, Settings
from pipeline.state import Job

COMMON_RULES = [
    "Follow VIDEO_PLAYBOOK.md and ROCDUERT_CONTEXT.md (ROCDUERT_CONTEXT.md wins where they differ).",
    "Never invent facts, statistics, prices, client results, testimonials or product names.",
    "Real animation only: never plan stills with zoom/pan, slideshows or frozen frames.",
    "No real people, copyrighted characters, logos or watermarks.",
    "Never post, schedule or publish anything unless this task explicitly says to, and never pay for anything.",
    "Never put tokens or secrets into any file, email or message.",
    "Write only the JSON file named in write_output_to, then run the then_run command. Fix and re-run until it "
    "prints OK. Do not ask questions; if truly blocked, record the problem in the JSON's notes field when the "
    "schema has one, or stop and let the next hourly run retry.",
]


@dataclass
class Ctx:
    paths: Paths
    settings: Settings
    clock: Clock
    session: str
    caps: dict[str, Any] = field(default_factory=dict)
    github: Any = None
    _brand: Brand | None = None

    @property
    def brand(self) -> Brand:
        if self._brand is None:
            self._brand = Brand.load(self.paths)
        return self._brand

    def rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.paths.root.resolve()).as_posix()


Build = Callable[[Ctx, Job, dict[str, Any]], dict[str, Any]]
Check = Callable[[Ctx, Job, dict[str, Any], dict[str, Any]], list[str]]
Apply = Callable[[Ctx, Job, dict[str, Any], dict[str, Any]], None]


@dataclass(frozen=True)
class TaskDef:
    kind: str
    schema: dict[str, Any]
    build: Build
    check: Check
    apply: Apply
    creative: bool = False  # needs the playbook to have been read in this session


REGISTRY: dict[str, TaskDef] = {}


def register(defn: TaskDef) -> TaskDef:
    REGISTRY[defn.kind] = defn
    return defn


def with_task_id(schema: dict[str, Any]) -> dict[str, Any]:
    out = dict(schema)
    out["properties"] = {"task_id": {"type": "string", "minLength": 3}, **schema.get("properties", {})}
    out["required"] = ["task_id", *[r for r in schema.get("required", []) if r != "task_id"]]
    return out


def output_path(job: Job, kind: str) -> Path:
    return job.dir / "llm" / f"{kind}.json"


def pending(job: Job) -> dict[str, Any] | None:
    record = job.state["llm"].get("pending")
    return record if isinstance(record, dict) else None


def issue(ctx: Ctx, job: Job, kind: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Make ``kind`` the job's pending task (kept as is if the same task is already pending)."""
    if kind not in REGISTRY:
        raise KeyError(f"unknown LLM task {kind}")
    params = params or {}
    current = pending(job)
    if current and current.get("kind") == kind and current.get("params") == params:
        return current
    record = {
        "id": f"{job.date}-{kind}-{secrets.token_hex(3)}",
        "kind": kind,
        "params": params,
        "issued_at": iso(ctx.clock.now()),
        "attempts": 0,
        "output": ctx.rel(output_path(job, kind)),
    }
    job.state["llm"]["pending"] = record
    job.log(ctx.clock, "llm_task", kind=kind, id=record["id"])
    return record


def describe(ctx: Ctx, job: Job, record: dict[str, Any]) -> dict[str, Any]:
    defn = REGISTRY[record["kind"]]
    body = defn.build(ctx, job, record.get("params", {}))
    return {
        "task_id": record["id"],
        "job": job.date,
        "kind": record["kind"],
        "title": body["title"],
        "read_first": body.get("read_first", []),
        "instructions": body["instructions"],
        "context": body.get("context", {}),
        "output_schema": defn.schema,
        "write_output_to": record["output"],
        "then_run": f"python -m pipeline.run --validate {record['output']}",
        "rules": COMMON_RULES,
    }


def validate(ctx: Ctx, job: Job, output: Any) -> list[str]:
    record = pending(job)
    if record is None:
        return [f"job {job.date} has no pending LLM task"]
    if not isinstance(output, dict):
        return ["the output must be a JSON object"]
    if output.get("task_id") != record["id"]:
        return [f"task_id must be {record['id']} (the task may have changed: run --next-llm-task again)"]
    defn = REGISTRY[record["kind"]]
    problems = jsonschema.validate(output, defn.schema)
    if not problems:
        problems = defn.check(ctx, job, output, record.get("params", {}))
    record["attempts"] = int(record.get("attempts", 0)) + 1
    if problems:
        record["last_problems"] = problems[:25]
        return problems
    job.state["llm"]["pending"] = None
    done: list[dict[str, Any]] = job.state["llm"].setdefault("done", [])
    done.append({"id": record["id"], "kind": record["kind"], "at": iso(ctx.clock.now())})
    del done[:-100]
    defn.apply(ctx, job, output, record.get("params", {}))
    job.log(ctx.clock, "llm_done", kind=record["kind"], id=record["id"])
    return []


def now_iso(clock: Clock) -> str:
    return iso(clock.now())
