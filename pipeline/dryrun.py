"""``python -m pipeline.run --dry-run``: one 15-second video end to end, offline, in a temporary folder.

Fake LLM + fake iPad (tiny real-motion placeholder clips) drive the real pipeline: playbook gate, rotation,
research, script, shot list, reference sheet, clips, real-motion check, voice, edit, technical QA, contact
sheets, visual review, approval email, APPROVE reply, SHA-256 check, temporary hosting, publish report,
cleanup, analytics -> learnings. Nothing is sent anywhere.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from pipeline import ff
from pipeline.jsonio import read_json
from pipeline.qa import motion
from pipeline.state import load_all
from pipeline.testkit import make_world


def run(root: Path, *, keep: bool = False, real_voice: bool | None = None) -> dict[str, object]:
    cache = Path(__file__).resolve().parent.parent / ".autopilot" / "cache" / "voices"
    use_real = (cache / "kokoro-v1.0.int8.onnx").is_file() if real_voice is None else real_voice
    world = make_world(root, real_voice=use_real)
    started = time.monotonic()
    for _ in range(40):
        world.hour()
        job = load_all(world.paths)[0]
        if job.stage == "ANALYTICS":
            world.clock.advance(49 * 3600)
        if job.stage == "FINISHED":
            break
    job = load_all(world.paths)[0]
    edit = job.state["edit"]
    reel = world.releases.folder / f"job-{job.date}" / edit["renders"]["reel"]["name"]
    duration = ff.duration(reel)
    report = {
        "stage": job.stage,
        "hours_simulated": world.runs,
        "voice": "kokoro (real)" if use_real else "test tone",
        "reel": str(reel),
        "reel_seconds": round(duration, 2),
        "sha256": edit["renders"]["reel"]["sha256"],
        "qa_technical": job.state["qa"]["technical"]["passed"],
        "qa_visual": bool(job.state["qa"]["history"] == [] and job.state["approval"].get("decision")),
        "emails": [e["purpose"] for e in world.llm.emails],
        "posts": [p["platform"] for p in job.state["publish"].get("posts", [])],
        "learnings_rules": read_json(world.paths.root / "topics.json").get("limits"),
        "seconds": round(time.monotonic() - started, 1),
    }
    stats = motion.measure(reel, start=0.2, length=max(1.0, duration - 2.5))
    report["final_mean_frame_diff"] = round(stats.mean_diff, 2)
    if keep:
        report["folder"] = str(root)
    return report


def main() -> int:
    keep = "--keep" in sys.argv
    root = Path(tempfile.mkdtemp(prefix="autopilot-dryrun-"))
    try:
        report = run(root, keep=keep)
    except Exception as exc:  # report the failure plainly, keep the folder for inspection
        print(f"DRY-RUN FAILED: {type(exc).__name__}: {exc}")
        print(f"folder kept for inspection: {root}")
        raise
    ok = (
        report["stage"] == "FINISHED"
        and report["qa_technical"]
        and 12.0 <= float(report["reel_seconds"]) <= 22.0
        and "approval" in report["emails"]
    )
    for key, value in report.items():
        print(f"{key}: {value}")
    print("DRY-RUN OK" if ok else "DRY-RUN FAILED")
    if not keep and ok:
        shutil.rmtree(root, ignore_errors=True)
    elif not ok:
        print(f"folder kept for inspection: {root}")
    _ = timedelta
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
