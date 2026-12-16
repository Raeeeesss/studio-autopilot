"""The stage machine: ``advance`` moves one job as far as it can go in this pass.

Cheap steps run on every call. Heavy steps (download + check clips, voice, edit, QA renders, uploads, publishing)
run only when ``Pass.heavy`` is true and time is left in the pass budget.

LLM steps never run here: a handler *asks* for a task (only when the job's single LLM slot is free) and returns;
the Claude session does it and ``--validate`` applies it. Emails wait in ``state.outbox`` until the slot is free.
Every handler is idempotent: when a pass dies half-way, the next pass simply redoes the step.
"""

from __future__ import annotations

import hashlib
import random
import re
import secrets
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from pipeline import analytics, approval, capabilities, deadline, ff, gate, post, rotation, series
from pipeline import shots as shotlib
from pipeline.brand import BrandError
from pipeline.clips import ClipError, fetch_clip, fetch_keyframe
from pipeline.clock import iso, parse_date, parse_iso
from pipeline.edit import plan as planlib
from pipeline.edit.render import FULL_HD, Profile, render_cut, thumbnail
from pipeline.ff import FFError
from pipeline.github import GitHubError, Releases
from pipeline.jsonio import read_json, sha256_file, write_json
from pipeline.qa import contact, motion, technical
from pipeline.state import PRODUCTION, Job, load_all, previous_jobs
from pipeline.tasks import Ctx, issue, pending
from pipeline.tasks.creative import endcard_seconds, lengths, reel_range
from pipeline.textcheck import ensure_negative, ensure_realism
from pipeline.voice import voicetest
from pipeline.voice.backends import VoiceError, VoiceRateLimited
from pipeline.voice.models import VoiceBank
from pipeline.voice.render import ReleaseLineCache
from pipeline.voice.render import render as render_voice

HOOK_S = 3.0
MAX_QA_ROUNDS = 6
TECH_RETRIES = 3
GMAIL_EVERY = timedelta(minutes=45)
VOICE_GMAIL_EVERY = timedelta(hours=3)
HEAVY_ERRORS = (ClipError, FFError, GitHubError, VoiceError, BrandError, planlib.PlanError, OSError)


class MediaHost(Protocol):
    def put(self, job: str, files: list[Path]) -> dict[str, str]: ...
    def cleanup(self, job: str) -> bool: ...


@dataclass
class Services:
    releases: Releases | None
    voice_bank: Callable[[], VoiceBank]
    profile: Profile = FULL_HD
    media_host: MediaHost | None = None
    modal_ready: bool = False
    rng: random.Random = field(default_factory=random.SystemRandom)


@dataclass
class Pass:
    ctx: Ctx
    svc: Services
    heavy: bool
    budget_s: float = 40 * 60
    started: float = field(default_factory=time.monotonic)
    events: list[str] = field(default_factory=list)
    failed: set[str] = field(default_factory=set)  # jobs whose step raised in this pass: not retried until next pass

    def note(self, job: Job, text: str) -> None:
        self.events.append(f"{job.date}: {text}")

    def time_left(self) -> float:
        return self.budget_s - (time.monotonic() - self.started)

    def can_do_heavy(self, minimum_s: float = 300) -> bool:
        return self.heavy and self.time_left() >= minimum_s


# =========================================================================== small helpers
def needs_ack(ctx: Ctx, job: Job) -> bool:
    return bool(gate.ack_problems(job, ctx.paths, ctx.session))


def ask(p: Pass, job: Job, kind: str, params: dict[str, Any] | None = None, *, creative: bool = True) -> bool:
    """Ask for an LLM task when the slot is free. Creative tasks first need the playbook read in this session.

    Returns True only when ``kind`` itself is now the pending task."""
    current = pending(job)
    if current is not None:
        return current.get("kind") == kind and current.get("params") == (params or {})
    if creative and needs_ack(p.ctx, job):
        issue(p.ctx, job, "playbook_ack")
        return False
    issue(p.ctx, job, kind, params)
    return True


def _has_email(job: Job, key: str) -> bool:
    if any(e.get("key") == key for e in job.state.get("outbox", [])):
        return True
    current = pending(job)
    return bool(current and current.get("kind") == "email" and current.get("params", {}).get("key") == key)


def queue_email(job: Job, purpose: str, subject: str, body: str, *, key: str, **params: Any) -> bool:
    """Queue one email (once per ``key``). The outbox is sent one email per free LLM slot."""
    if _has_email(job, key) or key in job.state.get("notices", {}):
        return False
    job.state.setdefault("outbox", []).append(
        {"purpose": purpose, "subject": subject, "body": body, "key": key, **params}
    )
    return True


def flush_outbox(p: Pass, job: Job) -> None:
    outbox = job.state.get("outbox") or []
    if pending(job) or not outbox:
        return
    email = outbox.pop(0)
    issue(p.ctx, job, "email", email)


def subject(p: Pass, job: Job, what: str) -> str:
    tag = p.ctx.settings.get("email", "subject_tag", default="[Rocduert Autopilot]")
    return approval.subject_for(str(tag), job.date, what)


def work_dir(p: Pass, job: Job) -> Path:
    path = p.ctx.paths.work_dir(job.date)
    path.mkdir(parents=True, exist_ok=True)
    return path


def ipad_seen(ctx: Ctx) -> tuple[datetime | None, str]:
    status = read_json(ctx.paths.ipad_status, default={})
    if not isinstance(status, dict):
        return None, "unknown"
    stamp = status.get("last_ok")
    try:
        seen = parse_iso(str(stamp)) if stamp else None
    except ValueError:
        seen = None
    return seen, str(status.get("state", "unknown"))


def _checklist_text(ctx: Ctx, key: str) -> str:
    items = dict(gate.checklist_items(ctx.paths.playbook.read_text(encoding="utf-8")))
    return items.get(key, key)


def _slug(text: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in text).strip("-")[:30] or "x"


def _clip_fps(clip: Path) -> float:
    return ff.fps_of(ff.probe(clip)) or 16.0


# =========================================================================== the pass
def advance(p: Pass, job: Job) -> None:
    """Do what can be done for this job now (errors are recorded; the next pass retries)."""
    handler = HANDLERS.get(job.stage)
    if handler is not None:
        try:
            handler(p, job)
        except HEAVY_ERRORS as exc:
            job.error(p.ctx.clock, f"{job.stage}: {exc}")
            p.note(job, f"error in {job.stage}: {exc}")
            p.failed.add(job.date)
    late_check(p, job)
    flush_outbox(p, job)


# --------------------------------------------------------------------------- PLAYBOOK .. SHOTLIST
def do_playbook(p: Pass, job: Job) -> None:
    if pending(job):
        return
    if needs_ack(p.ctx, job):
        issue(p.ctx, job, "playbook_ack")
    else:
        job.set_stage(p.ctx.clock, "TYPE_PICK", "playbook already read in this session")


def do_type_pick(p: Pass, job: Job) -> None:
    ctx = p.ctx
    history = [
        rotation.PastJob(parse_date(j.date), str(j.state["type"]), j.state.get("product"))
        for j in previous_jobs(load_all(ctx.paths), job.date)
    ]
    active = str(ctx.settings.get("rotation", "active_series", default="") or "")
    ready = series.story_readiness(ctx.paths, active or None)
    queue = list(ctx.settings.get("queue", default=[]) or [])
    pick = rotation.pick(parse_date(job.date), history, ctx.settings.data, queue, ready)
    job.state.update({"type": pick.type, "product": pick.product, "topic": pick.topic, "series": pick.series})
    job.state["rotation"] = pick.reasons
    if pick.type == "story" and pick.series:
        bible = series.load_bible(ctx.paths, pick.series)
        job.state["episode"] = series.next_episode(ctx.paths, pick.series)
        job.state["language"] = bible.get("dialogue_language", "ml")
    else:
        job.state["language"] = (pick.topic or {}).get("language") or ctx.settings.get("language_default", default="en")
    if pick.topic is not None:
        _mark_topic_used(ctx, pick.topic, job.date)
    if active and not ready[0]:
        _series_notice(p, job, ready[1])
    job.tick(
        ctx.clock, "type", _checklist_text(ctx, "type"), f"{pick.type} {pick.product or ''}: " + "; ".join(pick.reasons)
    )
    job.set_stage(ctx.clock, "RESEARCH", f"type {pick.type}")
    p.note(job, f"type picked: {pick.type} {pick.product or ''}".strip())


