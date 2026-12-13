"""The deadline ladder. Real animation is never compromised: no level may produce a still, a zoom or a slideshow.

1. normal: hero shots on Wan 2.2 A14B, the rest on TI2V-5B;
2. behind schedule (predicted finish > deadline - 6 h): remaining standard shots move to the fastest real-motion
   setup the probe found (speed LoRA, fewer steps, 49 frames) and the script is re-planned to fewer, longer
   shots (an LLM task); hero shots keep quality;
3. iPad unreachable > 3 h, or still behind at deadline - 4 h: Modal free credit for the remaining clips, only
   when the owner confirmed remaining credit and a Modal runner exists;
4. still impossible: keep working past the deadline and email "Video will be late: <reason>, ETA". Never fake.

Every decision is logged in ``state.ladder.log`` and shown in the approval email.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pipeline import capabilities
from pipeline.clock import hours_between, iso

# The only actions the ladder can take. None of them makes a still or zoom clip; tests check this.
ACTIONS = frozenset(
    {"normal", "speed_up_standard", "replan_fewer_longer", "modal_fallback", "late_email", "wait_for_ipad"}
)
OPEN_STATUSES = ("pending", "running", "needs_reangle", "failed")


@dataclass
class LadderInput:
    now: datetime
    deadline: datetime
    shots: dict[str, dict[str, Any]]
    caps: dict[str, Any]
    ipad_last_seen: datetime | None
    ipad_status: str
    settings: dict[str, Any]
    modal_ready: bool = False


@dataclass
class Decision:
    level: int
    actions: list[str]
    reason: str
    predicted_finish: datetime
    unreachable_h: float | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def as_log(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "actions": self.actions,
            "reason": self.reason,
            "predicted_finish": iso(self.predicted_finish),
            "unreachable_h": None if self.unreachable_h is None else round(self.unreachable_h, 2),
        }


def remaining_seconds(shots: dict[str, dict[str, Any]], caps: dict[str, Any]) -> float:
    total = 0.0
    for shot in shots.values():
        if shot.get("status") not in OPEN_STATUSES or shot.get("owner") not in ("ipad", None):
            continue
        plan = shot.get("plan", {})
        if shot.get("kind") == "ref":
            total += capabilities.KEYFRAME_SECONDS["txt2img"] + capabilities.UPLOAD_OVERHEAD_S
            continue
        tier = "fast" if shot.get("escalation") == "speed" else str(shot.get("tier", "standard"))
        frames = int(shot.get("gen", {}).get("params", {}).get("num_frames") or plan.get("gen_frames") or 81)
        seconds = frames * capabilities.seconds_per_frame(caps, tier)
        mode = str(plan.get("keyframe", {}).get("mode", "txt2img"))
        has_keyframe = bool((shot.get("result") or {}).get("keyframe"))
        if not has_keyframe:
            seconds += capabilities.KEYFRAME_SECONDS.get(mode, 120.0)
        if shot.get("status") == "running":
            seconds *= 0.5
        total += seconds + capabilities.UPLOAD_OVERHEAD_S
    return total


def predict_finish(inp: LadderInput) -> datetime:
    """Earliest honest finish: the iPad works ~25 minutes per hourly run, so its compute time is stretched by
    that share (ipad_work_fraction), plus the cloud's voice/edit/QA time."""
    cloud_h = float(inp.settings.get("cloud_finish_h", 1.5))
    share = min(1.0, max(0.05, float(inp.settings.get("ipad_work_fraction", 25 / 60))))
    wall = remaining_seconds(inp.shots, inp.caps) / share
    return inp.now + timedelta(seconds=wall) + timedelta(hours=cloud_h)


def decide(inp: LadderInput) -> Decision:
    cfg = inp.settings
    behind_margin = timedelta(hours=float(cfg.get("behind_margin_h", 6)))
    modal_margin = timedelta(hours=float(cfg.get("modal_margin_h", 4)))
    unreachable_limit = float(cfg.get("ipad_unreachable_h", 3))
    finish = predict_finish(inp)
    # ipad_last_seen = the last time the worker reached Draw Things (a 'drawthings_down' report does not count).
    unreachable = None if inp.ipad_last_seen is None else hours_between(inp.ipad_last_seen, inp.now)
    open_shots = [s for s in inp.shots.values() if s.get("status") in OPEN_STATUSES]
    if not open_shots:
        return Decision(1, ["normal"], "all clips are in", finish, unreachable)

    behind = finish > inp.deadline - behind_margin
    long_gone = unreachable is None or unreachable > unreachable_limit
    late_now = inp.now >= inp.deadline - modal_margin and finish > inp.deadline

    if long_gone or late_now:
        if inp.modal_ready:
            return Decision(3, ["modal_fallback"], _why(unreachable, late_now, inp.ipad_status), finish, unreachable)
        actions = ["wait_for_ipad"]
        # finish already assumes the iPad starts again now, so it is the earliest honest ETA.
        if finish > inp.deadline or (long_gone and inp.now >= inp.deadline - modal_margin):
            actions.append("late_email")
        reason = _why(unreachable, late_now, inp.ipad_status) + "; Modal fallback unavailable (credit not confirmed)"
        return Decision(4, actions, reason, finish, unreachable)
    if behind:
        actions = ["speed_up_standard"]
        pending_standard = [
            s
            for s in open_shots
            if s.get("tier") == "standard" and s.get("status") == "pending" and s.get("kind") != "ref"
        ]
        if len(pending_standard) >= 4:
            actions.append("replan_fewer_longer")
        return Decision(
            2, actions, f"predicted finish {iso(finish)} is after deadline - {behind_margin}", finish, unreachable
        )
    return Decision(1, ["normal"], "on schedule", finish, unreachable)


def _why(unreachable: float | None, late_now: bool, status: str = "") -> str:
    parts: list[str] = []
    if unreachable is None:
        parts.append("the iPad has never reported in")
    elif unreachable > 0:
        parts.append(f"iPad/Draw Things not working for {unreachable:.1f} h")
    if status == "drawthings_down":
        parts.append("Draw Things API server is down")
    if late_now:
        parts.append("still behind 4 h before the deadline")
    return ", ".join(parts) or "behind schedule"
