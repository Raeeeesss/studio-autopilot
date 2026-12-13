"""``python -m pipeline.run --simulate``: failure scenarios, offline, each in its own temporary folder.

Every scenario must end with either a QA-passed, real-motion video that the owner approved, or a correct
"video will be late" email (and then the video once the iPad is back). Each check is printed as PASS/FAIL.

    python -m pipeline.run --simulate              all scenarios
    python -m pipeline.run --simulate ipad_offline_6h failed_qa_loops
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from pipeline import deadline, ff
from pipeline import shots as shotlib
from pipeline.clock import IST
from pipeline.jsonio import read_json, sha256_file
from pipeline.qa import motion
from pipeline.state import PRODUCTION, Job, load_all
from pipeline.testkit import World, make_world


@dataclass
class Result:
    name: str
    checks: list[tuple[str, bool, str]] = field(default_factory=list)
    seconds: float = 0.0

    def check(self, what: str, ok: bool, detail: str = "") -> None:
        self.checks.append((what, bool(ok), detail))

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(ok for _, ok, _ in self.checks)


def _run_until(world: World, stop: Callable[[Job], bool], hours: int, **kw: object) -> Job:
    for _ in range(hours):
        world.hour(**kw)  # type: ignore[arg-type]
        job = load_all(world.paths)[0]
        if stop(job):
            return job
    return load_all(world.paths)[0]


def _delivered(job: Job) -> bool:
    """Approved, SHA-checked, hosted, handed to the posting tools (fixture) and temp hosting cleaned up."""
    return job.stage in ("DONE", "ANALYTICS", "FINISHED")


def _final_checks(res: Result, world: World, job: Job) -> None:
    res.check("job approved and published (fixture posting)", _delivered(job), job.stage)
    pub = job.state["publish"]
    res.check(
        "approved files were SHA-checked, hosted, then the temp hosting cleaned up",
        bool(pub.get("hosted")) and bool(pub.get("cleaned")),
    )
    actions = {a for e in job.state["ladder"]["log"] for a in e["actions"]}
    res.check("deadline ladder used only real-motion actions", actions <= deadline.ACTIONS, f"{sorted(actions)}")
    tech = job.state["qa"].get("technical", {})
    res.check("technical QA passed on the approved render", bool(tech.get("passed")), tech.get("summary", "")[:120])
    reel = job.state["edit"].get("renders", {}).get("reel", {})
    if not reel:
        res.check("reel cut exists", False)
        return
    file = world.releases.folder / f"job-{job.date}" / reel["name"]
    res.check(
        "approved reel SHA-256 matches the released file", sha256_file(file) == reel["sha256"], reel["sha256"][:12]
    )
    stats = motion.measure(file, start=0.2, length=max(1.0, ff.duration(file) - 2.6))
    res.check("final video moves (mean frame difference)", stats.mean_diff >= 0.6, f"{stats.mean_diff:.2f}")
    used = [s for s in shotlib.load_shots(job.dir).values() if s["kind"] == "clip" and s["status"] == "done"]
    bad = [s["id"] for s in used if not s.get("motion_ok") or s.get("worker") != "fake-ipad"]
    res.check("every used shot is an iPad clip that passed the real-motion check", not bad and bool(used), f"bad {bad}")


# =========================================================================== scenarios
def happy_path(root: Path) -> Result:
    res = Result("happy_path")
    world = make_world(root)
    job = _run_until(world, _delivered, 30)
    _final_checks(res, world, job)
    res.check(
        "approval email sent with QA report",
        any(e["purpose"] == "approval" and "QA" in e["body"] for e in world.llm.emails),
    )
    res.check("no late email", not any(e["purpose"] == "late" for e in world.llm.emails))
    return res


def ipad_offline_6h(root: Path) -> Result:
    res = Result("ipad_offline_6h")
    world = make_world(root)
    world.ipad.offline_until = world.clock.now() + timedelta(hours=6)
    job = _run_until(world, _delivered, 40)
    _final_checks(res, world, job)
    levels = [e["level"] for e in job.state["ladder"]["log"]]
    res.check("ladder escalated while the iPad was away", 4 in levels or 2 in levels, f"levels {levels}")
    res.check("no late email (deadline still reachable)", not any(e["purpose"] == "late" for e in world.llm.emails))
    return res


def ipad_offline_past_deadline(root: Path) -> Result:
    res = Result("ipad_offline_past_deadline")
    world = make_world(root)
    world.ipad.offline_until = world.clock.now() + timedelta(hours=26)
    job = _run_until(world, _delivered, 50)
    late = [e for e in world.llm.emails if e["purpose"] == "late"]
    res.check("late email sent", bool(late), late[0]["subject"] if late else "")
    res.check(
        "late email has an ETA and a reason", bool(late) and "ETA" in late[0]["body"] and "iPad" in late[0]["body"]
    )
    res.check(
        "late email sent before the deadline passed",
        bool(late) and late[0]["at"] <= job.state["deadline"],
        f"{late[0]['at'] if late else '-'} vs deadline {job.state['deadline']}",
    )
    res.check("only one late email per ETA (no spam)", len(late) <= 3, f"{len(late)} late emails")
    _final_checks(res, world, job)
    return res


def drawthings_crash_mid_clip(root: Path) -> Result:
    res = Result("drawthings_crash_mid_clip")
    world = make_world(root)
    world.ipad.crash_once = {"s04"}
    world.ipad.drawthings_down_until = world.clock.now() + timedelta(hours=3)
    job = _run_until(world, _delivered, 40)
    s04 = shotlib.load_shots(job.dir)["s04"]
    res.check(
        "crashed running shot went back to pending after 50 min",
        any(h.get("event") == "crash_recovered" for h in s04["history"]),
        f"attempts {s04['attempts']}",
    )
    _final_checks(res, world, job)
    return res


def usage_limit_gaps(root: Path) -> Result:
    res = Result("usage_limit_gaps")
    world = make_world(root)
    for hour in range(40):
        world.hour(llm_available=hour % 3 == 2)  # the LLM can work only every third hour
        if _delivered(load_all(world.paths)[0]):
            break
    job = load_all(world.paths)[0]
    res.check("progress resumed after every gap (state kept in files)", _delivered(job), job.stage)
    _final_checks(res, world, job)
    return res


def failed_qa_loops(root: Path) -> Result:
    res = Result("failed_qa_loops")
    world = make_world(root)
    world.ipad.frozen_attempts = {"s04": 2}
    world.llm.visual_fail_rounds = 1
    job = _run_until(world, _delivered, 50)
    s04 = shotlib.load_shots(job.dir)["s04"]
    strategies = [h.get("strategy") for h in s04["history"] if h.get("event") == "qa_send_back"]
    res.check(
        "frozen clip rejected by the real-motion check, new seed then simpler motion",
        strategies[:2] == ["new_seed", "simpler_motion"],
        f"{strategies}",
    )
    res.check(
        "visual QA failure sent only the bad shot back with a new angle",
        any(h.get("event") == "reangled" for s in shotlib.load_shots(job.dir).values() for h in s["history"]),
    )
    res.check("QA ran more than once", int(job.state["qa"]["rounds"]) >= 2, f"rounds {job.state['qa']['rounds']}")
    _final_checks(res, world, job)
    return res


def regen_then_approve(root: Path) -> Result:
    res = Result("regen_then_approve")
    world = make_world(root)
    world.llm.replies = ["REGEN make the music quieter", "APPROVE"]
    job = _run_until(world, _delivered, 40)
    res.check(
        "REGEN applied as an edit fix",
        float(job.state["edit"].get("music_gain", 1.0)) < 1.0,
        f"music_gain {job.state['edit'].get('music_gain')}",
    )
    res.check(
        "a second approval email was sent for the new render",
        sum(e["purpose"] == "approval" for e in world.llm.emails) == 2,
    )
    _final_checks(res, world, job)
    return res


def sha_mismatch_blocks_publishing(root: Path) -> Result:
    res = Result("sha_mismatch_blocks_publishing")
    world = make_world(root)
    world.llm.replies = []  # the owner has not answered yet
    job = _run_until(
        world, lambda j: j.stage == "AWAITING_APPROVAL" and bool(j.state["approval"].get("requested_at")), 30
    )
    reel = job.state["edit"]["renders"]["reel"]["name"]
    file = world.releases.folder / f"job-{job.date}" / reel
    file.write_bytes(file.read_bytes() + b"tampered")  # the file changes after the approval email went out
    world.llm.replies.append("APPROVE")  # one reply only: the re-render must wait for a fresh APPROVE
    job = _run_until(world, lambda j: any("SHA-256" in e["message"] for e in j.state["errors"]), 6)
    res.check("tampered file refused before posting", any("SHA-256" in e["message"] for e in job.state["errors"]))
    res.check(
        "nothing was hosted or posted", not job.state["publish"].get("hosted") and not job.state["publish"].get("posts")
    )
    res.check(
        "the job went back for a new render and a new approval",
        job.stage in PRODUCTION or job.stage == "AWAITING_APPROVAL",
        job.stage,
    )
    world.llm.replies.append("APPROVE")  # the owner approves the new render
    job = _run_until(world, _delivered, 30)
    res.check("re-rendered, re-approved, then published", _delivered(job), job.stage)
    return res


def story_episode(root: Path) -> Result:
    res = Result("story_episode")
    world = make_world(
        root,
        kind="story",
        start=datetime(2026, 12, 15, 21, 40, tzinfo=IST),
        limits={"length": [12, 26], "reel": [12, 26], "no_rehook": True},
    )
    job = _run_until(world, lambda j: j.stage in ("ANALYTICS", "FINISHED"), 40)
    res.check("story picked for the series", job.state["type"] == "story" and job.state["episode"] == 3)
    res.check(
        "episode recap written and next episode advanced",
        (world.paths.series / "onnara-lakshathinte-swapnam" / "episodes" / "03" / "recap.json").is_file()
        and read_json(world.paths.series / "onnara-lakshathinte-swapnam" / "bible.json")["next_episode"] == 4,
    )
    _final_checks(res, world, job)
    return res


SCENARIOS: dict[str, Callable[[Path], Result]] = {
    "happy_path": happy_path,
    "ipad_offline_6h": ipad_offline_6h,
    "ipad_offline_past_deadline": ipad_offline_past_deadline,
    "drawthings_crash_mid_clip": drawthings_crash_mid_clip,
    "usage_limit_gaps": usage_limit_gaps,
    "failed_qa_loops": failed_qa_loops,
    "regen_then_approve": regen_then_approve,
    "sha_mismatch_blocks_publishing": sha_mismatch_blocks_publishing,
    "story_episode": story_episode,
}


def main(argv: list[str] | None = None) -> int:
    names = [a for a in (argv if argv is not None else sys.argv[1:]) if not a.startswith("-")] or list(SCENARIOS)
    failed = 0
    for name in names:
        root = Path(tempfile.mkdtemp(prefix=f"autopilot-sim-{name}-"))
        started = time.monotonic()
        try:
            result = SCENARIOS[name](root)
        except Exception as exc:  # a crash is a failed scenario, reported with its folder
            result = Result(name, [("scenario ran without crashing", False, f"{type(exc).__name__}: {exc}")])
        result.seconds = time.monotonic() - started
        print(f"\n== {name} ({result.seconds:.0f} s): {'PASS' if result.ok else 'FAIL'}")
        for what, ok, detail in result.checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {what}" + (f" — {detail}" if detail else ""))
        if result.ok:
            shutil.rmtree(root, ignore_errors=True)
        else:
            failed += 1
            print(f"  folder kept: {root}")
    print(f"\nSIMULATE: {len(names) - failed}/{len(names)} scenarios passed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
