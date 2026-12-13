"""Publishing (after APPROVE + SHA match) and analytics (48 h and 7 days after posting)."""

from __future__ import annotations

from typing import Any

from pipeline import analytics
from pipeline.clock import iso
from pipeline.state import Job
from pipeline.tasks.core import Ctx, TaskDef, register, with_task_id

PLATFORMS = ["instagram", "facebook", "threads", "youtube", "linkedin"]
TOOLS = ["metricool", "windsor", "buffer", "manual"]

PUBLISH_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["posts"],
        "properties": {
            "posts": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "required": ["platform", "tool", "cut", "status"],
                    "properties": {
                        "platform": {"enum": PLATFORMS},
                        "tool": {"enum": TOOLS},
                        "cut": {"enum": ["reel", "full"]},
                        "status": {"enum": ["posted", "scheduled", "failed", "needs_manual_upload"]},
                        "post_id": {"type": "string"},
                        "url": {"type": "string"},
                        "error": {"type": "string"},
                    },
                },
            },
            "notes": {"type": "string"},
        },
    }
)


def _build_publish(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    plan = params["plan"]
    lines = [
        f"- {p['platform']}: {p['cut']} cut via {p['tool']} — video {p['media_url']} (SHA-256 {p['sha256']}), "
        f"thumbnail {p['thumbnail_url']}"
        for p in plan
    ]
    return {
        "title": f"Publish the APPROVED video for {job.date}",
        "instructions": (
            "The owner APPROVED this exact video (SHA-256 verified by the pipeline just now). Post it with the "
            "connected tools on their FREE plans only (never upgrade, never pay, never add a card). For each "
            "line below, create the post with the given video URL, the custom thumbnail, and this caption "
            f"(YouTube title: {params['title']!r}). Post at {params['when']} (or now if that time has passed). "
            "Turn on the platform's AI-generated / altered content label where the tool offers it. If a tool "
            "cannot take the file or the platform, do NOT try other tricks: report status "
            "needs_manual_upload with the reason.\n" + "\n".join(lines) + f"\n\nCAPTION:\n{params['caption']}"
        ),
        "context": {"plan": plan},
    }


def _check_publish(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    wanted = {(p["platform"], p["cut"]) for p in params["plan"]}
    got = {(p["platform"], p["cut"]) for p in out["posts"]}
    missing = sorted(wanted - got)
    return [f"report every planned post; missing {missing}"] if missing else []


def _apply_publish(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    pub = job.state["publish"]
    pub["posts"] = out["posts"]
    pub["reported_at"] = iso(ctx.clock.now())
    if any(p["status"] in ("posted", "scheduled") for p in out["posts"]):
        pub["posted_at"] = iso(ctx.clock.now())
    pub["manual"] = [p for p in out["posts"] if p["status"] in ("needs_manual_upload", "failed")]


register(TaskDef("publish", PUBLISH_SCHEMA, _build_publish, _check_publish, _apply_publish))


METRIC = {
    "type": "object",
    "required": ["platform", "views", "hold_3s_pct", "hold_30s_pct", "avg_pct_viewed", "drop_points"],
    "properties": {
        "platform": {"enum": PLATFORMS},
        "views": {"type": ["integer", "null"], "minimum": 0},
        "hold_3s_pct": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
        "hold_30s_pct": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
        "avg_pct_viewed": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
        "drop_points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["t_s", "on_screen"],
                "properties": {
                    "t_s": {"type": "number"},
                    "pct_drop": {"type": "number"},
                    "on_screen": {"type": "string"},
                },
            },
        },
    },
}
ANALYTICS_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["checkpoint", "metrics", "findings", "rule_change"],
        "properties": {
            "checkpoint": {"enum": ["48h", "7d"]},
            "metrics": {"type": "array", "items": METRIC},
            "findings": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 10}},
            "rule_change": {
                "type": "object",
                "required": ["rule", "supersedes"],
                "properties": {
                    "rule": {"type": "string", "minLength": 10},
                    "supersedes": {"type": "array", "items": {"type": "string", "pattern": "^L[0-9]+$"}},
                },
            },
            "notes": {"type": "string"},
        },
    }
)


def _build_analytics(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": f"Analytics {params['checkpoint']} for {job.date}",
        "read_first": ["playbook/learnings.md", ctx.rel(job.dir / "script.json")],
        "instructions": (
            "Use the connected analytics connectors (Metricool and/or Windsor.ai; read-only) to pull, for each "
            f"post listed, views, 3-second hold %, 30-second hold %, average % viewed and the main drop points "
            "(time + what was on screen then, from script.json). Use null for numbers the platform does not "
            "give. Then write concrete findings (which hook archetype, pace and type worked, where viewers "
            "dropped and why) and ONE concrete rule change for next videos. If the new rule replaces older "
            "learnings rules, list their ids (L1, L2...) in supersedes. Never post or change anything."
            f"\nPosts: {params['posts']}"
        ),
        "context": params,
    }


def _check_analytics(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    if out["checkpoint"] != params["checkpoint"]:
        return [f"checkpoint must be {params['checkpoint']}"]
    known = set(analytics.rule_ids(ctx.paths))
    unknown = [r for r in out["rule_change"]["supersedes"] if r not in known]
    return [f"supersedes unknown learnings rules {unknown}"] if unknown else []


def _apply_analytics(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    analytics.record(ctx.paths, job.date, job.state, out, iso(ctx.clock.now()))
    job.state["analytics"][out["checkpoint"]] = {"at": iso(ctx.clock.now()), "metrics": out["metrics"]}


register(TaskDef("analytics", ANALYTICS_SCHEMA, _build_analytics, _check_analytics, _apply_analytics))
