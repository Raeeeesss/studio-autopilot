"""Offline test kit for --dry-run, --simulate and the tests: placeholder clips, a fake LLM, a fake iPad, a world.

Nothing here touches the network, GitHub, Gmail or any social tool. Placeholder clips are real moving test
patterns made by ffmpeg (testsrc2 / life / cellauto), so they pass the same real-motion check as Wan clips;
``frozen`` clips (one frame repeated) exist only to prove that the check rejects them.
"""

from __future__ import annotations

import base64
import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pipeline import analytics, capabilities, ff, gate
from pipeline import shots as shotlib
from pipeline.clock import IST, FakeClock, creation_job_date, iso, parse_iso
from pipeline.config import Paths, Settings
from pipeline.edit.render import PREVIEW
from pipeline.github import LocalReleases
from pipeline.jsonio import read_json, write_json
from pipeline.media import LocalMediaHost
from pipeline.stages import Pass, Services
from pipeline.state import Job, load_all
from pipeline.tasks import Ctx, describe, pending, validate
from pipeline.tasks.creative import _quote_targets, _sections
from pipeline.voice.models import VoiceBank

REPO = Path(__file__).resolve().parent.parent
PATTERNS = ("testsrc2", "life", "cellauto")
OWNER = "owner@example.com"


# =========================================================================== placeholder media
def make_clip(
    dest: Path,
    frames: int,
    fps: int,
    *,
    frozen: bool = False,
    seed: int = 1,
    size: tuple[int, int] = (240, 432),
    as_frames: bool = False,
) -> Path:
    """A tiny real-motion clip (or a frozen one). ``as_frames`` writes the iPad's frame-pack JSON instead of mp4."""
    w, h = size
    pattern = PATTERNS[seed % len(PATTERNS)]
    seconds = frames / fps
    if pattern == "testsrc2":
        src = f"testsrc2=size={w}x{h}:rate={fps}"
    elif pattern == "life":
        src = f"life=size={w}x{h}:rate={fps}:ratio=0.3:seed={seed}:mold=8"
    else:
        src = f"cellauto=size={w}x{h}:rate={fps}:rule=110:seed={seed}:scroll=1"
    dest.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="clip-"))
    try:
        if frozen:
            still = scratch / "still.png"
            ff.run(["-f", "lavfi", "-i", src, "-frames:v", "1", still])
            source: list[str | Path] = ["-loop", "1", "-framerate", str(fps), "-i", still]
        else:
            source = ["-f", "lavfi", "-i", src]
        if as_frames:
            ff.run([*source, "-frames:v", str(frames), "-vf", "format=rgb24", scratch / "f%04d.jpg"])
            pack = {
                "fps": fps,
                "width": w,
                "height": h,
                "format": "jpeg",
                "frames": [base64.b64encode(p.read_bytes()).decode() for p in sorted(scratch.glob("f*.jpg"))],
            }
            dest.write_text(json.dumps(pack), encoding="utf-8")
        else:
            ff.run(
                [
                    *source,
                    "-t",
                    f"{seconds:.3f}",
                    "-frames:v",
                    str(frames),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    dest,
                ]
            )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return dest


def make_still(dest: Path, seed: int = 1, size: tuple[int, int] = (240, 432)) -> Path:
    w, h = size
    dest.parent.mkdir(parents=True, exist_ok=True)
    ff.run(
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={w}x{h}:rate=1",
            "-frames:v",
            "1",
            "-vf",
            f"hue=h={seed * 37 % 360}",
            dest,
        ]
    )
    return dest


