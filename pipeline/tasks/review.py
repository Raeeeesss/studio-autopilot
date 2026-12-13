"""QA visual review (playbook section 9): Claude views the 1 fps contact sheets and the hook sheets."""

from __future__ import annotations

from typing import Any

from pipeline.shots import load_shots
from pipeline.state import Job
from pipeline.tasks.core import Ctx, TaskDef, register, with_task_id

CATEGORIES = [
    "hook_strength",
    "real_motion",
    "anatomy",
    "character_consistency",
    "design_quality",
    "script_picture_match",
    "factual_accuracy",
    "climax_peak",
    "no_watermark_ip",
]
FIXES = ["new_seed", "simpler_motion", "new_angle", "none"]
EDIT_FIXES = ["music_louder", "music_quieter", "captions_higher", "captions_shorter", "drop_shot", "other"]

QA_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["viewed", "scores", "shot_notes", "edit_issues", "summary"],
        "properties": {
            "viewed": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            "scores": {
                "type": "object",
                "required": CATEGORIES,
                "properties": {c: {"type": "integer", "minimum": 0, "maximum": 10} for c in CATEGORIES},
            },
            "shot_notes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["shot_id", "problem", "fix"],
                    "properties": {
                        "shot_id": {"type": "string"},
                        "problem": {"type": "string"},
                        "fix": {"enum": FIXES},
                    },
                },
            },
            "edit_issues": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["fix", "detail"],
                    "properties": {
                        "fix": {"enum": EDIT_FIXES},
                        "detail": {"type": "string"},
                        "shot_id": {"type": "string"},
                    },
                },
            },
            "summary": {"type": "string", "minLength": 10},
        },
    }
)


def _build(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    sheets: list[str] = params.get("sheets", [])
    return {
        "title": "QA visual review (playbook section 9)",
        "read_first": [*sheets, *params.get("reports", [])],
        "instructions": (
            "Open and look at EVERY image listed in read_first (1 fps contact sheets of the Reel and full cuts; "
            "the hook sheets show the first 3 s at full frame rate; each tile is labelled with time and shot id). "
            "Score each category 0-10 honestly: hook strength (motion in frame 1, clear promise, no greeting/"
            "logo), real motion in every shot (no still-looking shot), faces/hands/bodies clean, character "
            "consistency, design quality (composition, colour, readability, brand colours only), script <-> "
            "picture match, factual accuracy vs research, climax/payoff is the visual peak, no watermark/garbage "
            "text/copied IP. Every category must be >= 8 to pass. For each bad shot add a shot_note with the "
            "fix (new_seed, simpler_motion, new_angle); put edit problems in edit_issues with one of "
            "music_louder, music_quieter, captions_higher, captions_shorter, drop_shot (+shot_id) or other. List every sheet you opened in 'viewed'."
        ),
        "context": {"technical": params.get("technical", {}), "min_score": params.get("min_score", 8)},
    }


def _check(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    missing = [s for s in params.get("sheets", []) if s not in out["viewed"]]
    if missing:
        problems.append(f"open and list every contact sheet; not viewed: {missing}")
    known = set(load_shots(job.dir))
    for note in out["shot_notes"]:
        if note["shot_id"] not in known:
            problems.append(f"unknown shot id {note['shot_id']}")
    low = [c for c, v in out["scores"].items() if v < int(params.get("min_score", 8))]
    actionable = [n for n in out["shot_notes"] if n["fix"] != "none"]
    fixable = [e for e in out["edit_issues"] if e["fix"] != "other"]
    if low and not actionable and not fixable:
        problems.append(f"scores below 8 ({low}) need shot_notes with a fix or edit_issues with an automatic fix")
    for issue in out["edit_issues"]:
        if issue["fix"] == "drop_shot" and issue.get("shot_id") not in known:
            problems.append("drop_shot needs a known shot_id")
    return problems


def _apply(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    min_score = int(params.get("min_score", 8))
    passed = (
        all(v >= min_score for v in out["scores"].values())
        and not any(n["fix"] != "none" for n in out["shot_notes"])
        and not any(e["fix"] != "other" for e in out["edit_issues"])
    )
    job.state["qa"]["visual"] = {**out, "passed": passed, "render_id": params.get("render_id")}


register(TaskDef("qa_review", QA_SCHEMA, _build, _check, _apply, creative=True))
