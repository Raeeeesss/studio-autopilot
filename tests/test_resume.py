"""State lives in files only: a run that stops (usage limit, crash) is picked up by a fresh run with new objects."""

from __future__ import annotations

from pathlib import Path

from pipeline.state import load_all
from pipeline.testkit import FakeIPad, FakeLLM, World, make_world


def test_fresh_run_resumes_from_files_and_reaches_approval(tmp_path: Path) -> None:
    first = make_world(tmp_path / "w")
    first.hour()
    first.hour()
    job = load_all(first.paths)[0]
    done_kinds = [h["kind"] for h in job.state["history"] if h.get("event") == "llm_done"]
    assert "script" in done_kinds and "shotlist" in done_kinds
    stage_before = job.stage

    # a brand-new process: new clock object at the same time, new LLM, new iPad, same folder
    clock = first.clock
    second = World(first.root, clock, FakeLLM(clock), FakeIPad(first.root, clock, first.releases), first.releases)
    for _ in range(30):  # the fake iPad makes about one clip per 25-minute run
        second.hour()
        if load_all(second.paths)[0].stage in ("AWAITING_APPROVAL", "PUBLISHING", "DONE", "ANALYTICS", "FINISHED"):
            break
    job = load_all(second.paths)[0]
    assert job.stage in ("PUBLISHING", "DONE", "ANALYTICS", "FINISHED"), (
        stage_before,
        job.stage,
        job.state["errors"][-3:],
    )
    assert "script" not in second.llm.calls and "shotlist" not in second.llm.calls, second.llm.calls
    assert job.state["qa"]["technical"]["passed"]


def test_usage_limit_hours_change_nothing_but_time(tmp_path: Path) -> None:
    world = make_world(tmp_path / "w")
    world.hour()
    before = load_all(world.paths)[0].state["history"][-1]
    for _ in range(3):
        world.hour(llm_available=False)
    job = load_all(world.paths)[0]
    assert all(h.get("event") != "llm_done" for h in job.state["history"][job.state["history"].index(before) + 1 :])
    world.hour()
    assert any(h.get("event") == "llm_done" for h in load_all(world.paths)[0].state["history"][-20:])