def _mark_topic_used(ctx: Ctx, topic: dict[str, Any], job_date: str) -> None:
    data = read_json(ctx.paths.topics, default={})
    if not isinstance(data, dict):
        return
    for item in data.get("queue", []):
        if not item.get("used") and item.get("topic") == topic.get("topic") and item.get("type") == topic.get("type"):
            item["used"] = job_date
            break
    write_json(ctx.paths.topics, data)
    ctx.settings.data["queue"] = data.get("queue", [])


def _series_notice(p: Pass, job: Job, reason: str) -> None:
    week = parse_date(job.date).isocalendar()
    key = f"series-waiting-{week[0]}-w{week[1]}"
    if "voice" in reason:
        body = (
            f"The story series is waiting: {reason}.\nA voice test email with samples is sent automatically; "
            "reply to it with VOICES ... to approve Malayalam voices. Skill, product and brand videos continue."
        )
        purpose = "voice_needed"
    else:
        body = (
            f"The story series is waiting: {reason}.\nFollow ipad/extract_refs.md to add clean face frames of "
            "the main characters from Parts 1-2. Skill, product and brand videos continue meanwhile."
        )
        purpose = "refs_needed"
    queue_email(job, purpose, subject(p, job, "story series waiting"), body, key=key)


def do_research(p: Pass, job: Job) -> None:
    if not job.checklist_ticked("research"):
        ask(p, job, "research")
        return
    problems = gate.gate_problems(job, p.ctx.paths, p.ctx.session, "research")
    if problems:
        if needs_ack(p.ctx, job):
            job.state["blocked"] = None  # not blocked: the playbook_ack task below unblocks it this run
            ask(p, job, "playbook_ack", creative=False)
        else:
            job.state["blocked"] = "playbook gate: " + "; ".join(problems)
        return
    job.state["blocked"] = None
    job.set_stage(p.ctx.clock, "SCRIPT", "research done, playbook gate passed")


def do_script(p: Pass, job: Job) -> None:
    ask(p, job, "script")


def do_shotlist(p: Pass, job: Job) -> None:
    ask(p, job, "shotlist")


# --------------------------------------------------------------------------- REFS: release the shots to the iPad
def do_refs(p: Pass, job: Job) -> None:
    ctx = p.ctx
    ok, why = capabilities.real_motion(ctx.caps)
    if not ok:
        job.state["blocked"] = why
        queue_email(
            job,
            "notice",
            subject(p, job, "iPad probe needed"),
            f"No video can be generated yet: {why}.\nOn the iPad: open Draw Things, start the API "
            "server, then run probe.js in Scriptable (see ipad/SHORTCUTS_SETUP.md).",
            key="probe-needed",
        )
        return
    brand_problems = ctx.brand.problems()
    if brand_problems:
        job.state["blocked"] = "; ".join(brand_problems)
        return
    job.tick(
        ctx.clock, "brand", _checklist_text(ctx, "brand"), f"{len(ctx.brand.palette)} palette colours; fonts present"
    )
    shotlist = read_json(job.dir / "shotlist.json")
    ref_specs, missing = _refs_plan(ctx, job, shotlist)
    if missing:
        job.state["blocked"] = "characters without reference images or a reference description: " + ", ".join(missing)
        return
    job.tick(
        ctx.clock,
        "refs",
        _checklist_text(ctx, "refs"),
        f"{len(ref_specs)} reference sheets to generate first" if ref_specs else "existing reference images",
    )
    problems = gate.gate_problems(job, ctx.paths, ctx.session, "generation")
    if problems:
        if needs_ack(ctx, job):
            # Clear the stale reason (e.g. the old "run probe.js" one): the run must not read the job as blocked
            # and stop; answering the playbook_ack task below is what lets the shots go to the iPad.
            job.state["blocked"] = None
            ask(p, job, "playbook_ack", creative=False)
        else:
            job.state["blocked"] = "pre-generation checklist: " + "; ".join(problems)
        return
    if p.svc.releases is None:
        job.state["blocked"] = "AUTOPILOT_GITHUB_TOKEN is not set in the cloud environment (TAB_SETUP.md step 5)"
        return
    job.state["blocked"] = None
    rel = p.svc.releases.ensure_release(
        f"clips-{job.date}", draft=True, body="iPad keyframes and clips (pruned after 14 days)"
    )
    meta: dict[str, Any] = {"clips_tag": f"clips-{job.date}", "clips_release_id": rel.get("id")}
    if not shotlib.load_shots(job.dir):
        _create_shots(p, job, shotlist, ref_specs)
    write_json(
        job.dir / "job.json",
        {
            "job": job.date,
            "type": job.state["type"],
            "deadline": job.state["deadline"],
            **meta,
        },
    )
    job.set_stage(ctx.clock, "WAIT_IPAD", "shots released to the iPad")
    p.note(job, "shots released to the iPad")


def _with_look(spec: dict[str, Any]) -> dict[str, Any]:
    """Owner rule (2026-12-13): realistic live-action video only. Adds the look words to what goes to the iPad."""
    spec = dict(spec)
    spec["negative_prompt"] = ensure_negative(str(spec.get("negative_prompt", "")))
    if isinstance(spec.get("keyframe"), dict):
        spec["keyframe"] = {**spec["keyframe"], "prompt": ensure_realism(str(spec["keyframe"].get("prompt", "")))}
    if isinstance(spec.get("motion"), dict) and spec["motion"].get("prompt"):
        spec["motion"] = {**spec["motion"], "prompt": ensure_realism(str(spec["motion"]["prompt"]), motion=True)}
    return spec


def _ref_sources(ctx: Ctx, job: Job, characters: list[str]) -> list[dict[str, Any]]:
    name = job.state.get("series")
    out: list[dict[str, Any]] = []
    for character in characters:
        files = series.character_refs(ctx.paths, name, character) if name else []
        if files:
            out.append({"type": "repo", "path": files[0], "character": character})
        else:
            out.append({"type": "shot", "shot": f"ref-{_slug(character)}", "character": character})
    return out


