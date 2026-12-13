"""One file per shot: three-way merge (and the git merge driver), stale recovery, QA send-back steps."""

from __future__ import annotations

import copy
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from pipeline import shotmerge
from pipeline import shots as shotlib
from pipeline.clock import IST, FakeClock, iso


def base_shot() -> dict:
    spec = {
        "id": "s01",
        "tier": "standard",
        "gen_frames": 81,
        "keyframe": {"mode": "txt2img", "prompt": "a desk"},
        "motion": {"prompt": "steam rises", "camera": "slow pan"},
        "negative_prompt": "blurry",
    }
    return shotlib.new_shot("2026-12-15", spec, 1, seed=11)


def test_ipad_done_beats_cloud_stale_reset() -> None:
    base = base_shot()
    base["status"] = "running"
    ours = copy.deepcopy(base)  # cloud: thought it crashed
    ours.update({"status": "pending", "attempts": 1, "updated_by": "cloud"})
    theirs = copy.deepcopy(base)  # iPad: finished meanwhile
    theirs.update({"status": "done", "result": {"seed": 11, "clip": {"asset_id": 5}}, "updated_by": "ipad"})
    merged = shotlib.merge_shot(base, ours, theirs)
    assert merged["status"] == "done"
    assert merged["result"]["clip"]["asset_id"] == 5


def test_history_lists_are_unioned_and_plan_follows_cloud() -> None:
    base = base_shot()
    ours = copy.deepcopy(base)
    ours["history"].append({"at": "a", "by": "cloud", "event": "qa_send_back"})
    ours["plan"]["motion"]["camera"] = "fixed camera"
    ours["updated_by"] = "cloud"
    theirs = copy.deepcopy(base)
    theirs["history"].append({"at": "b", "by": "ipad", "event": "failed"})
    theirs["plan"]["motion"]["prompt"] = "ipad should never change this"
    theirs["updated_by"] = "ipad"
    merged = shotlib.merge_shot(base, ours, theirs)
    events = [h["event"] for h in merged["history"]]
    assert events == ["qa_send_back", "failed"]
    assert merged["plan"]["motion"]["camera"] == "fixed camera"
    assert merged["rev"] > max(ours["rev"], theirs["rev"])


def test_merge_driver_writes_ours_and_rejects_bad_json(tmp_path: Path) -> None:
    base = base_shot()
    ours = copy.deepcopy(base)
    ours["status"] = "running"
    theirs = copy.deepcopy(base)
    theirs["qa_notes"] = [{"note": "x"}]
    files = []
    for name, data in (("base", base), ("ours", ours), ("theirs", theirs)):
        f = tmp_path / f"{name}.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        files.append(str(f))
    assert shotmerge.main(files) == 0
    merged = json.loads(Path(files[1]).read_text(encoding="utf-8"))
    assert merged["status"] == "running" and merged["qa_notes"] == [{"note": "x"}]
    Path(files[2]).write_text("{not json", encoding="utf-8")
    assert shotmerge.main(files) == 1


def test_running_shot_without_heartbeat_for_50_minutes_goes_back_to_pending(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 15, 1, 0, tzinfo=IST))
    shot = base_shot()
    shot.update({"status": "running", "running_since": iso(clock.now()), "heartbeat_at": iso(clock.now())})
    shotlib.save_shot(tmp_path, shot, clock)
    clock.advance(49 * 60)
    assert shotlib.recover_stale(tmp_path, clock) == []
    clock.advance(2 * 60)
    assert shotlib.recover_stale(tmp_path, clock) == ["s01"]
    again = shotlib.load_shots(tmp_path)["s01"]
    assert again["status"] == "pending" and again["attempts"] == 1
    assert again["history"][-1]["event"] == "crash_recovered"


def test_send_back_steps_new_seed_then_simpler_motion_then_new_angle(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 15, 1, 0, tzinfo=IST))
    shot = base_shot()
    shot["status"] = "done"
    shotlib.save_shot(tmp_path, shot, clock)
    rng = random.Random(3)
    steps = []
    for _ in range(3):
        current = shotlib.load_shots(tmp_path)["s01"]
        steps.append(shotlib.send_back(tmp_path, current, clock, "frozen", rng))
        clock.advance(60)
    assert steps == ["new_seed", "simpler_motion", "new_angle"]
    final = shotlib.load_shots(tmp_path)["s01"]
    assert final["seed"] != 11
    assert final["plan"]["motion"]["camera"] == shotlib.SIMPLE_CAMERA
    assert final["status"] in ("pending", "needs_reangle")


def test_forced_strategy_from_visual_review(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2026, 12, 15, 1, 0, tzinfo=IST))
    shot = base_shot()
    shot["status"] = "done"
    shotlib.save_shot(tmp_path, shot, clock)
    got = shotlib.send_back(
        tmp_path, shotlib.load_shots(tmp_path)["s01"], clock, "smeared", random.Random(1), strategy="new_angle"
    )
    assert got == "new_angle"
    assert shotlib.load_shots(tmp_path)["s01"]["status"] == "needs_reangle"


def test_stale_after_is_50_minutes() -> None:
    assert timedelta(minutes=50) == shotlib.STALE_AFTER
