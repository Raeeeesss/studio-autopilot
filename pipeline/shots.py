"""One JSON file per shot (``jobs/<date>/shots/<id>.json``) so the cloud and the iPad never overwrite each other.

Who writes what:
- the cloud creates shots, sets the plan and generation settings, recovers crashed ``running`` shots, and sends
  QA failures back (``pending`` with a new seed, simpler motion or a new angle);
- the iPad claims ``pending`` shots it owns (``running``), sends heartbeats, and finishes them (``done`` with
  ``result``) or reports a failure (``pending`` again, attempts + 1).

When both sides changed the same file between a pull and a push, ``merge_shot`` (git merge driver, see
``pipeline.shotmerge``) combines them field by field.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pipeline.clock import Clock, iso, parse_iso
from pipeline.jsonio import read_json, write_json

STATUSES = ("pending", "running", "done", "failed", "needs_reangle", "cancelled")
# Higher wins when the two sides set different statuses in a conflict.
_STATUS_RANK = {"cancelled": 5, "done": 4, "running": 3, "needs_reangle": 2, "failed": 1, "pending": 0}
IPAD_FIELDS = ("result", "model_used", "seconds_taken", "running_since", "heartbeat_at", "worker")
LIST_FIELDS = ("seed_history", "qa_notes", "history")
STALE_AFTER = timedelta(minutes=50)
SIMPLE_CAMERA = "fixed camera"
SIMPLE_MOTION_SUFFIX = "subtle natural motion, slow and smooth"


def shots_dir(job_dir: Path) -> Path:
    return job_dir / "shots"


def shot_path(job_dir: Path, shot_id: str) -> Path:
    return shots_dir(job_dir) / f"{shot_id}.json"


def load_shots(job_dir: Path) -> dict[str, dict[str, Any]]:
    folder = shots_dir(job_dir)
    out: dict[str, dict[str, Any]] = {}
    if not folder.is_dir():
        return out
    for file in sorted(folder.glob("*.json")):
        data = read_json(file)
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            out[data["id"]] = data
    return dict(sorted(out.items(), key=lambda item: (item[1].get("order", 0), item[0])))


def save_shot(job_dir: Path, shot: dict[str, Any], clock: Clock) -> None:
    shot["rev"] = int(shot.get("rev", 0)) + 1
    shot["updated_by"] = "cloud"
    shot["updated_at"] = iso(clock.now())
    write_json(shot_path(job_dir, str(shot["id"])), shot)


def new_seed(rng: random.Random | None = None) -> int:
    return (rng or random.SystemRandom()).randrange(1, 2**31 - 1)


def new_shot(job: str, spec: dict[str, Any], order: int, *, kind: str = "clip", seed: int) -> dict[str, Any]:
    return {
        "id": spec["id"],
        "job": job,
        "kind": kind,
        "order": order,
        "owner": "ipad",
        "status": "pending",
        "attempts": 0,
        "qa_fails": 0,
        "seed": seed,
        "seed_history": [],
        "tier": spec.get("tier", "standard"),
        "plan": spec,
        "gen": {},
        "escalation": "normal",
        "depends_on": list(spec.get("depends_on", [])),
        "result": None,
        "model_used": None,
        "seconds_taken": None,
        "running_since": None,
        "heartbeat_at": None,
        "worker": None,
        "qa_notes": [],
        "history": [],
        "rev": 0,
        "updated_by": "cloud",
        "updated_at": None,
    }


def _event(shot: dict[str, Any], clock: Clock, event: str, **details: Any) -> None:
    entry: dict[str, Any] = {"at": iso(clock.now()), "by": "cloud", "event": event}
    entry.update(details)
    shot.setdefault("history", []).append(entry)


def last_alive(shot: dict[str, Any]) -> datetime | None:
    stamps = [shot.get("heartbeat_at"), shot.get("running_since")]
    values = [parse_iso(str(s)) for s in stamps if s]
    return max(values) if values else None


def recover_stale(job_dir: Path, clock: Clock, stale_after: timedelta = STALE_AFTER) -> list[str]:
    """``running`` with no sign of life for 50 min = crashed: back to ``pending`` (same seed, attempts + 1)."""
    recovered: list[str] = []
    now = clock.now()
    for shot in load_shots(job_dir).values():
        if shot.get("status") != "running":
            continue
        alive = last_alive(shot)
        if alive is not None and now - alive < stale_after:
            continue
        shot["status"] = "pending"
        shot["attempts"] = int(shot.get("attempts", 0)) + 1
        shot["running_since"] = None
        shot["heartbeat_at"] = None
        _event(shot, clock, "crash_recovered", last_alive=iso(alive) if alive else None)
        save_shot(job_dir, shot, clock)
        recovered.append(str(shot["id"]))
    return recovered


def simplify_motion(plan: dict[str, Any]) -> dict[str, Any]:
    """Keep only the first motion clause, fixed camera: the 'simpler motion' retry. Still real motion."""
    motion = dict(plan.get("motion", {}))
    first = str(motion.get("prompt", "")).split(",")[0].strip() or "gentle natural movement"
    motion["prompt"] = f"{first}, {SIMPLE_MOTION_SUFFIX}"
    motion["camera"] = SIMPLE_CAMERA
    out = dict(plan)
    out["motion"] = motion
    return out


SEND_BACK_STEPS = ("new_seed", "simpler_motion", "new_angle")


def send_back(
    job_dir: Path,
    shot: dict[str, Any],
    clock: Clock,
    reason: str,
    rng: random.Random | None = None,
    strategy: str | None = None,
) -> str:
    """A QA failure: new seed, then simpler motion, then a new angle (an LLM re-angle task), then repeat.

    ``strategy`` forces one step (the visual QA review names the fix it wants)."""
    fails = int(shot.get("qa_fails", 0)) + 1
    shot["qa_fails"] = fails
    shot.setdefault("qa_notes", []).append({"at": iso(clock.now()), "note": reason[:300]})
    step = SEND_BACK_STEPS.index(strategy) if strategy in SEND_BACK_STEPS else (fails - 1) % 3
    shot["seed_history"] = [*shot.get("seed_history", []), shot.get("seed")]
    shot["seed"] = new_seed(rng)
    shot["result"] = None
    shot.pop("motion_ok", None)
    shot.pop("motion", None)
    shot["owner"] = "ipad" if shot.get("owner") != "modal" else "modal"
    if step == 0:
        strategy = "new_seed"
        shot["status"] = "pending"
    elif step == 1:
        strategy = "simpler_motion"
        shot["plan"] = simplify_motion(shot["plan"])
        shot["escalation"] = "simplified"
        shot["status"] = "pending"
    else:
        strategy = "new_angle"
        shot["status"] = "needs_reangle"
    _event(shot, clock, "qa_send_back", strategy=strategy, reason=reason[:200])
    save_shot(job_dir, shot, clock)
    return strategy


def _changed(base: dict[str, Any], side: dict[str, Any], key: str) -> bool:
    return json.dumps(base.get(key), sort_keys=True) != json.dumps(side.get(key), sort_keys=True)


def _union(*lists: Any) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for items in lists:
        for item in items or []:
            marker = json.dumps(item, sort_keys=True)
            if marker not in seen:
                seen.add(marker)
                out.append(item)
    return out


def merge_shot(base: dict[str, Any], ours: dict[str, Any], theirs: dict[str, Any]) -> dict[str, Any]:
    """Three-way merge of one shot file. Never fails; picks the safe side for every field.

    - a field changed on one side only: that side's value;
    - list fields (history, seeds, QA notes): union, order kept;
    - status changed on both sides: the stronger status wins (done > running > needs_reangle > failed >
      pending), so finished iPad work is never lost to a stale-recovery reset;
    - iPad fields (result, timings) follow the status winner; plan fields follow the cloud side.
    """
    keys = set(base) | set(ours) | set(theirs)
    out: dict[str, Any] = {}
    for key in keys:
        o_changed = _changed(base, ours, key)
        t_changed = _changed(base, theirs, key)
        if key in LIST_FIELDS:
            out[key] = _union(base.get(key), ours.get(key), theirs.get(key))
        elif o_changed and not t_changed:
            out[key] = ours.get(key)
        elif t_changed and not o_changed:
            out[key] = theirs.get(key)
        else:
            out[key] = ours.get(key) if key in ours else theirs.get(key)
    if _changed(base, ours, "status") and _changed(base, theirs, "status"):
        o_rank = _STATUS_RANK.get(str(ours.get("status")), 0)
        t_rank = _STATUS_RANK.get(str(theirs.get("status")), 0)
        winner = ours if o_rank >= t_rank else theirs
        out["status"] = winner.get("status")
        for key in (*IPAD_FIELDS, "attempts"):
            if key in winner:
                out[key] = winner.get(key)
    else:
        for key in IPAD_FIELDS:
            o_changed = _changed(base, ours, key)
            t_changed = _changed(base, theirs, key)
            if o_changed and t_changed:
                ipad_side = ours if ours.get("updated_by") == "ipad" else theirs
                out[key] = ipad_side.get(key)
    if _changed(base, ours, "plan") and _changed(base, theirs, "plan"):
        cloud_side = ours if ours.get("updated_by") == "cloud" else theirs
        out["plan"] = cloud_side.get("plan")
    out["rev"] = max(int(ours.get("rev", 0)), int(theirs.get("rev", 0))) + 1
    out["attempts"] = max(int(ours.get("attempts", 0)), int(theirs.get("attempts", 0)), int(out.get("attempts", 0)))
    return dict(sorted(out.items()))


def summary(shots: dict[str, dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for shot in shots.values():
        status = str(shot.get("status"))
        counts[status] = counts.get(status, 0) + 1
    return counts
