from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from pipeline.clock import IST, FakeClock
from pipeline.state import Job, new_state
from pipeline.testkit import World, make_world

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def world(tmp_path: Path) -> World:
    return make_world(tmp_path / "w")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 12, 15, 10, 0, tzinfo=IST))


@pytest.fixture
def job(world: World) -> Job:
    j = Job(world.paths, "2026-12-15", new_state(date(2026, 12, 15), world.clock.now()))
    j.save()
    return j
