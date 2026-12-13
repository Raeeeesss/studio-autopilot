"""Playbook gate, brand palette, captions/text rules, media hosting, pruning, edit-fix set, SHA-gated approval."""

from __future__ import annotations

import colorsys
from datetime import date, datetime
from pathlib import Path

import pytest

from pipeline import gate, post, prune, stages, textcheck
from pipeline.brand import Brand
from pipeline.clock import IST, FakeClock, iso
from pipeline.config import Paths
from pipeline.github import LocalReleases
from pipeline.jsonio import read_json, write_json
from pipeline.media import GitMediaHost, LocalMediaHost, MediaError
from pipeline.state import Job
from pipeline.testkit import REPO, World

ROCDUERT_HEXES = {
    "#103427",
    "#062018",
    "#004020",
    "#1B3920",
    "#1C3D32",
    "#405C4F",
    "#B5D58A",
    "#D9F0DA",
    "#CAF0CE",
    "#C5E8D3",
    "#A7C7B1",
    "#477F69",
    "#F2EEE8",
    "#EAE5DE",
    "#111714",
    "#F5F5F0",
}


# ----------------------------------------------------------------------------------------------- gate
def test_gate_needs_this_session_and_unchanged_files(world: World, job: Job) -> None:
    session = "run-1"
    assert gate.ack_problems(job, world.paths, session)  # nothing read yet
    gate.record_ack(job, world.paths, world.clock, session, gate.file_hashes(world.paths))
    assert gate.ack_problems(job, world.paths, session) == []
    assert any("earlier run" in p for p in gate.ack_problems(job, world.paths, "run-2"))
    learnings = world.paths.root / "playbook" / "learnings.md"
    learnings.write_text(learnings.read_text(encoding="utf-8") + "\n- L99 [active] new rule\n", encoding="utf-8")
    assert any("learnings.md changed" in p for p in gate.ack_problems(job, world.paths, session))


def test_research_exit_needs_read_type_research_ticked(world: World, job: Job) -> None:
    gate.record_ack(job, world.paths, world.clock, "s", gate.file_hashes(world.paths))
    problems = gate.gate_problems(job, world.paths, "s", "research")
    assert problems and all("checklist not ticked" in p for p in problems)
    items = dict(gate.checklist_items(world.paths.playbook.read_text(encoding="utf-8")))
    for key in gate.RESEARCH_EXIT_KEYS:
        job.tick(world.clock, key, items.get(key, key), "test")
    assert gate.gate_problems(job, world.paths, "s", "research") == []
    assert gate.gate_problems(job, world.paths, "s", "generation")  # generation needs the whole checklist


# ---------------------------------------------------------------------------------------------- brand
def test_brand_palette_is_exactly_rocduert() -> None:
    brand = Brand.load(Paths(REPO))
    assert {h.upper() for h in brand.palette} == ROCDUERT_HEXES


def test_no_banned_colours_in_palette() -> None:
    """Gold, neon, purple, blue, red, orange are banned: every palette colour is green-ish or a neutral."""
    for hexcode in ROCDUERT_HEXES:
        r, g, b = (int(hexcode[i : i + 2], 16) / 255 for i in (1, 3, 5))
        hue, light, sat = colorsys.rgb_to_hls(r, g, b)
        degrees = hue * 360
        neutral = sat < 0.25 or light > 0.88 or light < 0.12
        assert neutral or 75 <= degrees <= 170, f"{hexcode} hue {degrees:.0f}"


def test_unknown_role_or_off_palette_colour_is_refused(tmp_path: Path) -> None:
    brand = Brand.load(Paths(REPO))
    with pytest.raises(Exception, match=r"role|palette"):
        brand.rgb("neon_orange")


# ---------------------------------------------------------------------------------------- text rules
def test_whole_word_matching() -> None:
    assert textcheck.contains_any("texture of the storage", ("text", "rag")) == []
    assert textcheck.contains_any("juggling knives", ("juggl*",)) == ["juggl*"]
    assert textcheck.PART_LABEL.search("Part 3: the bug")
    assert textcheck.PART_LABEL.search("ഭാഗം 3")
    assert not textcheck.PART_LABEL.search("a party")


def test_prompts_naming_real_people_or_other_franchises_are_caught() -> None:
    def hits(text: str) -> list[str]:
        return textcheck.contains_any(text, textcheck.LIKENESS_WORDS)

    assert hits("a boy in a Spider-Man costume on a Kochi rooftop") == ["spider-man"]
    assert hits("young man who looks like Mohanlal, warm light") == ["mohanlal"]
    assert hits("Pixar style kitchen") == ["pixar"]
    assert hits("minions dancing") == ["minion*"]
    # ordinary words are not caught
    assert hits("a marvellous sunrise over backwaters, Arjun at his laptop") == []
    assert hits("the developer's desk, monitor glow, rain on the window") == []


def test_frames_and_negative_prompt() -> None:
    assert textcheck.is_4n_plus_1(81) and textcheck.is_4n_plus_1(121) and not textcheck.is_4n_plus_1(80)
    negative = textcheck.ensure_negative("blurry")
    for word in ("watermark", "static image", "frozen"):
        assert word in negative


def test_caption_rules() -> None:
    brand = read_json(REPO / "playbook" / "brand.json")
    good = (
        "Two branches, zero stash.\n\nrocduert.com | work.rocduert.com\n"
        "AI-generated visuals. All characters are fictional.\n#git #developers #codingtips"
    )
    assert post.problems(good, brand) == []
    assert any("hashtags" in p for p in post.problems(good.replace(" #codingtips", ""), brand))
    assert any("work.rocduert.com" in p for p in post.problems(good.replace("work.rocduert.com", ""), brand))
    assert any("AI-generated" in p for p in post.problems(good.replace("AI-generated visuals. ", ""), brand))
    assert any("English only" in p for p in post.problems(good + " ശരിക്കും", brand))
    assert any("rocduert.in" in p for p in post.problems(good + " rocduert.in", brand))