# =========================================================================== fake LLM
@dataclass
class FakeLLM:
    """Writes valid task outputs the way the Claude session would. Behaviour switches drive the scenarios."""

    clock: FakeClock
    replies: list[str] = field(default_factory=lambda: ["APPROVE"])  # owner's replies, in order
    visual_fail_rounds: int = 0  # first N QA reviews fail with a new_angle note
    voices_reply: str | None = None
    emails: list[dict[str, Any]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    _reply_index: int = 0

    def answer(self, ctx: Ctx, job: Job, record: dict[str, Any]) -> dict[str, Any]:
        kind = record["kind"]
        self.calls.append(kind)
        params = record.get("params", {})
        handler: Callable[[Ctx, Job, dict[str, Any]], dict[str, Any]] = getattr(self, f"_{kind}")
        out = handler(ctx, job, params)
        out["task_id"] = record["id"]
        return out

    # ----------------------------------------------------------------- tasks
    def _playbook_ack(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        quotes = []
        for target in _quote_targets(ctx):
            body = dict(_sections((ctx.paths.root / target["file"]).read_text(encoding="utf-8")))[target["heading"]]
            line = next(x.strip(" -*|") for x in body.splitlines() if len(x.strip(" -*|")) >= 40)
            quotes.append({"heading": target["heading"], "quote": line})
        return {
            "files": [{"path": k, "sha256": v} for k, v in gate.file_hashes(ctx.paths).items()],
            "quotes": quotes,
            "learnings_applied": analytics.active_rules(ctx.paths),
            "confirm": {"real_animation_only": True, "approval_before_publish": True, "rocduert_context_wins": True},
        }

    def _research(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        urls = [
            "https://git-scm.com/docs/git-worktree",
            "https://github.blog/open-source/git/highlights-from-git-2-5/",
            "https://www.atlassian.com/git/tutorials/git-worktree",
            "https://docs.github.com/en/get-started/using-git/about-git",
            "https://stackoverflow.com/questions/31935776/what-would-i-use-git-worktree-for",
        ]
        out: dict[str, Any] = {
            "topic": "Git worktrees: two branches checked out at once (dry-run fixture)",
            "angle": "stop stashing when a hotfix lands",
            "language": "en",
            "sources": [
                {
                    "title": f"Fixture source {i + 1}",
                    "url": u,
                    "publisher": u.split("/")[2],
                    "key_facts": ["git worktree adds extra working trees to one repository"],
                }
                for i, u in enumerate(urls)
            ],
            "facts": [
                {"claim": "git worktree lets one repository have several working trees", "source_urls": [urls[0]]},
                {"claim": "each worktree has its own checked-out branch", "source_urls": [urls[2]]},
                {"claim": "a finished worktree is removed with git worktree remove", "source_urls": [urls[0]]},
            ],
            "craft": [
                {
                    "title": f"Fixture craft video {i}",
                    "url": f"https://www.youtube.com/watch?v=fixture{i}",
                    "hook_archetype": "bold_claim",
                    "pace": "cut every 1.5 s",
                    "shot_types": ["screen close-up"],
                    "structure": "result first, 3 steps, payoff",
                    "climax": "the payoff shot",
                    "what_we_take": "show the result in frame 1",
                }
                for i in range(3)
            ],
        }
        if job.state["type"] == "story":
            out["language"] = "ml"
            out["world"] = {
                "places": ["Thrissur", "Kochi"],
                "jobs": ["tea shop owner", "home baker"],
                "details": ["steel tea urn", "tube light"],
            }
            out["recaps_read"] = [1, 2]
            out["sources"][0]["url"] = "https://expo.dev/blog"
            out["facts"][0]["source_urls"] = ["https://expo.dev/blog"]
            out["facts"][2]["source_urls"] = ["https://expo.dev/blog"]
        return out

    def _script(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return story_script() if job.state["type"] == "story" else skill_script()

    def _shotlist(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return story_shotlist() if job.state["type"] == "story" else skill_shotlist(ctx)

    def _qa_review(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        scores = {
            c: 9
            for c in (
                "hook_strength",
                "real_motion",
                "anatomy",
                "character_consistency",
                "design_quality",
                "script_picture_match",
                "factual_accuracy",
                "climax_peak",
                "no_watermark_ip",
            )
        }
        notes: list[dict[str, Any]] = []
        if self.visual_fail_rounds > 0:
            self.visual_fail_rounds -= 1
            scores["real_motion"] = 6
            target = next(s for s in read_json(job.dir / "shotlist.json")["shots"] if s["tier"] == "standard")
            notes.append({"shot_id": target["id"], "problem": "motion looks smeared", "fix": "new_angle"})
        return {
            "viewed": list(params.get("sheets", [])),
            "scores": scores,
            "shot_notes": notes,
            "edit_issues": [],
            "summary": "fixture review of every contact sheet",
        }

    def _email(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        self.emails.append({"at": iso(self.clock.now()), "job": job.date, **params})
        return {"sent": True, "to": OWNER, "subject": params["subject"], "thread_id": f"t-{len(self.emails)}"}

    def _gmail_check(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        when = parse_iso(params["since"]) + timedelta(minutes=5)
        if params.get("mode") == "voices":
            msgs = (
                []
                if self.voices_reply is None
                else [{"from": f"Owner <{OWNER}>", "date": iso(when), "body_text": self.voices_reply}]
            )
            return {"account_email": OWNER, "query": params["query"], "messages": msgs}
        messages = []
        if self._reply_index < len(self.replies):
            reply = self.replies[self._reply_index]
            self._reply_index += 1
            messages.append(
                {
                    "from": f"Owner <{OWNER}>",
                    "date": iso(when),
                    "subject": "Re: approval",
                    "body_text": f"{reply.split(' ', 1)[0]} {job.date} {reply.split(' ', 1)[1] if ' ' in reply else ''}\n\nOn Mon wrote:\n> old",
                }
            )
        return {"account_email": OWNER, "query": params["query"], "messages": messages}

    def _publish(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "posts": [
                {
                    "platform": p["platform"],
                    "tool": p["tool"],
                    "cut": p["cut"],
                    "status": "scheduled",
                    "post_id": f"fixture-{p['platform']}",
                }
                for p in params["plan"]
            ],
            "notes": "dry-run fixture: nothing was posted anywhere",
        }

    def _analytics(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "checkpoint": params["checkpoint"],
            "metrics": [],
            "findings": ["fixture: no real analytics in a dry run"],
            "rule_change": {"rule": "fixture rule from the dry run analytics step", "supersedes": []},
        }

    def _recap(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "episode": params["episode"],
            "title": "fixture",
            "plot_so_far": "fixture recap of the episode plot",
            "open_threads": [],
            "character_states": {},
            "visual_look": "fixture",
            "ends_on": "fixture",
        }

    def _reangle(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "shot_id": params["shot_id"],
            "keyframe": {
                "mode": "txt2img",
                "prompt": "low angle view of a laptop on a wooden desk, soft green lamp light, shallow depth of field",
                "refs": [],
            },
            "motion": {
                "prompt": "steam rises slowly from a steel tumbler",
                "camera": "fixed camera" if params.get("old_camera") != "fixed camera" else "slow pan",
            },
            "why": "a calmer angle with one simple motion",
        }

    def _replan(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        cands = list(params["candidates"])[:2]
        shotlist = {s["id"]: s for s in read_json(job.dir / "shotlist.json")["shots"]}
        first = dict(shotlist[cands[0]])
        dur = sum(float(shotlist[c]["duration_edit_s"]) for c in cands)
        first.update({"id": "s60", "duration_edit_s": min(3.2, dur), "gen_frames": 89})
        return {"replace": cands, "shots": [first]}

    def _regen(self, ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
        return {"summary": "make the music quieter", "reshoot": [], "edit_notes": ["music quieter please"]}


# =========================================================================== fixture scripts
def skill_script() -> dict[str, Any]:
    beats = [
        ("b01", 0.0, 3.0, "hook", "Work on two branches at once.", "Two branches. Zero stash."),
        ("b02", 3.0, 6.0, "step", "Step one: add a worktree beside your repo.", ""),
        ("b03", 6.0, 9.0, "step", "Step two: open it in a second editor.", ""),
        ("b04", 9.0, 12.0, "step", "Step three: fix, commit, then remove it.", ""),
        ("b05", 12.0, 14.0, "payoff", "Follow for one new skill every day.", "Follow for daily skills"),
    ]
    url = "https://git-scm.com/docs/git-worktree"
    return {
        "title": "Two branches at once with git worktree",
        "language": "en",
        "duration_s": 14.0,
        "hook": {
            "archetype": "bold_claim",
            "spoken": "Work on two branches at once.",
            "spoken_ends_s": 2.4,
            "on_screen_text": "Two branches. Zero stash.",
            "first_frame_motion": "desk lamp flickers on, camera pushes in",
        },
        "beats": [
            {
                "id": i,
                "start_s": a,
                "end_s": b,
                "purpose": p,
                "visual": "developer desk at night",
                "narration": n,
                "dialogue": [],
                "on_screen_text": o,
                "reel": True,
            }
            for i, a, b, p, n, o in beats
        ],
        "climax": {"at_s": 12.0, "description": "both editors side by side"},
        "ending": {"kind": "payoff", "comment_cta": "", "end_card": ["wordmark"]},
        "claims": [{"text": "git worktree lets one repository have several working trees", "source_url": url}],
        "reel_cut": {"beat_ids": [b[0] for b in beats], "duration_s": 14.0},
        "caption_seed": "Stop stashing every time a hotfix lands. Git worktrees keep two branches checked out side by side.",
        "hashtags": ["#git", "#developers", "#codingtips"],
    }


def _shot(
    sid: str, beat: str, dur: float, frames: int, tier: str, prompt: str, motion: str, camera: str, **extra: Any
) -> dict[str, Any]:
    shot = {
        "id": sid,
        "beat_id": beat,
        "duration_edit_s": dur,
        "gen_frames": frames,
        "tier": tier,
        "keyframe": {"mode": "txt2img", "prompt": prompt, "refs": []},
        "motion": {"prompt": motion, "camera": camera},
        "negative_prompt": "blurry",
        "characters": [],
        "speaking": None,
        "speaker_visibility": "none",
        "hold": False,
        "on_screen_text": "",
        "overlay": None,
        "reel": True,
        "risk_notes": "none",
    }
    shot.update(extra)
    return shot


def skill_shotlist(ctx: Ctx) -> dict[str, Any]:
    desk = "a laptop on a wooden desk at night, soft green desk lamp glow, shallow depth of field"
    return {
        "shots": [
            _shot("s01", "b01", 1.5, 33, "hero", desk, "the lamp light warms slowly", "slow push-in"),
            _shot(
                "s02",
                "b01",
                1.5,
                33,
                "hero",
                "close view of hands resting near a keyboard, warm light",
                "fingers tap twice, then rest",
                "fixed camera",
            ),
            _shot(
                "s03",
                "b02",
                3.0,
                89,
                "standard",
                "an original fictional developer at a desk, three-quarter view, night",
                "she leans back and smiles",
                "handheld subtle",
                characters=["Dev"],
                keyframe={
                    "mode": "edit",
                    "prompt": "an original fictional developer at a desk, three-quarter view, night",
                    "refs": ["Dev"],
                },
            ),
            _shot(
                "s04",
                "b03",
                3.0,
                89,
                "standard",
                "two monitors on a desk glowing softly in a dark room",
                "the glow pulses gently",
                "slow pan",
                overlay={
                    "kind": "terminal",
                    "lines": ["git worktree add ../hotfix"],
                    "highlight": "worktree",
                    "position": "center",
                },
            ),
            _shot(
                "s05",
                "b04",
                3.0,
                89,
                "standard",
                "a steel tumbler of tea beside a keyboard, steam in lamp light",
                "steam rises and curls",
                "fixed camera",
            ),
            _shot("s06", "b05", 2.0, 37, "hero", desk, "the lamp glow brightens", "slow dolly-out", on_screen_text=""),
        ],
        "refs_needed": [
            {
                "character": "Dev",
                "description": "an original fictional software developer, late twenties, short dark hair, green hoodie",
            }
        ],
    }


def story_script() -> dict[str, Any]:
    beats = [
        {
            "id": "b01",
            "start_s": 0.0,
            "end_s": 3.0,
            "purpose": "cold_open",
            "visual": "meter at 22 minutes",
            "narration": "",
            "dialogue": [{"id": "d01", "character": "Arjun", "line": "ഓരോ മിനിറ്റും കാശാണ്.", "language": "ml"}],
            "on_screen_text": "",
            "reel": True,
        },
        {
            "id": "b02",
            "start_s": 3.0,
            "end_s": 8.0,
            "purpose": "rising",
            "visual": "tea shop",
            "narration": "",
            "dialogue": [{"id": "d02", "character": "Raghavan", "line": "അവൻ എഴുന്നേറ്റോ?", "language": "ml"}],
            "on_screen_text": "",
            "reel": True,
        },
        {
            "id": "b03",
            "start_s": 8.0,
            "end_s": 12.0,
            "purpose": "climax",
            "visual": "order arrives",
            "narration": "",
            "dialogue": [{"id": "d03", "character": "Fathima", "line": "ഓ, order വന്നു!", "language": "ml"}],
            "on_screen_text": "",
            "reel": True,
        },
        {
            "id": "b04",
            "start_s": 12.0,
            "end_s": 16.0,
            "purpose": "cliffhanger",
            "visual": "father and son",
            "narration": "",
            "dialogue": [],
            "on_screen_text": "",
            "reel": True,
        },
    ]
    return {
        "title": "60 minutes",
        "language": "ml",
        "duration_s": 16.0,
        "hook": {
            "archetype": "stakes_countdown",
            "spoken": "ഓരോ മിനിറ്റും കാശാണ്.",
            "spoken_ends_s": 2.0,
            "on_screen_text": "",
            "first_frame_motion": "the tube light flickers",
        },
        "beats": beats,
        "climax": {"at_s": 8.0, "description": "the first order arrives"},
        "ending": {"kind": "cliffhanger", "comment_cta": "Comment AI for part 4", "end_card": ["തുടരും", "wordmark"]},
        "claims": [],
        "reel_cut": {"beat_ids": ["b01", "b02", "b03", "b04"], "duration_s": 16.0},
        "caption_seed": "Part 3. Arjun has 22 cloud iPhone minutes left and a launch tomorrow.",
        "hashtags": ["#malayalam", "#shortfilm", "#reactnative"],
    }


def story_shotlist() -> dict[str, Any]:
    room = "a lime-washed room at night lit by one tube light, barred wooden window"

    def person(
        sid: str,
        beat: str,
        dur: float,
        frames: int,
        tier: str,
        who: str,
        prompt: str,
        motion: str,
        camera: str,
        **kw: Any,
    ) -> dict[str, Any]:
        return _shot(
            sid,
            beat,
            dur,
            frames,
            tier,
            prompt,
            motion,
            camera,
            characters=[who],
            keyframe={"mode": "edit", "prompt": prompt, "refs": [who]},
            **kw,
        )

    return {
        "shots": [
            _shot("s01", "b01", 1.5, 41, "hero", room, "the tube light flickers once", "slow push-in"),
            person(
                "s02",
                "b01",
                1.5,
                41,
                "hero",
                "Arjun",
                "Arjun from behind at his desk, " + room,
                "his shoulders rise with a breath",
                "fixed camera",
                speaking={"character": "Arjun", "line_id": "d01"},
                speaker_visibility="back",
            ),
            person(
                "s03",
                "b02",
                2.5,
                73,
                "standard",
                "Sreedevi",
                "Sreedevi at a tea-shop bench listening, steel urn steaming",
                "she looks down slowly",
                "handheld subtle",
                speaking={"character": "Raghavan", "line_id": "d02"},
                speaker_visibility="listener",
            ),
            _shot(
                "s04",
                "b02",
                2.5,
                73,
                "standard",
                "a steel tea urn steaming on a wooden counter, rain on a tin roof",
                "steam rises in the light",
                "fixed camera",
            ),
            person(
                "s05",
                "b03",
                2.0,
                49,
                "hero",
                "Fathima",
                "Fathima in a bright bakery kitchen, wide shot, brownie trays",
                "she raises both hands in joy",
                "slow pan",
                speaking={"character": "Fathima", "line_id": "d03"},
                speaker_visibility="wide",
            ),
            _shot(
                "s06",
                "b03",
                2.0,
                49,
                "hero",
                "brownie trays on a steel counter in morning light",
                "light shifts across the trays",
                "slow push-in",
                overlay={"kind": "phone_ui", "lines": ["Brownie box", "Pay"], "highlight": "Pay", "position": "center"},
            ),
            person(
                "s07",
                "b04",
                4.0,
                113,
                "standard",
                "Arjun",
                "Arjun in a doorway at dusk, a dining table in front, wide",
                "he steps forward, then stops",
                "fixed camera",
            ),
        ],
        "refs_needed": [],
    }


# =========================================================================== fake iPad
@dataclass
class FakeIPad:
    """Does what ipad/studio-worker.js does, at the file level: queue.json -> shots -> clips release."""

    root: Path
    clock: FakeClock
    releases: LocalReleases
    offline_until: datetime | None = None
    drawthings_down_until: datetime | None = None
    crash_once: set[str] = field(default_factory=set)  # shot ids that crash mid-clip once
    frozen_attempts: dict[str, int] = field(default_factory=dict)  # shot id -> how many frozen clips first
    budget_s: float = 25 * 60
    log: list[str] = field(default_factory=list)

    @property
    def paths(self) -> Paths:
        return Paths(self.root)

    def status(self, state: str, ok: bool) -> None:
        file = self.paths.ipad_status
        data = read_json(file, default={})
        data.update({"state": state, "last_run": iso(self.clock.now())})
        if ok:
            data["last_ok"] = iso(self.clock.now())
        write_json(file, data)

    def run(self) -> None:
        now = self.clock.now()
        if self.offline_until and now < self.offline_until:
            self.log.append(f"{iso(now)} offline")
            return
        if self.drawthings_down_until and now < self.drawthings_down_until:
            self.status("drawthings_down", ok=False)
            self.log.append(f"{iso(now)} drawthings down")
            return
        queue = read_json(self.root / "ipad" / "queue.json", default={"jobs": []})
        caps = capabilities.load(self.paths)
        spent = 0.0
        for entry in queue.get("jobs", [])[:1]:
            job_dir = self.paths.job_dir(entry["job"])
            for sid in entry["shots"]:
                shots = shotlib.load_shots(job_dir)
                shot = shots.get(sid)
                if shot is None or shot["status"] not in ("pending", "running"):
                    continue
                if shot["status"] == "running":
                    continue  # another worker (or a crashed run) owns it; the cloud recovers it after 50 min
                if any(shots.get(d, {}).get("status") != "done" for d in shot.get("depends_on", [])):
                    continue
                cost = self._cost(shot, caps)
                if spent + cost > self.budget_s and spent > 0:
                    break
                self._mark(job_dir, shot, "running")
                if sid in self.crash_once:
                    self.crash_once.discard(sid)
                    self.log.append(f"{iso(now)} {sid} crashed mid-clip")
                    self.status("ok", ok=True)
                    return
                self._generate(job_dir, shot, entry, cost)
                spent += cost
        self.status("ok", ok=True)

    def _cost(self, shot: dict[str, Any], caps: dict[str, Any]) -> float:
        if shot["kind"] == "ref":
            return 120.0
        tier = "fast" if shot.get("escalation") == "speed" else shot["tier"]
        frames = int(shot.get("gen", {}).get("params", {}).get("num_frames") or shot["plan"]["gen_frames"])
        return frames * capabilities.seconds_per_frame(caps, tier) + 90.0

    def _mark(self, job_dir: Path, shot: dict[str, Any], status: str) -> None:
        shot["status"] = status
        shot["running_since"] = iso(self.clock.now()) if status == "running" else shot.get("running_since")
        shot["heartbeat_at"] = iso(self.clock.now())
        shot["updated_by"] = "ipad"
        shot["worker"] = "fake-ipad"
        shotlib.save_shot(job_dir, shot, self.clock)

    def _generate(self, job_dir: Path, shot: dict[str, Any], entry: dict[str, Any], cost: float) -> None:
        release = self.releases.ensure_release(f"clips-{entry['job']}", draft=True)
        work = self.root / ".autopilot" / "fake-ipad"
        seed = int(shot["seed"]) % 997
        key = make_still(work / f"{shot['id']}-{shot['seed']}-key.png", seed=seed)
        key_asset = self.releases.upload(release, key)
        result: dict[str, Any] = {
            "seed": shot["seed"],
            "keyframe": {"asset_id": key_asset["id"], "name": key_asset["name"]},
        }
        if shot["kind"] == "clip":
            gen = shot.get("gen", {})
            frames = int(gen.get("params", {}).get("num_frames") or shot["plan"]["gen_frames"])
            fps = int(gen.get("fps", 16))
            frozen = self.frozen_attempts.get(shot["id"], 0) > 0
            if frozen:
                self.frozen_attempts[shot["id"]] -= 1
            as_frames = seed % 2 == 0
            name = f"{shot['id']}-{shot['seed']}.{'json' if as_frames else 'mp4'}"
            make_clip(work / name, frames, fps, frozen=frozen, seed=seed, as_frames=as_frames)
            clip_asset = self.releases.upload(release, work / name)
            result["clip"] = {"asset_id": clip_asset["id"], "name": clip_asset["name"], "frames": frames, "fps": fps}
        fresh = shotlib.load_shots(job_dir)[shot["id"]]
        fresh.update(
            {
                "status": "done",
                "result": result,
                "model_used": shot.get("gen", {}).get("model") or "fake",
                "seconds_taken": round(cost, 1),
                "heartbeat_at": iso(self.clock.now()),
                "updated_by": "ipad",
            }
        )
        shotlib.save_shot(job_dir, fresh, self.clock)
        self.log.append(f"{iso(self.clock.now())} {shot['id']} done")


# =========================================================================== world
FAKE_CAPS = {
    "_help": "fixture capabilities for offline runs",
    "probed_at": "2026-12-14T10:00:00Z",
    "real_motion_path": {"confirmed": True, "via": "ipad-http"},
    "image": {"model": "fixture_image", "endpoint": "/sdapi/v1/txt2img", "params": {"steps": 8}},
    "edit": {"model": "fixture_edit", "endpoint": "/sdapi/v1/img2img", "params": {"steps": 8}},
    "video": {
        "tiers": {"hero": "wan_a14b", "standard": "wan_5b", "fast": "wan_5b_fast"},
        "models": {
            "wan_a14b": {
                "ok": True,
                "fps": 16,
                "seconds_per_frame": 30,
                "endpoint": "/sdapi/v1/img2img",
                "params": {"steps": 20},
            },
            "wan_5b": {
                "ok": True,
                "fps": 24,
                "seconds_per_frame": 12,
                "endpoint": "/sdapi/v1/img2img",
                "params": {"steps": 20},
            },
            "wan_5b_fast": {
                "ok": True,
                "fps": 24,
                "seconds_per_frame": 6,
                "endpoint": "/sdapi/v1/img2img",
                "params": {"steps": 8},
            },
        },
    },
    "speech_to_video": {"ok": False, "tested": True},
}
COPY = [
    "VIDEO_PLAYBOOK.md",
    "ROCDUERT_CONTEXT.md",
    "playbook",
    "assets",
    "series",
    "voices/catalog.json",
    "voices/approved.json",
]


@dataclass
class World:
    root: Path
    clock: FakeClock
    llm: FakeLLM
    ipad: FakeIPad
    releases: LocalReleases
    real_voice: bool = False
    single_job: bool = True  # pause new jobs once the first exists (the fake LLM writes one fixture video)
    runs: int = 0
    events: list[str] = field(default_factory=list)

    @property
    def paths(self) -> Paths:
        return Paths(self.root)

    def services(self) -> Services:
        bank_paths = self.paths
        test = not self.real_voice
        return Services(
            releases=self.releases,
            voice_bank=lambda: VoiceBank(bank_paths, self.releases, test_mode=test),
            profile=PREVIEW,
            media_host=LocalMediaHost(self.root / ".autopilot" / "media"),
        )

    def ctx(self, session: str) -> Ctx:
        return Ctx(
            paths=self.paths,
            settings=Settings.load(self.paths),
            clock=self.clock,
            session=session,
            caps=capabilities.load(self.paths),
        )

    def cloud_run(self, *, llm_available: bool = True, max_tasks: int = 30) -> None:
        """One hourly cloud task: new session, heavy pass, then the LLM loop (each --validate runs a light pass)."""
        from pipeline.run import run_pass

        self.runs += 1
        session = f"sim-{self.runs}"
        run_pass(Pass(self.ctx(session), self.services(), heavy=True, budget_s=40 * 60))
        if not llm_available:
            return
        for _ in range(max_tasks):
            ctx = self.ctx(session)
            task = None
            for job in sorted(load_all(self.paths), key=lambda j: j.date):
                record = pending(job)
                if record:
                    task = (job, record)
                    break
            if task is None:
                run_pass(Pass(ctx, self.services(), heavy=True, budget_s=40 * 60))
                if not any(pending(j) for j in load_all(self.paths)):
                    return
                continue
            job, record = task
            describe(ctx, job, record)  # the task text must build without errors
            out = self.llm.answer(ctx, job, record)
            path = self.root / record["output"]
            write_json(path, out)
            problems = validate(ctx, job, read_json(path))
            job.save()
            if problems:
                raise AssertionError(f"fake LLM output for {record['kind']} rejected: {problems}")
            run_pass(Pass(ctx, self.services(), heavy=False))

    def hour(self, **kw: Any) -> None:
        self.cloud_run(**kw)
        if self.single_job and load_all(self.paths):
            topics = read_json(self.root / "topics.json")
            if not topics.get("pause_new_jobs"):
                topics["pause_new_jobs"] = True
                write_json(self.root / "topics.json", topics)
        self.clock.advance(30 * 60)
        self.ipad.run()
        self.clock.advance(30 * 60)

    def job(self) -> Job:
        return load_all(self.paths)[0]


def make_world(
    root: Path,
    *,
    start: datetime | None = None,
    kind: str = "skill",
    limits: dict[str, Any] | None = None,
    real_voice: bool = False,
) -> World:
    root.mkdir(parents=True, exist_ok=True)
    for item in COPY:
        src = REPO / item
        dest = root / item
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest, dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, dest)
    start = start or datetime(2026, 12, 14, 21, 40, tzinfo=IST)
    job_date = creation_job_date(start).isoformat()
    topics = read_json(REPO / "topics.json")
    topics["queue"] = [{"type": kind, "topic": "fixture topic", "date": job_date}]
    topics["limits"] = limits or {"length": [12, 22], "reel": [12, 22], "no_rehook": True}
    topics["rotation"]["active_series"] = "onnara-lakshathinte-swapnam" if kind == "story" else ""
    topics["email"]["owner"] = OWNER
    write_json(root / "topics.json", topics)
    write_json(root / "ipad" / "capabilities.json", FAKE_CAPS)
    if kind == "story":
        for who in ("arjun", "raghavan", "sreedevi", "fathima"):
            make_still(root / "series" / "onnara-lakshathinte-swapnam" / "refs" / f"{who}-front.png", seed=len(who))
        approved = {
            "ml": {
                "characters": {
                    c: {"backend": "piper", "model": "imasc-ml-multi-low", "speaker": i}
                    for i, c in enumerate(("Arjun", "Raghavan", "Sreedevi", "Fathima"))
                }
            }
        }
        write_json(root / "voices" / "approved.json", approved)
        write_json(root / "voices" / "voice_test.json", {"status": "approved"})
    if real_voice:
        cache = REPO / ".autopilot" / "cache" / "voices"
        if cache.is_dir():
            shutil.copytree(cache, root / ".autopilot" / "cache" / "voices", dirs_exist_ok=True)
    clock = FakeClock(start)
    releases = LocalReleases(root / ".autopilot" / "releases")
    return World(root, clock, FakeLLM(clock), FakeIPad(root, clock, releases), releases, real_voice=real_voice)