def _refs_plan(ctx: Ctx, job: Job, shotlist: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    name = job.state.get("series")
    sheets = {r["character"]: r for r in shotlist.get("refs_needed", [])}
    if name:
        # series characters without a reference image: a sheet from the bible's locked description
        sheets = {
            **sheets,
            **{
                c: {"character": c, "description": d} for c, d in series.character_descriptions(ctx.paths, name).items()
            },
        }
    specs: list[dict[str, Any]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for shot in shotlist["shots"]:
        for character in shot["characters"]:
            if character in seen:
                continue
            seen.add(character)
            if name and series.character_refs(ctx.paths, name, character):
                continue
            if character in sheets:
                specs.append(
                    {
                        "id": f"ref-{_slug(character)}",
                        "character": character,
                        "keyframe": {
                            "mode": "txt2img",
                            "prompt": (
                                "photorealistic character reference photo sheet of one original fictional person, "
                                "front view, three-quarter view and side view side by side, soft even light, plain "
                                f"light background: {sheets[character]['description']}"
                            ),
                            "refs": [],
                        },
                        "negative_prompt": ensure_negative("real celebrity, famous person, text"),
                        "tier": "ref",
                        "characters": [character],
                    }
                )
            else:
                missing.append(character)
    return specs, missing


def _create_shots(p: Pass, job: Job, shotlist: dict[str, Any], ref_specs: list[dict[str, Any]]) -> None:
    ctx = p.ctx
    caps = ctx.caps
    script = read_json(job.dir / "script.json")
    purposes = {b["id"]: b["purpose"] for b in script["beats"]}
    order = 0
    for spec in ref_specs:
        spec = {**_with_look(spec), "keyframe_gen": capabilities.keyframe_settings(caps, "txt2img")}
        shot = shotlib.new_shot(job.date, spec, order, kind="ref", seed=shotlib.new_seed(p.svc.rng))
        shot["priority"] = 0
        shotlib.save_shot(job.dir, shot, ctx.clock)
        order += 1
    t = 0.0
    for spec in shotlist["shots"]:
        spec = _with_look(spec)
        spec["ref_sources"] = _ref_sources(ctx, job, spec["characters"])
        spec["depends_on"] = [s["shot"] for s in spec["ref_sources"] if s["type"] == "shot"]
        spec["keyframe_gen"] = capabilities.keyframe_settings(caps, spec["keyframe"]["mode"])
        shot = shotlib.new_shot(job.date, spec, order, kind="clip", seed=shotlib.new_seed(p.svc.rng))
        shot["gen"] = capabilities.gen_settings(caps, spec["tier"], int(spec["gen_frames"]))
        purpose = purposes.get(spec["beat_id"], "")
        shot["priority"] = 1 if t < HOOK_S else 2 if purpose in ("climax", "payoff") else 3
        t += float(spec["duration_edit_s"])
        shotlib.save_shot(job.dir, shot, ctx.clock)
        order += 1


# --------------------------------------------------------------------------- WAIT_IPAD
def do_wait_ipad(p: Pass, job: Job) -> None:
    ctx = p.ctx
    stale = timedelta(minutes=float(ctx.settings.get("deadline", "stale_running_min", default=50)))
    recovered = shotlib.recover_stale(job.dir, ctx.clock, stale)
    if recovered:
        p.note(job, f"crashed shots back to pending: {recovered}")
    _apply_reangles(p, job)
    _apply_replans(p, job)
    shots = shotlib.load_shots(job.dir)
    for shot in shots.values():
        if shot["status"] == "needs_reangle":
            ask(
                p,
                job,
                "reangle",
                {
                    "shot_id": shot["id"],
                    "old_camera": shot["plan"]["motion"]["camera"],
                    "old_prompt": shot["plan"]["keyframe"]["prompt"],
                    "notes": [n["note"] for n in shot.get("qa_notes", [])][-3:],
                },
            )
            break
    if p.can_do_heavy(120) and p.svc.releases is not None:
        _ingest(p, job, shots)
        shots = shotlib.load_shots(job.dir)
        _keep_series_refs(p, job, shots)
    live = [s for s in shots.values() if s["kind"] == "clip" and s["status"] != "cancelled"]
    if live and all(s["status"] == "done" and s.get("motion_ok") for s in live):
        job.set_stage(ctx.clock, "VOICE", "every clip is in and passed the real-motion check")
        return
    _ladder(p, job, shots)


def _keep_series_refs(p: Pass, job: Job, shots: dict[str, dict[str, Any]]) -> None:
    """A reference sheet made for a series character is kept in the series' refs/ folder, so every later
    episode starts from the same face."""
    name = job.state.get("series")
    if not name or p.svc.releases is None:
        return
    folder = series.series_dir(p.ctx.paths, name) / "refs"
    for shot in shots.values():
        key = (shot.get("result") or {}).get("keyframe") or {}
        if shot.get("kind") != "ref" or shot.get("status") != "done" or not key.get("asset_id"):
            continue
        for character in shot.get("plan", {}).get("characters", []):
            if series.character_refs(p.ctx.paths, name, character):
                continue
            suffix = Path(str(key.get("name", ""))).suffix.lower()
            suffix = suffix if suffix in series.IMAGE_SUFFIXES else ".png"
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / f"{_slug(character)}-generated-{job.date}{suffix}"
            p.svc.releases.download(key["asset_id"], dest)
            p.note(job, f"kept the reference sheet of {character} for later episodes ({dest.name})")


def _apply_reangles(p: Pass, job: Job) -> None:
    ctx = p.ctx
    changes: dict[str, Any] = job.state.get("reangles", {})
    for shot_id in list(changes):
        change = changes.pop(shot_id)
        shot = shotlib.load_shots(job.dir).get(shot_id)
        if shot is None:
            continue
        plan = dict(shot["plan"])
        plan["keyframe"] = {**plan["keyframe"], **change["keyframe"]}
        plan["motion"] = change["motion"]
        shot["plan"] = _with_look(plan)
        shot["escalation"] = "reangled"
        shot["status"] = "pending"
        shot["result"] = None
        shot.pop("motion_ok", None)
        shot["history"].append(
            {"at": iso(ctx.clock.now()), "by": "cloud", "event": "reangled", "why": change["why"][:200]}
        )
        shotlib.save_shot(job.dir, shot, ctx.clock)
        p.note(job, f"{shot_id}: new camera angle")


def _apply_replans(p: Pass, job: Job) -> None:
    ctx = p.ctx
    for replan in job.state.pop("replans", []) or []:
        shots = shotlib.load_shots(job.dir)
        if not all(shots.get(i, {}).get("status") == "pending" for i in replan["replace"]):
            job.log(ctx.clock, "replan_skipped", reason="a replaced shot had already started")
            continue
        order = max((int(s.get("order", 0)) for s in shots.values()), default=0) + 1
        for sid in replan["replace"]:
            old = shots[sid]
            old["status"] = "cancelled"
            shotlib.save_shot(job.dir, old, ctx.clock)
        _rewrite_shotlist(job, replan)
        for spec in replan["shots"]:
            spec = _with_look(spec)
            spec["ref_sources"] = _ref_sources(ctx, job, spec["characters"])
            spec["depends_on"] = [s["shot"] for s in spec["ref_sources"] if s["type"] == "shot"]
            spec["keyframe_gen"] = capabilities.keyframe_settings(ctx.caps, spec["keyframe"]["mode"])
            shot = shotlib.new_shot(job.date, spec, order, seed=shotlib.new_seed(p.svc.rng))
            shot["gen"] = capabilities.gen_settings(ctx.caps, "fast", int(spec["gen_frames"]))
            shot["escalation"] = "speed"
            shot["priority"] = 3
            shotlib.save_shot(job.dir, shot, ctx.clock)
            order += 1
        p.note(job, f"re-planned {replan['replace']} into {[s['id'] for s in replan['shots']]}")


def _rewrite_shotlist(job: Job, replan: dict[str, Any]) -> None:
    shotlist = read_json(job.dir / "shotlist.json")
    out: list[dict[str, Any]] = []
    inserted = False
    for shot in shotlist["shots"]:
        if shot["id"] in replan["replace"]:
            if not inserted:
                out.extend(replan["shots"])
                inserted = True
            continue
        out.append(shot)
    shotlist["shots"] = out
    write_json(job.dir / "shotlist.json", shotlist)


def _ingest(p: Pass, job: Job, shots: dict[str, dict[str, Any]]) -> None:
    """Download each newly finished clip and run the real-motion check; failures go back to the iPad."""
    ctx = p.ctx
    assert p.svc.releases is not None
    qa = ctx.settings.get("qa", default={})
    work = work_dir(p, job)
    for shot in shots.values():
        if shot["kind"] != "clip" or shot["status"] != "done" or shot.get("motion_ok") is not None:
            continue
        if not p.can_do_heavy(90):
            return
        try:
            clip = fetch_clip(p.svc.releases, shot, work)
            stats = motion.measure(clip, noise_db=float(qa.get("freeze_noise_db", -50)))
        except (ClipError, FFError) as exc:
            shotlib.send_back(job.dir, shot, ctx.clock, f"unusable clip: {exc}", p.svc.rng, strategy="new_seed")
            p.note(job, f"{shot['id']}: unusable clip, sent back")
            continue
        verdict = motion.judge(
            stats,
            hold=bool(shot["plan"].get("hold")),
            threshold=float(qa.get("motion_min_mean_diff", 0.6)),
            freeze_max=float(qa.get("freeze_max_s", 1.0)),
        )
        fresh = shotlib.load_shots(job.dir)[shot["id"]]
        if verdict.ok:
            fresh["motion_ok"] = True
            fresh["motion"] = {**verdict.stats, "fps": _clip_fps(clip)}
            fresh["history"].append({"at": iso(ctx.clock.now()), "by": "cloud", "event": "motion_ok", **verdict.stats})
            shotlib.save_shot(job.dir, fresh, ctx.clock)
        else:
            strategy = shotlib.send_back(
                job.dir, fresh, ctx.clock, "real-motion check: " + "; ".join(verdict.reasons), p.svc.rng
            )
            p.note(job, f"{shot['id']}: failed the real-motion check -> {strategy}")


def _ladder(p: Pass, job: Job, shots: dict[str, dict[str, Any]]) -> None:
    ctx = p.ctx
    last_ok, status = ipad_seen(ctx)
    decision = deadline.decide(
        deadline.LadderInput(
            now=ctx.clock.now(),
            deadline=job.deadline,
            shots=shots,
            caps=ctx.caps,
            ipad_last_seen=last_ok,
            ipad_status=status,
            settings=dict(ctx.settings.get("deadline", default={})),
            modal_ready=p.svc.modal_ready,
        )
    )
    ladder = job.state["ladder"]
    if decision.level != ladder.get("level") or not ladder["log"]:
        ladder["log"].append({"at": iso(ctx.clock.now()), **decision.as_log()})
        del ladder["log"][:-40]
        ladder["level"] = decision.level
        p.note(job, f"deadline ladder level {decision.level}: {decision.reason}")
    if "speed_up_standard" in decision.actions:
        _speed_up(p, job, shots)
    if "replan_fewer_longer" in decision.actions and not job.state.get("replan_asked"):
        candidates = sorted(
            s["id"]
            for s in shots.values()
            if s["kind"] == "clip" and s["tier"] == "standard" and s["status"] == "pending"
        )
        if ask(p, job, "replan", {"candidates": candidates}):
            job.state["replan_asked"] = iso(ctx.clock.now())
    if "late_email" in decision.actions:
        _late(p, job, decision.reason, decision.predicted_finish)


def _speed_up(p: Pass, job: Job, shots: dict[str, dict[str, Any]]) -> None:
    ctx = p.ctx
    fast = capabilities.tier_model(ctx.caps, "fast")
    if not fast:
        return
    for shot in shots.values():
        if shot["kind"] != "clip" or shot["tier"] != "standard" or shot["status"] != "pending":
            continue
        if shot["escalation"] == "speed":
            continue
        frames = capabilities.fast_frames(float(shot["plan"]["duration_edit_s"]), int(fast.get("fps", 16)))
        shot["gen"] = capabilities.gen_settings(ctx.caps, "fast", min(frames, int(shot["plan"]["gen_frames"])))
        shot["escalation"] = "speed"
        shot["history"].append({"at": iso(ctx.clock.now()), "by": "cloud", "event": "speed_up_standard"})
        shotlib.save_shot(job.dir, shot, ctx.clock)


def padded_eta(now: datetime, predicted: datetime, missed: int) -> datetime:
    """An ETA we can keep: after each missed ETA the remaining time is stretched (x2, x3 ...), then rounded up to
    the next full hour, so one slip does not turn into a new "late" email every few hours."""
    stretched = now + max(predicted - now, timedelta(0)) * (1 + max(0, missed))
    return stretched.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def _late(p: Pass, job: Job, reason: str, eta: datetime) -> None:
    late = job.state["late"]
    if any(e.get("purpose") == "late" for e in job.state.get("outbox", [])):
        return
    current = pending(job)
    if current and current.get("kind") == "email" and current.get("params", {}).get("purpose") == "late":
        return
    now = p.ctx.clock.now()
    missed = int(late.get("missed") or 0)
    if late.get("emailed_at") and late.get("eta"):
        last_sent = parse_iso(late["emailed_at"])
        previous = parse_iso(late["eta"])
        seen, _ = ipad_seen(p.ctx)
        if seen is None or seen <= last_sent:
            # nothing changed (the iPad is still away): at most one "still late" email per 12 hours
            if now - last_sent < timedelta(hours=12):
                return
        elif now < previous:
            # the iPad is back and the promised ETA has not passed: write again only if it moved 3 h or more LATER
            # (an earlier finish needs no email: the approval email arrives sooner)
            if (padded_eta(now, eta, missed) - previous).total_seconds() < 3 * 3600:
                return
        if now >= previous:
            missed += 1  # the ETA we promised has passed: the next one is more cautious
    eta = padded_eta(now, eta, missed)
    if queue_email(
        job,
        "late",
        subject(p, job, "video will be late"),
        approval.late_body(job.date, reason, eta),
        key=f"late-{iso(eta)[:13]}",
        eta=iso(eta),
        reason=reason,
    ):
        late["missed"] = missed
        p.note(job, f"late email queued (ETA {iso(eta)})")


def late_check(p: Pass, job: Job) -> None:
    """Outside WAIT_IPAD (which has the ladder): still in production 4 h before the deadline -> late email."""
    if job.stage not in PRODUCTION or job.stage == "WAIT_IPAD":
        return
    now = p.ctx.clock.now()
    margin = timedelta(hours=float(p.ctx.settings.get("deadline", "modal_margin_h", default=4)))
    if now < job.deadline - margin:
        return
    blocked = job.state.get("blocked")
    if blocked:
        # waiting for the owner: one late email per problem (no new email every time a guessed ETA passes)
        digest = hashlib.sha256(str(blocked).encode("utf-8")).hexdigest()[:10]
        queue_email(
            job,
            "late",
            subject(p, job, "video will be late"),
            f"Video will be late: {blocked}.\n"
            "ETA: about 3 hours after the problem is fixed and you reply (see the earlier email for what is needed).\n\n"
            "Nothing is faked and nothing is posted without your APPROVE. Tomorrow's job waits until this one "
            f"is delivered or rejected.\nJob: {job.date}",
            key=f"late-blocked-{digest}",
            reason=str(blocked),
        )
        return
    reason = f"still at the {job.stage} step"
    _late(p, job, reason, max(now + timedelta(hours=3), job.deadline + timedelta(hours=2)))


# --------------------------------------------------------------------------- VOICE -> EDIT -> QA (one heavy step)
RENDER_CRASHES = 3


def _block_edit(p: Pass, job: Job, why: str, subject_text: str, body: str, key: str) -> None:
    """Stop re-rendering until the owner answers REGEN (try again) or REJECT (drop the day)."""
    edit = job.state["edit"]
    edit["tech_blocked"] = True
    edit["blocked_at"] = iso(p.ctx.clock.now())
    job.state["blocked"] = why
    job.state["approval"].pop("reply", None)
    queue_email(
        job,
        "notice",
        subject(p, job, subject_text),
        body + f"\n\nNothing was posted. After fixing the cause reply   REGEN {job.date}   to try again, or   "
        f"REJECT {job.date}   to skip this day (or use autopilot_reject / autopilot_approve in studio-mcp).",
        key=key,
    )


def _blocked_owner_action(p: Pass, job: Job) -> None:
    ctx = p.ctx
    edit = job.state["edit"]
    appr = job.state["approval"]
    since = str(edit.setdefault("blocked_at", iso(ctx.clock.now())))
    decision: tuple[str, str] | None = None
    local = read_json(job.dir / "approval.json", default=None)
    if isinstance(local, dict) and local.get("decision") in ("REGEN", "REJECT"):
        try:
            stamp = parse_iso(str(local.get("at", "")))
        except ValueError:
            stamp = None
        if stamp is not None and stamp > parse_iso(since):
            decision = (str(local["decision"]), str(local.get("note", "")))
    reply = appr.get("reply")
    if decision is None and reply and reply.get("command") in ("REGEN", "REJECT"):
        decision = (str(reply["command"]), str(reply.get("note", "")))
    if decision is not None:
        appr.pop("reply", None)
        command, note = decision
        if command == "REJECT":
            job.set_stage(ctx.clock, "REJECTED", f"owner rejected while blocked: {note[:200]}")
            return
        for key in ("tech_blocked", "blocked_at", "render_crashes", "tech_retries", "lengthen_rounds"):
            edit.pop(key, None)
        job.state["blocked"] = None
        job.log(ctx.clock, "unblocked", by="owner", note=note[:200])
        p.note(job, "owner sent REGEN; editing again")
        return
    if pending(job):
        return
    last = appr.get("last_checked")
    if last is None or ctx.clock.now() - parse_iso(last) >= GMAIL_EVERY:
        tag = str(ctx.settings.get("email", "subject_tag", default="[Rocduert Autopilot]"))
        ask(
            p,
            job,
            "gmail_check",
            {"query": f'subject:"{tag} {job.date}" newer_than:14d', "since": since},
            creative=False,
        )


def do_render(p: Pass, job: Job) -> None:
    if job.state["edit"].get("tech_blocked"):
        _blocked_owner_action(p, job)
        return
    if not p.can_do_heavy(600):
        return
    try:
        _render(p, job)
    except VoiceRateLimited as exc:
        # the free voice said "not now": the lines made so far are cached; carry on in a later hour (no crash count)
        if job.stage != "EDIT":
            job.set_stage(p.ctx.clock, "EDIT", "voice free-tier limit; retry next pass")
        p.note(job, str(exc))
        return
    except HEAVY_ERRORS as exc:
        edit = job.state["edit"]
        edit["render_crashes"] = int(edit.get("render_crashes", 0)) + 1
        if edit["render_crashes"] >= RENDER_CRASHES:
            _block_edit(
                p,
                job,
                f"the editor failed {edit['render_crashes']} times: {str(exc)[:300]}",
                "editor problem needs a look",
                f"Rendering the video for {job.date} failed {edit['render_crashes']} times in a row.\n"
                f"Last error: {str(exc)[:600]}",
                key=f"render-crash-{job.state['qa'].get('rounds', 0)}",
            )
        if job.stage != "EDIT":
            job.set_stage(p.ctx.clock, "EDIT", "render failed; retry next pass")
        raise


def _render(p: Pass, job: Job) -> None:
    ctx = p.ctx
    assert p.svc.releases is not None, "rendering needs the releases service"
    work = work_dir(p, job)
    script = read_json(job.dir / "script.json")
    kind = str(job.state["type"])
    shots = shotlib.load_shots(job.dir)
    opts = job.state["edit"]
    drop = set(opts.get("drop_shots", []))
    full_list = read_json(job.dir / "shotlist.json")
    usable = [s for s in full_list["shots"] if shots.get(s["id"], {}).get("status") == "done" and s["id"] not in drop]
    shotlist = {**full_list, "shots": usable}
    clips = {s["id"]: fetch_clip(p.svc.releases, shots[s["id"]], work) for s in usable}
    motion_info: dict[str, dict[str, Any]] = {}
    for sid, clip in clips.items():
        stats = motion.measure(clip)
        motion_info[sid] = {"diffs": stats.diffs, "fps": _clip_fps(clip), "duration": stats.duration}

    job.set_stage(ctx.clock, "VOICE", "rendering voice")
    tempo = float(opts.get("voice_tempo", 1.0))
    cache = ReleaseLineCache(p.svc.releases, f"clips-{job.date}")
    manifest = render_voice(ctx.paths, ctx.settings, p.svc.voice_bank(), script, kind, work, tempo=tempo, cache=cache)
    write_json(job.dir / "voice.json", manifest)
    job.state["voice"] = {"lines": len(manifest["lines"]), "voices": manifest["voices"]}
    job.set_stage(ctx.clock, "EDIT", "voice ready")

    fps = 24 if kind == "story" else 30
    full_needed = float(script["duration_s"]) + endcard_seconds(kind) > reel_range(ctx)[1] + 0.5
    cuts = ["reel", "full"] if full_needed else ["reel"]
    keywords = {w.strip(".,!?").lower() for w in str(script["hook"].get("on_screen_text", "")).split() if len(w) > 4}
    renders: dict[str, dict[str, Any]] = {}
    plans = {}
    for cut in cuts:
        try:
            plans[cut] = planlib.build(cut, kind, script, shotlist, clips, motion_info, manifest, work / "voice", fps)
        except planlib.PlanError as exc:
            _speech_too_long(p, job, str(exc), usable, shots, motion_info)
            return
    for cut, cut_plan in plans.items():
        renders[cut] = render_cut(
            cut_plan,
            brand=ctx.brand,
            assets=ctx.paths.assets,
            fonts=ctx.paths.fonts,
            work=work,
            dest=work / "renders" / f"{job.date}-{cut}.mp4",
            kind=kind,
            title=str(script["title"]),
            profile=p.svc.profile,
            keywords=keywords,
            seed=job.date,
            options=opts,
        )
    _qa_and_upload(p, job, script, usable, shots, clips, renders, work)


MAX_VOICE_TEMPO = 1.08
MAX_LENGTHEN_ROUNDS = 3


def _speech_too_long(
    p: Pass,
    job: Job,
    why: str,
    usable: list[dict[str, Any]],
    shots: dict[str, dict[str, Any]],
    motion_info: dict[str, dict[str, Any]],
) -> None:
    """Speech needs more time than the footage gives. Fix 1: speak up to 8 % faster. Fix 2: regenerate the
    shots with the least spare footage as longer real-motion clips (more frames). Never a freeze or a slow-down."""
    ctx = p.ctx
    edit = job.state["edit"]
    tempo = float(edit.get("voice_tempo", 1.0))
    if tempo < MAX_VOICE_TEMPO - 1e-6:
        edit["voice_tempo"] = round(min(MAX_VOICE_TEMPO, tempo + 0.04), 2)
        job.log(ctx.clock, "speech_faster", tempo=edit["voice_tempo"], why=why[:200])
        p.note(job, f"speech longer than footage: voice tempo {edit['voice_tempo']}")
        p.failed.add(job.date)
        return
    rounds = int(edit.get("lengthen_rounds", 0)) + 1
    edit["lengthen_rounds"] = rounds
    slack = sorted(usable, key=lambda s: float(motion_info[s["id"]]["duration"]) - float(s["duration_edit_s"]))
    longer: list[str] = []
    shotlist = read_json(job.dir / "shotlist.json")
    by_id = {s["id"]: s for s in shotlist["shots"]}
    for spec in slack[: max(2, len(slack) // 2)]:
        frames = int(spec["gen_frames"])
        target = min(121, ((int(frames * 1.3) + 3) // 4) * 4 + 1)
        if target <= frames:
            continue
        shot = shots[spec["id"]]
        by_id[spec["id"]]["gen_frames"] = target
        shot["plan"]["gen_frames"] = target
        shot.setdefault("gen", {}).setdefault("params", {})["num_frames"] = target
        shot.update({"status": "pending", "result": None})
        shot.pop("motion_ok", None)
        shot["history"].append({"at": iso(ctx.clock.now()), "by": "cloud", "event": "longer_clip", "frames": target})
        shotlib.save_shot(job.dir, shot, ctx.clock)
        longer.append(spec["id"])
    if not longer or rounds > MAX_LENGTHEN_ROUNDS:
        _block_edit(
            p,
            job,
            f"speech is longer than the footage and no shot can be made longer: {why[:200]}",
            "script too long for the footage",
            f"The voice-over for {job.date} needs more time than the generated footage gives, even after "
            f"faster speech and {rounds - 1} rounds of longer clips.\n{why[:400]}",
            key=f"plan-short-{rounds}",
        )
        p.failed.add(job.date)
        return
    write_json(job.dir / "shotlist.json", shotlist)
    job.set_stage(ctx.clock, "WAIT_IPAD", f"speech longer than footage: longer clips for {longer}")
    p.note(job, f"longer clips requested for {longer}")


def _qa_and_upload(
    p: Pass,
    job: Job,
    script: dict[str, Any],
    usable: list[dict[str, Any]],
    shots: dict[str, dict[str, Any]],
    clips: dict[str, Path],
    renders: dict[str, dict[str, Any]],
    work: Path,
) -> None:
    ctx = p.ctx
    assert p.svc.releases is not None
    kind = str(job.state["type"])
    brand = ctx.brand
    hero = next((s for s in usable if s["tier"] == "hero"), usable[0])
    key = fetch_keyframe(p.svc.releases, shots[hero["id"]], work)
    source = key if key is not None else _frame_from(clips[hero["id"]], work)
    words = [w for w in str(script["title"]).split() if len(w) > 2]
    thumb = thumbnail(
        brand,
        source,
        str(script["title"]),
        max(words, key=len) if words else None,
        ctx.paths.fonts,
        work,
        work / "renders" / f"{job.date}-thumbnail.jpg",
    )
    caption = job.state["edit"].get("caption_override") or post.caption(script, brand.data)
    qa_cfg = ctx.settings.get("qa", default={})
    qa_dir = job.dir / "qa"
    shutil.rmtree(qa_dir, ignore_errors=True)
    reports: list[dict[str, Any]] = []
    sheets: list[str] = []
    lo, hi = lengths(ctx, kind)
    narrated = kind != "story"
    for cut, info in renders.items():
        rep = technical.check_cut(
            info["file"],
            cut=cut,
            duration_range=reel_range(ctx) if cut == "reel" else (lo, hi + endcard_seconds(kind)),
            qa=qa_cfg,
            shot_spans=info["spans"],
            hold_spans=info["holds"],
            narration_stem=info["voice_stem"] if narrated else None,
            narration_span=info["voice_span"] if narrated else None,
            graphics_colours=set(info["colours"]) | set(thumb["colours"]),
            palette=brand.palette,
            expect_size=(p.svc.profile.width, p.svc.profile.height),
            disclosure=str(brand.data["disclosure"]),
        )
        reports.append(rep.as_dict())
        made = contact.make(info["file"], info["spans"], qa_dir, cut, work / "sheets")
        sheets += [ctx.rel(x) for x in [*made["hook"], *made["sheets"]]]
    cap_problems = post.problems(caption, brand.data)
    passed = all(r["passed"] for r in reports) and not cap_problems
    render_id = secrets.token_hex(4)
    edit = job.state["edit"]
    edit["renders"] = {
        cut: {
            "name": info["file"].name,
            "sha256": info["sha256"],
            "duration": round(info["duration"], 2),
            "spans": info["spans"],
        }
        for cut, info in renders.items()
    }
    edit["thumbnail"] = {"name": thumb["file"].name, "sha256": thumb["sha256"]}
    edit["caption"] = caption
    edit["render_id"] = render_id
    failed = [f"{r['cut']}: {c['name']}: {c['detail']}" for r in reports for c in r["checks"] if not c["ok"]]
    failed += [f"caption: {x}" for x in cap_problems]
    summary = "; ".join(failed) or "all technical checks pass"
    job.state["qa"]["technical"] = {
        "passed": passed,
        "reports": reports,
        "caption_problems": cap_problems,
        "summary": summary,
        "motion_summary": f"{len(clips)} shots, each passed the real-motion check (freezedetect + frame difference)",
    }
    job.state["qa"]["rounds"] = int(job.state["qa"].get("rounds", 0)) + 1
    job.state["qa"].pop("visual", None)
    write_json(
        qa_dir / "report.json",
        {"render_id": render_id, "technical": reports, "caption": caption, "caption_problems": cap_problems},
    )
    release = p.svc.releases.ensure_release(
        f"job-{job.date}", draft=True, body=f"Video for {job.date} (awaiting approval)"
    )
    for info in renders.values():
        p.svc.releases.upload(release, info["file"])
    p.svc.releases.upload(release, thumb["file"])
    edit["release"] = {"tag": f"job-{job.date}", "url": release.get("html_url", ""), "id": release.get("id")}
    edit["render_crashes"] = 0
    job.set_stage(ctx.clock, "QA", "cuts rendered and checked")
    if not passed:
        _technical_failure(p, job, reports, renders)
        return
    edit["tech_retries"] = 0
    params = {
        "sheets": sheets,
        "reports": [ctx.rel(qa_dir / "report.json")],
        "technical": summary,
        "min_score": int(qa_cfg.get("visual_min_score", 8)),
        "render_id": render_id,
    }
    job.state["qa"]["review_params"] = params
    ask(p, job, "qa_review", params)
    p.note(job, f"rendered {list(renders)}; technical QA passed; visual review asked")


def _frame_from(clip: Path, work: Path) -> Path:
    dest = work / "thumb-source.png"
    ff.run(["-ss", "0.8", "-i", clip, "-frames:v", "1", "-y", dest])
    return dest


SHOT_CHECKS = ("frozen segments", "black frames", "repeated identical shots")


def _technical_failure(p: Pass, job: Job, reports: list[dict[str, Any]], renders: dict[str, dict[str, Any]]) -> None:
    ctx = p.ctx
    shots = shotlib.load_shots(job.dir)
    blamed: set[str] = set()
    for rep in reports:
        info = renders[rep["cut"]]
        for check in rep["checks"]:
            if check["ok"] or check["name"] not in SHOT_CHECKS:
                continue
            for sid, start, end in info["spans"]:
                if re.search(rf"\b{re.escape(sid)}\b", check["detail"]) or _overlaps(check["detail"], start, end):
                    blamed.add(sid)
    summary = job.state["qa"]["technical"]["summary"]
    if blamed:
        for sid in sorted(blamed):
            if sid in shots:
                shotlib.send_back(job.dir, shots[sid], ctx.clock, f"technical QA: {summary[:200]}", p.svc.rng)
        job.set_stage(ctx.clock, "WAIT_IPAD", f"technical QA failed in shots {sorted(blamed)}")
        p.note(job, f"technical QA failed; shots {sorted(blamed)} back to the iPad")
        return
    tries = int(job.state["edit"].get("tech_retries", 0)) + 1
    job.state["edit"]["tech_retries"] = tries
    if tries >= TECH_RETRIES:
        _block_edit(
            p,
            job,
            "technical QA keeps failing: " + summary[:300],
            "QA problem needs a look",
            f"The video for {job.date} failed the technical QA {tries} times:\n{summary}\n"
            "Details: the job's qa/report.json.",
            key=f"tech-qa-blocked-{job.state['qa']['rounds']}",
        )
    job.set_stage(ctx.clock, "EDIT", "technical QA failed; re-edit")
    p.note(job, "technical QA failed: " + summary[:200])


def _overlaps(detail: str, start: float, end: float) -> bool:
    for a, b in re.findall(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*s", detail):
        if float(a) < end and float(b) > start:
            return True
    return False


def do_qa(p: Pass, job: Job) -> None:
    ctx = p.ctx
    qa = job.state["qa"]
    visual = qa.get("visual")
    edit = job.state["edit"]
    if visual is None or visual.get("render_id") != edit.get("render_id"):
        params = qa.get("review_params")
        if params and params.get("render_id") == edit.get("render_id"):
            ask(p, job, "qa_review", params)
        elif not pending(job):
            job.set_stage(ctx.clock, "EDIT", "no review for the current render; render again")
        return
    if visual["passed"] and qa.get("technical", {}).get("passed"):
        _request_approval(p, job)
        return
    if int(qa.get("rounds", 0)) >= MAX_QA_ROUNDS:
        job.state["blocked"] = f"visual QA failed {qa['rounds']} times"
        queue_email(
            job,
            "notice",
            subject(p, job, "QA keeps failing"),
            f"The video for {job.date} failed QA {qa['rounds']} times. Last review: {visual['summary'][:600]}",
            key=f"qa-rounds-{qa['rounds']}",
        )
    shots = shotlib.load_shots(job.dir)
    sent: list[str] = []
    for note in visual.get("shot_notes", []):
        shot = shots.get(note["shot_id"])
        if shot is None or note["fix"] == "none":
            continue
        strategy = shotlib.send_back(
            job.dir, shot, ctx.clock, f"visual QA: {note['problem']}", p.svc.rng, strategy=note["fix"]
        )
        sent.append(f"{shot['id']}:{strategy}")
    for item in visual.get("edit_issues", []):
        _edit_fix(edit, item["fix"], item.get("shot_id"))
    qa["history"].append(
        {
            "at": iso(ctx.clock.now()),
            "scores": visual["scores"],
            "sent_back": sent,
            "edit": [i["fix"] for i in visual.get("edit_issues", [])],
        }
    )
    qa.pop("visual", None)
    qa.pop("review_params", None)
    target = "WAIT_IPAD" if sent else "EDIT"
    job.set_stage(ctx.clock, target, "visual QA failed: " + (", ".join(sent) if sent else "re-edit"))
    p.note(job, f"visual QA failed -> {target}")


def _edit_fix(edit: dict[str, Any], fix: str | None, shot_id: str | None = None) -> bool:
    """The closed set of automatic edit fixes. Returns False for anything else."""
    if fix == "music_louder":
        edit["music_gain"] = round(min(2.0, float(edit.get("music_gain", 1.0)) * 1.3), 3)
    elif fix == "music_quieter":
        edit["music_gain"] = round(max(0.3, float(edit.get("music_gain", 1.0)) / 1.3), 3)
    elif fix == "captions_higher":
        edit["caption_raise"] = min(400, int(edit.get("caption_raise", 0)) + 80)
    elif fix == "captions_shorter":
        edit["caption_chars"] = max(16, int(edit.get("caption_chars", 30)) - 6)
    elif fix == "drop_shot" and shot_id:
        edit.setdefault("drop_shots", []).append(shot_id)
    else:
        return False
    return True


def _request_approval(p: Pass, job: Job) -> None:
    ctx = p.ctx
    edit = job.state["edit"]
    files = [{"label": f"{cut} cut", "name": r["name"], "sha256": r["sha256"]} for cut, r in edit["renders"].items()]
    files.append({"label": "thumbnail", "name": edit["thumbnail"]["name"], "sha256": edit["thumbnail"]["sha256"]})
    post_cfg = {
        "caption": edit["caption"],
        "posting_time_ist": ctx.settings.get("publishing", "posting_time_ist", default="19:00"),
    }
    links = {"release": edit.get("release", {}).get("url", ""), "qa": ctx.rel(job.dir / "qa" / "report.json")}
    body = approval.approval_body(job.state, files, job.state["qa"], post_cfg, links)
    job.state["approval"] = {"files": files, "render_id": edit["render_id"]}
    job.state["blocked"] = None
    job.set_stage(ctx.clock, "AWAITING_APPROVAL", "QA passed")
    title = str(job.state.get("title", ""))[:60]
    queue_email(
        job, "approval", subject(p, job, f"APPROVE? {title}"), body, key=f"approval-{edit['render_id']}", files=files
    )
    p.note(job, "QA passed; approval email queued")


# --------------------------------------------------------------------------- AWAITING_APPROVAL
def do_awaiting(p: Pass, job: Job) -> None:
    ctx = p.ctx
    appr = job.state["approval"]
    decided = appr.get("decision")
    if decided and decided["command"] == "REGEN":
        if job.state.get("regens"):
            _apply_regens(p, job)
        else:
            ask(p, job, "regen", {"note": decided.get("note", "")})
        return
    if not appr.get("requested_at"):
        return
    decision = _owner_decision(ctx, job)
    if decision is not None:
        command, note = decision
        appr["decision"] = {"command": command, "note": note, "at": iso(ctx.clock.now())}
        p.note(job, f"owner replied {command}")
        if command == "APPROVE":
            job.set_stage(ctx.clock, "PUBLISHING", "owner approved")
        elif command == "REJECT":
            job.set_stage(ctx.clock, "REJECTED", f"owner rejected: {note[:200]}")
        else:
            ask(p, job, "regen", {"note": note})
        return
    if pending(job):
        return
    now = ctx.clock.now()
    last = appr.get("last_checked")
    if last is None or now - parse_iso(last) >= GMAIL_EVERY:
        tag = str(ctx.settings.get("email", "subject_tag", default="[Rocduert Autopilot]"))
        ask(
            p,
            job,
            "gmail_check",
            {"query": f'subject:"{tag} {job.date}" newer_than:14d', "since": appr["requested_at"]},
            creative=False,
        )
        return
    hours = list(ctx.settings.get("email", "reminder_hours_ist", default=[9, 18]))
    if approval.reminder_due(now, parse_iso(appr["requested_at"]), appr.get("reminders", []), hours):
        slot = approval.reminder_key(now, hours)
        queue_email(
            job,
            "reminder",
            subject(p, job, "reminder: waiting for your APPROVE"),
            f"The video for {job.date} is still waiting for your reply to the approval email:\n"
            f"  APPROVE {job.date}   or   REGEN {job.date} <what to change>   or   REJECT {job.date}\n"
            f"Files: {job.state['edit'].get('release', {}).get('url', '')}\nNothing is posted without APPROVE.",
            key=f"reminder-{slot}",
            slot=slot,
        )


def _owner_decision(ctx: Ctx, job: Job) -> tuple[str, str] | None:
    """APPROVE/REGEN/REJECT from the email reply, or from ``approval.json`` written by studio-mcp's tools.

    A studio-mcp APPROVE counts only when it names exactly the SHA-256 of every file sent for approval."""
    appr = job.state["approval"]
    files = {f["name"]: f["sha256"] for f in appr.get("files", [])}
    local = read_json(job.dir / "approval.json", default=None)
    if isinstance(local, dict) and local.get("decision") in ("APPROVE", "REGEN", "REJECT"):
        try:
            stamp = parse_iso(str(local.get("at", "")))
        except ValueError:
            stamp = None
        if stamp is not None and stamp > parse_iso(appr["requested_at"]):
            if local["decision"] != "APPROVE" or local.get("sha256") == files:
                return str(local["decision"]), str(local.get("note", ""))
    reply = appr.get("reply")
    if reply:
        return str(reply["command"]), str(reply.get("note", ""))
    return None


EDIT_NOTE_RULES = (
    (re.compile(r"music\b.*\b(louder|up|more)\b", re.I), "music_louder"),
    (re.compile(r"music\b.*\b(quieter|softer|lower|down|less)\b", re.I), "music_quieter"),
    (re.compile(r"caption.*\b(higher|up|raise)\b", re.I), "captions_higher"),
    (re.compile(r"caption.*\b(shorter|fewer|less)\b", re.I), "captions_shorter"),
)


def _apply_regens(p: Pass, job: Job) -> None:
    """Apply the REGEN plan: reshoot listed shots, map edit notes to the closed set of edit fixes, re-render."""
    ctx = p.ctx
    edit = job.state["edit"]
    reshoot: list[str] = []
    unmapped: list[str] = []
    for regen in job.state.pop("regens", []):
        shots = shotlib.load_shots(job.dir)
        for item in regen["reshoot"]:
            shot = shots.get(item["shot_id"])
            if shot is None:
                continue
            plan = dict(shot["plan"])
            if item.get("keyframe"):
                plan["keyframe"] = {**plan["keyframe"], **item["keyframe"]}
            if item.get("motion"):
                plan["motion"] = item["motion"]
            shot["plan"] = plan
            shot["seed_history"] = [*shot.get("seed_history", []), shot.get("seed")]
            shot["seed"] = shotlib.new_seed(p.svc.rng)
            shot["status"] = "pending"
            shot["result"] = None
            shot.pop("motion_ok", None)
            shot["history"].append(
                {"at": iso(ctx.clock.now()), "by": "cloud", "event": "owner_regen", "change": item["change"][:200]}
            )
            shotlib.save_shot(job.dir, shot, ctx.clock)
            reshoot.append(shot["id"])
        for note in regen["edit_notes"]:
            fix = next((f for rx, f in EDIT_NOTE_RULES if rx.search(note)), None)
            if not _edit_fix(edit, fix):
                unmapped.append(note)
        if regen.get("caption"):
            problems = post.problems(regen["caption"], ctx.brand.data)
            if problems:
                unmapped.append("caption not used: " + "; ".join(problems))
            else:
                edit["caption_override"] = regen["caption"]
    edit["owner_notes_not_automatic"] = unmapped
    job.state["approval"] = {}
    job.state["qa"].pop("visual", None)
    job.state["qa"].pop("review_params", None)
    edit["tech_retries"] = 0
    edit.pop("tech_blocked", None)
    target = "WAIT_IPAD" if reshoot else "EDIT"
    job.set_stage(ctx.clock, target, f"owner REGEN: reshoot {reshoot}" if reshoot else "owner REGEN: re-edit")
    p.note(job, f"REGEN applied -> {target}")


# --------------------------------------------------------------------------- PUBLISHING .. FINISHED
def do_publishing(p: Pass, job: Job) -> None:
    ctx = p.ctx
    pub = job.state["publish"]
    if pub.get("reported_at"):
        _finish_publish(p, job)
        return
    if pending(job) or not p.can_do_heavy(240):
        return
    if p.svc.releases is None or p.svc.media_host is None:
        job.state["blocked"] = "publishing needs GitHub access (AUTOPILOT_GITHUB_TOKEN with the media repo)"
        return
    edit = job.state["edit"]
    approved = {f["name"]: f["sha256"] for f in job.state["approval"]["files"]}
    release = p.svc.releases.ensure_release(edit["release"]["tag"], draft=True)
    assets = {a["name"]: a for a in p.svc.releases.list_assets(release)}
    folder = work_dir(p, job) / "publish"
    local: list[Path] = []
    for name, sha in approved.items():
        if name not in assets:
            job.state["blocked"] = f"approved file {name} is missing from the release"
            return
        dest = folder / name
        p.svc.releases.download(assets[name]["id"], dest)
        if sha256_file(dest) != sha:
            job.error(ctx.clock, f"SHA-256 mismatch for {name}: approval withdrawn, nothing posted")
            job.state["approval"] = {}
            job.state["blocked"] = f"{name} changed after approval (SHA-256 mismatch); it must be approved again"
            job.state["qa"].pop("visual", None)
            job.set_stage(ctx.clock, "EDIT", "SHA-256 mismatch after approval: render and approve again")
            return
        local.append(dest)
    urls = p.svc.media_host.put(job.date, local)
    pub["hosted"] = {"at": iso(ctx.clock.now()), "names": sorted(urls)}
    thumb = edit["thumbnail"]["name"]
    cuts = {cut: r["name"] for cut, r in edit["renders"].items()}
    tools = ctx.settings.get("publishing", "tools", default={})
    plan: list[dict[str, Any]] = []
    for platform in ctx.settings.get("publishing", "reel_platforms", default=[]):
        plan.append(_post_line(platform, "reel", cuts, approved, urls, thumb, tools))
    for platform in ctx.settings.get("publishing", "full_platforms", default=[]):
        plan.append(_post_line(platform, "full" if "full" in cuts else "reel", cuts, approved, urls, thumb, tools))
    pub["plan"] = plan
    ask(
        p,
        job,
        "publish",
        {
            "plan": plan,
            "caption": edit["caption"],
            "title": str(job.state.get("title", "")),
            "when": str(ctx.settings.get("publishing", "posting_time_ist", default="19:00")) + " IST",
        },
        creative=False,
    )
    p.note(job, "approved files verified (SHA-256) and hosted; publish task asked")


def _post_line(
    platform: str,
    cut: str,
    cuts: dict[str, str],
    approved: dict[str, str],
    urls: dict[str, str],
    thumb: str,
    tools: dict[str, str],
) -> dict[str, Any]:
    return {
        "platform": platform,
        "cut": cut,
        "tool": tools.get(platform, "metricool"),
        "media_url": urls[cuts[cut]],
        "sha256": approved[cuts[cut]],
        "thumbnail_url": urls[thumb],
    }


def _finish_publish(p: Pass, job: Job) -> None:
    ctx = p.ctx
    pub = job.state["publish"]
    if p.svc.media_host is not None and not pub.get("cleaned"):
        pub["cleaned"] = bool(p.svc.media_host.cleanup(job.date))
        if not pub["cleaned"]:
            queue_email(
                job,
                "notice",
                subject(p, job, "please delete the temporary media branch"),
                f"The temporary branch tmp-{job.date} in the media repo could not be deleted automatically. "
                "Please delete it on GitHub (repo > Branches).",
                key="cleanup",
            )
    manual = pub.get("manual") or []
    if manual:
        lines = "\n".join(f"- {m['platform']} ({m['cut']} cut): {m.get('error') or m['status']}" for m in manual)
        queue_email(
            job,
            "manual_upload",
            subject(p, job, "NEEDS_MANUAL_UPLOAD"),
            f"These posts need a manual upload:\n{lines}\n\nApproved files: "
            f"{job.state['edit'].get('release', {}).get('url', '')}\nCaption:\n{job.state['edit']['caption']}",
            key="manual-upload",
        )
        pub["status"] = "NEEDS_MANUAL_UPLOAD"
    job.set_stage(ctx.clock, "DONE", "publish reported")


def do_done(p: Pass, job: Job) -> None:
    ctx = p.ctx
    posted = bool(job.state["publish"].get("posted_at"))
    if job.state["type"] == "story" and job.state.get("episode") and posted and not job.state.get("recap_written"):
        ask(p, job, "recap", {"episode": int(job.state["episode"])})
        return
    if posted:
        job.set_stage(ctx.clock, "ANALYTICS", "waiting for the 48 h and 7 day checkpoints")
    else:
        job.set_stage(ctx.clock, "FINISHED", "nothing was posted automatically")


def do_analytics(p: Pass, job: Job) -> None:
    ctx = p.ctx
    checkpoint = analytics.due(job.state, ctx.clock.now())
    if checkpoint:
        posts = [x for x in job.state["publish"].get("posts", []) if x["status"] in ("posted", "scheduled")]
        ask(p, job, "analytics", {"checkpoint": checkpoint, "posts": posts}, creative=False)
    elif "7d" in job.state["analytics"]:
        job.set_stage(ctx.clock, "FINISHED", "analytics done")


HANDLERS: dict[str, Callable[[Pass, Job], None]] = {
    "PLAYBOOK": do_playbook,
    "TYPE_PICK": do_type_pick,
    "RESEARCH": do_research,
    "SCRIPT": do_script,
    "SHOTLIST": do_shotlist,
    "REFS": do_refs,
    "WAIT_IPAD": do_wait_ipad,
    "VOICE": do_render,
    "EDIT": do_render,
    "QA": do_qa,
    "AWAITING_APPROVAL": do_awaiting,
    "PUBLISHING": do_publishing,
    "DONE": do_done,
    "ANALYTICS": do_analytics,
}


# =========================================================================== cross-job steps
def ipad_queue(jobs: list[Job]) -> dict[str, Any]:
    """``ipad/queue.json``: the job with iPad work (only one is in production) and its open shots by priority."""
    entries = []
    for job in jobs:
        if job.stage != "WAIT_IPAD":
            continue
        shots = shotlib.load_shots(job.dir)
        todo = sorted(
            (s for s in shots.values() if s.get("owner") == "ipad" and s["status"] in ("pending", "running")),
            key=lambda s: (int(s.get("priority", 3)), int(s.get("order", 0))),
        )
        if todo:
            meta = read_json(job.dir / "job.json", default={})
            entries.append(
                {
                    "job": job.date,
                    "deadline": job.state["deadline"],
                    "clips_release_id": meta.get("clips_release_id"),
                    "clips_tag": meta.get("clips_tag") or f"clips-{job.date}",
                    "shots": [s["id"] for s in todo],
                }
            )
    return {"jobs": entries}


def voice_step(p: Pass, job: Job | None) -> None:
    """Before the first Malayalam dialogue episode: send the voice test, read the owner's VOICES reply."""
    ctx = p.ctx
    name = str(ctx.settings.get("rotation", "active_series", default="") or "")
    if not name or job is None:
        return
    try:
        bible = series.load_bible(ctx.paths, name)
    except (OSError, ValueError):
        return
    if bible.get("dialogue_language") != "ml":
        return
    characters = voicetest.series_characters(ctx.paths, name)
    ready, _ = series.malayalam_voice_ready(ctx.paths, characters)
    state = voicetest.load_state(ctx.paths)
    if ready or state.get("status") == "none":
        return
    reply = state.get("reply")
    if reply is not None:
        value = reply["value"]
        if value == "NONE":
            state["status"] = "none"
            p.events.append("voice test: owner chose NONE; story episodes keep waiting")
        elif isinstance(value, dict) and value:
            voicetest.approve(ctx.paths, value, state.get("samples", []), reply["at"])
            state["status"] = "approved"
            p.events.append(f"voice test: approved {sorted(value)}")
        state.pop("reply", None)
        voicetest.save_state(ctx.paths, state)
        return
    key = f"voice-test-{state.get('tag')}"
    if state.get("status") == "emailing":
        sent_at = job.state.get("notices", {}).get(key)
        if sent_at:
            state["status"] = "sent"
            state["sent_at"] = sent_at
            voicetest.save_state(ctx.paths, state)
        elif not _has_email(job, key) and state.get("tag") != job.date:
            state["status"] = "rendered"  # the email belonged to an older job that finished: send it again
            voicetest.save_state(ctx.paths, state)
        return
    if state.get("status") == "sent":
        last = state.get("last_checked")
        if (last is None or ctx.clock.now() - parse_iso(last) >= VOICE_GMAIL_EVERY) and not pending(job):
            tag = str(ctx.settings.get("email", "subject_tag", default="[Rocduert Autopilot]"))
            ask(
                p,
                job,
                "gmail_check",
                {"mode": "voices", "query": f'subject:"{tag} voice test" newer_than:30d', "since": state["sent_at"]},
                creative=False,
            )
        return
    if p.can_do_heavy(300) and p.svc.releases is not None:
        send_voice_test(p, job, name, characters)


def send_voice_test(p: Pass, job: Job, name: str, characters: list[str]) -> None:
    ctx = p.ctx
    assert p.svc.releases is not None
    gemini = bool(ctx.settings.get("voice", "gemini_enabled", default=False))
    work = ctx.paths.local / "voicetest"
    cache = ReleaseLineCache(p.svc.releases, "voice-cache")
    try:
        samples = voicetest.render_samples(ctx.paths, p.svc.voice_bank(), name, work, gemini=gemini, cache=cache)
    except VoiceRateLimited as exc:
        p.note(job, f"voice test waits: {exc}")
        return
    if "Narrator" not in characters:
        characters = [*characters, "Narrator"]  # the voice for Malayalam narration in other video types
    url = voicetest.upload(p.svc.releases, samples, f"voice-test-{job.date}")
    lines = voicetest.sample_lines(ctx.paths, name)
    body = voicetest.email_body(samples, url, characters, lines)
    tag_subject = str(ctx.settings.get("email", "subject_tag", default="[Rocduert Autopilot]"))
    state = {
        "status": "emailing",
        "tag": job.date,
        "release": url,
        "characters": characters,
        "lines": lines,
        "samples": [{k: (Path(v).name if k == "file" else v) for k, v in s.items()} for s in samples],
    }
    voicetest.save_state(ctx.paths, state)
    queue_email(
        job,
        "voice_test",
        f"{tag_subject} voice test — please pick Malayalam voices",
        body,
        key=f"voice-test-{job.date}",
    )
    p.events.append(f"voice test rendered ({sum(1 for s in samples if s.get('ok'))} samples) and emailed")