# ------------------------------------------------------------------------------------- media + prune
def test_local_media_host_put_and_cleanup(tmp_path: Path) -> None:
    host = LocalMediaHost(tmp_path / "media")
    file = tmp_path / "reel.mp4"
    file.write_bytes(b"x")
    urls = host.put("2026-12-15", [file])
    assert urls["reel.mp4"].startswith("file:")
    assert host.cleanup("2026-12-15") and not (tmp_path / "media" / "tmp-2026-12-15").exists()


def test_git_errors_never_show_the_token(tmp_path: Path) -> None:
    token = "github_pat_SECRET123"
    host = GitMediaHost("owner/media", token, github=None)  # type: ignore[arg-type]
    (tmp_path / "r").mkdir()
    host._git(tmp_path / "r", "init", "-q")
    with pytest.raises(MediaError) as err:
        host._git(tmp_path / "r", "checkout", f"no-such-branch-{token}")
    assert token not in str(err.value)


def test_prune_removes_only_clip_releases_older_than_14_days(tmp_path: Path) -> None:
    releases = LocalReleases(tmp_path / "rel")
    for tag in ("clips-2026-11-20", "clips-2026-12-10", "job-2026-11-01", "voices-v1"):
        releases.ensure_release(tag, draft=True)
    clock = FakeClock(datetime(2026, 12, 15, 10, 0, tzinfo=IST))
    events = prune.prune(Paths(tmp_path), releases, clock)
    left = sorted(r["tag_name"] for r in releases.list_releases())
    assert left == ["clips-2026-12-10", "job-2026-11-01", "voices-v1"]
    assert events == ["pruned release clips-2026-11-20"]


# ------------------------------------------------------------------------------------ stage helpers
def test_edit_fixes_are_a_closed_set() -> None:
    edit: dict = {}
    assert stages._edit_fix(edit, "music_quieter") and edit["music_gain"] < 1.0
    assert stages._edit_fix(edit, "captions_higher") and edit["caption_raise"] == 80
    assert stages._edit_fix(edit, "captions_shorter") and edit["caption_chars"] == 24
    assert stages._edit_fix(edit, "drop_shot", "s04") and edit["drop_shots"] == ["s04"]
    for unknown in ("zoom_in", "slow_motion", "freeze_frame", "ken_burns", None):
        assert not stages._edit_fix(edit, unknown)


def test_studio_mcp_approve_needs_exact_sha(world: World, job: Job) -> None:
    files = [{"label": "reel cut", "name": "r.mp4", "sha256": "a" * 64}]
    job.state["approval"] = {"files": files, "requested_at": iso(world.clock.now())}
    ctx = world.ctx("s")
    later = iso(world.clock.now().replace(minute=59))
    write_json(job.dir / "approval.json", {"decision": "APPROVE", "at": later, "sha256": {"r.mp4": "b" * 64}})
    assert stages._owner_decision(ctx, job) is None
    write_json(job.dir / "approval.json", {"decision": "APPROVE", "at": later, "sha256": {"r.mp4": "a" * 64}})
    assert stages._owner_decision(ctx, job) == ("APPROVE", "")


def test_blocked_job_sends_one_late_email_per_problem(world: World, job: Job) -> None:
    from pipeline.stages import Pass

    job.state["stage"] = "EDIT"
    job.state["blocked"] = "technical QA keeps failing: format"
    world.clock.advance(21 * 3600)  # 18:40 IST: past deadline (22:00) - 4 h
    p = Pass(world.ctx("s"), world.services(), heavy=False)
    stages.late_check(p, job)
    stages.late_check(p, job)
    assert [e["purpose"] for e in job.state["outbox"]] == ["late"]
    sent = job.state["outbox"].pop(0)
    job.state.setdefault("notices", {})[sent["key"]] = iso(world.clock.now())  # what sending records
    stages.late_check(p, job)
    assert job.state["outbox"] == []


def test_padded_eta_gets_more_cautious_after_each_missed_eta() -> None:
    now = datetime(2026, 12, 16, 0, 10, tzinfo=IST)
    predicted = datetime(2026, 12, 16, 4, 10, tzinfo=IST)  # 4 h from now
    assert stages.padded_eta(now, predicted, 0) == datetime(2026, 12, 16, 5, 0, tzinfo=IST)  # rounded up
    assert stages.padded_eta(now, predicted, 1) == datetime(2026, 12, 16, 9, 0, tzinfo=IST)  # 8 h, rounded up
    assert stages.padded_eta(now, predicted, 2) == datetime(2026, 12, 16, 13, 0, tzinfo=IST)  # 12 h, rounded up
    assert stages.padded_eta(now, now, 3) == datetime(2026, 12, 16, 1, 0, tzinfo=IST)  # never in the past


def test_ipad_queue_orders_by_priority(world: World, job: Job) -> None:
    from pipeline import shots as shotlib

    for sid, prio in (("s03", 3), ("ref-dev", 0), ("s01", 1), ("s05", 2)):
        shot = shotlib.new_shot(job.date, {"id": sid, "tier": "standard"}, 0, seed=1)
        shot["priority"] = prio
        shotlib.save_shot(job.dir, shot, world.clock)
    job.state["stage"] = "WAIT_IPAD"
    job.save()
    queue = stages.ipad_queue([job])
    assert queue["jobs"][0]["shots"] == ["ref-dev", "s01", "s05", "s03"]


def test_job_dates() -> None:
    assert date(2026, 12, 15).isoformat() == "2026-12-15"
