"""Creative LLM tasks: playbook_ack, research, script, shotlist, replan, reangle, regen."""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from typing import Any
from urllib.parse import urlparse

from pipeline import capabilities, gate, post, series, textcheck
from pipeline.jsonio import read_json, write_json
from pipeline.state import Job, load_all
from pipeline.tasks.core import Ctx, TaskDef, register, with_task_id

ARCHETYPES = ["curiosity_gap", "pattern_interrupt", "bold_claim", "relatable_pain", "cold_open", "stakes_countdown"]
PURPOSES = [
    "hook",
    "cold_open",
    "earlier",
    "setup",
    "problem",
    "agitate",
    "turn",
    "solution",
    "proof",
    "step",
    "why",
    "rehook",
    "rising",
    "twist",
    "climax",
    "resolution",
    "cliffhanger",
    "payoff",
    "cta",
    "belief",
    "people",
    "result",
]
VISIBILITY = ["none", "off_screen", "back", "over_shoulder", "wide", "hands", "listener", "silhouette", "lips_synced"]
OVERLAY_KINDS = ["phone_ui", "laptop_ui", "terminal", "timer", "text_card", "meter"]
LENGTHS = {"skill": (45.0, 75.0), "product": (45.0, 90.0), "brand": (45.0, 75.0), "story": (45.0, 110.0)}
REEL = (45.0, 60.0)
SPEAKING_WORDS = ("talking", "speaking", "says", "mouth", "lips", "speech")


def lengths(ctx: Ctx, kind: str) -> tuple[float, float]:
    """Allowed full length incl. end card. topics.json 'limits' (used only by --dry-run/--simulate) may override."""
    override = ctx.settings.get("limits", "length", default=None)
    if override:
        return float(override[0]), float(override[1])
    return LENGTHS[kind]


def reel_range(ctx: Ctx) -> tuple[float, float]:
    override = ctx.settings.get("limits", "reel", default=None)
    return (float(override[0]), float(override[1])) if override else REEL


def rehook_needed(ctx: Ctx, duration: float) -> bool:
    return duration >= 35 and not ctx.settings.get("limits", "no_rehook", default=False)


def _job_files(ctx: Ctx, job: Job) -> dict[str, str]:
    return {
        "research": ctx.rel(job.dir / "research" / "research.json"),
        "script": ctx.rel(job.dir / "script.json"),
        "shotlist": ctx.rel(job.dir / "shotlist.json"),
    }


def _series_files(ctx: Ctx, name: str | None) -> list[str]:
    if not name:
        return []
    folder = series.series_dir(ctx.paths, name)
    files = [ctx.rel(folder / "bible.json")]
    for ep in sorted((folder / "episodes").glob("*/*.json")):
        files.append(ctx.rel(ep))
    return files


# --------------------------------------------------------------------------- playbook_ack
def _sections(text: str, prefix: str = "## ") -> list[tuple[str, str]]:
    parts = re.split(r"^(## .+)$", text, flags=re.M)
    out: list[tuple[str, str]] = []
    for i in range(1, len(parts) - 1, 2):
        heading = parts[i][len(prefix) :].strip()
        body = parts[i + 1].strip()
        if len(body) > 60:
            out.append((heading, body))
    return out


def _quote_targets(ctx: Ctx) -> list[dict[str, str]]:
    seed = int(hashlib.sha256(ctx.session.encode()).hexdigest()[:8], 16)
    play = _sections(ctx.paths.playbook.read_text(encoding="utf-8"))
    cont = _sections(ctx.paths.context.read_text(encoding="utf-8"))
    targets: list[dict[str, str]] = []
    if play:
        a = play[seed % len(play)][0]
        b = play[(seed // 7 + 3) % len(play)][0]
        targets.append({"file": "VIDEO_PLAYBOOK.md", "heading": a})
        if b != a:
            targets.append({"file": "VIDEO_PLAYBOOK.md", "heading": b})
    if cont:
        targets.append({"file": "ROCDUERT_CONTEXT.md", "heading": cont[(seed // 13) % len(cont)][0]})
    return targets


def _norm(text: str) -> str:
    return re.sub(r"[*_`>|]", "", re.sub(r"\s+", " ", text)).strip().lower()


ACK_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["files", "quotes", "learnings_applied", "confirm"],
        "properties": {
            "files": {
                "type": "array",
                "minItems": 3,
                "items": {
                    "type": "object",
                    "required": ["path", "sha256"],
                    "properties": {
                        "path": {"type": "string"},
                        "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                    },
                },
            },
            "quotes": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "required": ["heading", "quote"],
                    "properties": {"heading": {"type": "string"}, "quote": {"type": "string", "minLength": 30}},
                },
            },
            "learnings_applied": {"type": "array", "items": {"type": "string"}},
            "confirm": {
                "type": "object",
                "required": ["real_animation_only", "approval_before_publish", "rocduert_context_wins"],
                "properties": {
                    "real_animation_only": {"const": True},
                    "approval_before_publish": {"const": True},
                    "rocduert_context_wins": {"const": True},
                },
            },
        },
    }
)


def _build_ack(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    targets = _quote_targets(ctx)
    lines = "\n".join(f"- {t['file']}, section '{t['heading']}'" for t in targets)
    return {
        "title": "Read the playbook, the learnings and the Rocduert context completely",
        "read_first": list(gate.GATED_FILES),
        "instructions": (
            "Read these three files completely, top to bottom, before any other work in this run: "
            "VIDEO_PLAYBOOK.md, playbook/learnings.md, ROCDUERT_CONTEXT.md. Then compute each file's sha256 "
            "(sha256sum <file>) and fill 'files'. As proof of reading, copy one full sentence or table row, "
            "word for word (at least 30 characters), from the body of each of these sections:\n"
            f"{lines}\n"
            "List in 'learnings_applied' every active rule in playbook/learnings.md (skip superseded ones; an "
            "empty list is fine when there are none). Set every 'confirm' field to true only if you will follow it."
        ),
        "context": {"quote_sections": targets},
    }


def _check_ack(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    current = gate.file_hashes(ctx.paths)
    given = {f["path"].replace("\\", "/").lstrip("./"): f["sha256"] for f in out["files"]}
    for name, sha in current.items():
        if given.get(name) != sha:
            problems.append(f"sha256 for {name} is wrong or missing (read the file again)")
    for target in _quote_targets(ctx):
        file = ctx.paths.root / target["file"]
        sections = dict(_sections(file.read_text(encoding="utf-8")))
        body = _norm(sections.get(target["heading"], ""))
        quote = next((q["quote"] for q in out["quotes"] if q["heading"].strip() == target["heading"]), None)
        if quote is None:
            problems.append(f"no quote for section '{target['heading']}'")
        elif _norm(quote) not in body:
            problems.append(f"the quote for '{target['heading']}' is not word for word from that section")
    return problems


def _apply_ack(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    hashes = gate.file_hashes(ctx.paths)
    gate.record_ack(job, ctx.paths, ctx.clock, ctx.session, hashes)
    job.state["learnings_applied"] = out["learnings_applied"]
    for other in load_all(ctx.paths):
        if other.date == job.date or other.stage in ("FINISHED", "REJECTED", "QUEUED"):
            continue
        gate.record_ack(other, ctx.paths, ctx.clock, ctx.session, hashes)
        other.state["learnings_applied"] = out["learnings_applied"]
        other.save()
    if job.stage == "PLAYBOOK":
        job.set_stage(ctx.clock, "TYPE_PICK", "playbook read")


register(TaskDef("playbook_ack", ACK_SCHEMA, _build_ack, _check_ack, _apply_ack))


# --------------------------------------------------------------------------- research
RESEARCH_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["topic", "angle", "language", "sources", "facts", "craft"],
        "properties": {
            "topic": {"type": "string", "minLength": 5},
            "angle": {"type": "string", "minLength": 5},
            "language": {"enum": ["en", "ml"]},
            "sources": {
                "type": "array",
                "minItems": 5,
                "items": {
                    "type": "object",
                    "required": ["title", "url", "publisher", "key_facts"],
                    "properties": {
                        "title": {"type": "string", "minLength": 3},
                        "url": {"type": "string", "format": "uri"},
                        "publisher": {"type": "string", "minLength": 2},
                        "key_facts": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                    },
                },
            },
            "facts": {
                "type": "array",
                "minItems": 3,
                "items": {
                    "type": "object",
                    "required": ["claim", "source_urls"],
                    "properties": {
                        "claim": {"type": "string", "minLength": 5},
                        "source_urls": {"type": "array", "minItems": 1, "items": {"type": "string", "format": "uri"}},
                    },
                },
            },
            "craft": {
                "type": "array",
                "minItems": 3,
                "items": {
                    "type": "object",
                    "required": [
                        "title",
                        "url",
                        "hook_archetype",
                        "pace",
                        "shot_types",
                        "structure",
                        "climax",
                        "what_we_take",
                    ],
                    "properties": {
                        "title": {"type": "string"},
                        "url": {"type": "string", "format": "uri"},
                        "hook_archetype": {"enum": ARCHETYPES},
                        "pace": {"type": "string"},
                        "shot_types": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                        "structure": {"type": "string"},
                        "climax": {"type": "string"},
                        "what_we_take": {"type": "string"},
                    },
                },
            },
            "world": {
                "type": "object",
                "properties": {
                    "places": {"type": "array", "items": {"type": "string"}},
                    "jobs": {"type": "array", "items": {"type": "string"}},
                    "details": {"type": "array", "items": {"type": "string"}},
                },
            },
            "recaps_read": {"type": "array", "items": {"type": "integer"}},
            "notes": {"type": "string"},
        },
    }
)


def _build_research(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    kind = job.state["type"]
    product = job.state.get("product")
    topic = job.state.get("topic") or {}
    files = ["ROCDUERT_CONTEXT.md", "VIDEO_PLAYBOOK.md", "playbook/learnings.md"]
    extra = ""
    if kind == "story":
        files += _series_files(ctx, job.state.get("series"))
        extra = (
            " This is a story episode: read the series bible and every episode file listed, set 'recaps_read' to "
            "the episode numbers whose recap.json you read, and fill 'world' with real places, jobs and details "
            "(Thrissur/Kochi) so the world feels lived-in. The only technical claims allowed are the bible's "
            "allowed_claims; research them again to confirm they are still true."
        )
    elif kind == "product":
        extra = (
            f" Product video for the service line {product} (see ROCDUERT_CONTEXT section 1). Research the "
            "problem this service solves for businesses with real, sourced facts. Never invent product names, "
            "prices, client results or statistics."
        )
    elif kind == "brand":
        extra = " Brand video: Rocduert as a software company. No product names or service lists."
    else:
        extra = " Skill video: ONE new, useful skill/tool/concept, current and verifiable. Prefer official docs."
    queued = f" Owner's queued topic: {topic.get('topic')!r} ({topic.get('notes', '')})." if topic else ""
    return {
        "title": f"Research for today's {kind} video",
        "read_first": files,
        "instructions": (
            "Use web search. Collect at least 5 reliable sources (official docs, reputable publications) with "
            "URLs, and list the concrete facts the script may use in 'facts' (each fact names its source URLs). "
            "Then do craft research: at least 3 strong existing short videos of the same type, each with its "
            "hook archetype, pace, shot types, structure, climax and what we take from it."
            f"{extra}{queued} Language: 'en' unless the topic says Malayalam narration "
            "(story dialogue language comes from the series bible)."
        ),
        "context": {"type": kind, "product": product, "topic": topic, "series": job.state.get("series")},
    }


def _domain(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _check_research(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    urls = {s["url"] for s in out["sources"]}
    if len(urls) < 5:
        problems.append("needs at least 5 different source URLs")
    if len({_domain(u) for u in urls}) < 3:
        problems.append("sources must come from at least 3 different websites")
    for fact in out["facts"]:
        for url in fact["source_urls"]:
            if url not in urls:
                problems.append(f"fact '{fact['claim'][:40]}' cites {url}, which is not in sources")
    if len({c["url"] for c in out["craft"]}) < 3:
        problems.append("craft research needs 3 different videos")
    if job.state["type"] != "story" and out["language"] == "ml":
        ml = series.approved_voices(ctx.paths).get("ml", {})
        if not (ml.get("narrator") or ml.get("characters", {}).get("Narrator")):
            problems.append(
                "Malayalam narration needs an owner-approved Narrator voice (voice test); use language 'en' for now"
            )
    text = " ".join([out["topic"], out["angle"], *(f["claim"] for f in out["facts"])])
    if textcheck.INVENTED_PRODUCT.search(text):
        problems.append("names an invented Rocduert product (Rocduert has no named software product)")
    if job.state["type"] == "story":
        world = out.get("world") or {}
        if not any(world.get(k) for k in ("places", "jobs", "details")):
            problems.append("story research needs 'world' (real places, jobs, details)")
        name = job.state.get("series")
        have = [int(r.get("episode", 0)) for r in series.recaps(ctx.paths, name)] if name else []
        missing = sorted(set(have) - set(out.get("recaps_read", [])))
        if missing:
            problems.append(f"read the recap.json of episodes {missing} and list them in recaps_read")
    return problems


def _apply_research(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    write_json(job.dir / "research" / "research.json", out)
    job.state["language"] = out["language"] if job.state["type"] != "story" else job.state.get("language", "ml")
    job.state["topic_text"] = out["topic"]
    job.tick(
        ctx.clock,
        "research",
        _item_text(ctx, "research"),
        f"{len(out['sources'])} sources, {len(out['craft'])} craft refs",
    )


def _item_text(ctx: Ctx, key: str) -> str:
    items = dict(gate.checklist_items(ctx.paths.playbook.read_text(encoding="utf-8")))
    return items.get(key, key)


register(TaskDef("research", RESEARCH_SCHEMA, _build_research, _check_research, _apply_research, creative=True))


# --------------------------------------------------------------------------- script
DIALOGUE = {
    "type": "object",
    "required": ["id", "character", "line", "language"],
    "properties": {
        "id": {"type": "string", "pattern": "^d[0-9]{2,3}$"},
        "character": {"type": "string"},
        "line": {"type": "string", "minLength": 1},
        "language": {"enum": ["en", "ml"]},
        "delivery": {"type": "string"},
    },
}
SCRIPT_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": [
            "title",
            "language",
            "duration_s",
            "hook",
            "beats",
            "climax",
            "ending",
            "claims",
            "reel_cut",
            "caption_seed",
            "hashtags",
        ],
        "properties": {
            "title": {"type": "string", "minLength": 3, "maxLength": 80},
            "language": {"enum": ["en", "ml"]},
            "duration_s": {"type": "number", "minimum": 10, "maximum": 115},
            "hook": {
                "type": "object",
                "required": ["archetype", "spoken", "spoken_ends_s", "on_screen_text", "first_frame_motion"],
                "properties": {
                    "archetype": {"enum": ARCHETYPES},
                    "spoken": {"type": "string"},
                    "spoken_ends_s": {"type": "number", "minimum": 0},
                    "on_screen_text": {"type": "string"},
                    "first_frame_motion": {"type": "string", "minLength": 5},
                },
            },
            "beats": {
                "type": "array",
                "minItems": 3,
                "items": {
                    "type": "object",
                    "required": [
                        "id",
                        "start_s",
                        "end_s",
                        "purpose",
                        "visual",
                        "narration",
                        "dialogue",
                        "on_screen_text",
                        "reel",
                    ],
                    "properties": {
                        "id": {"type": "string", "pattern": "^b[0-9]{2}$"},
                        "start_s": {"type": "number", "minimum": 0},
                        "end_s": {"type": "number", "minimum": 0},
                        "purpose": {"enum": PURPOSES},
                        "visual": {"type": "string", "minLength": 3},
                        "narration": {"type": "string"},
                        "dialogue": {"type": "array", "items": DIALOGUE},
                        "on_screen_text": {"type": "string"},
                        "reel": {"type": "boolean"},
                    },
                },
            },
            "rehook": {
                "type": "object",
                "required": ["at_s", "line", "interrupt"],
                "properties": {"at_s": {"type": "number"}, "line": {"type": "string"}, "interrupt": {"type": "string"}},
            },
            "climax": {
                "type": "object",
                "required": ["at_s", "description"],
                "properties": {"at_s": {"type": "number"}, "description": {"type": "string"}},
            },
            "ending": {
                "type": "object",
                "required": ["kind", "comment_cta", "end_card"],
                "properties": {
                    "kind": {"enum": ["cta", "cliffhanger", "payoff"]},
                    "comment_cta": {"type": "string"},
                    "end_card": {"type": "array", "items": {"type": "string"}},
                },
            },
            "claims": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["text", "source_url"],
                    "properties": {
                        "text": {"type": "string"},
                        "source_url": {"type": "string", "format": "uri"},
                        "allowed_claim_id": {"type": "string"},
                    },
                },
            },
            "reel_cut": {
                "type": "object",
                "required": ["beat_ids", "duration_s"],
                "properties": {
                    "beat_ids": {"type": "array", "items": {"type": "string"}},
                    "duration_s": {"type": "number"},
                },
            },
            "caption_seed": {"type": "string", "minLength": 10, "maxLength": 1500},
            "hashtags": {
                "type": "array",
                "minItems": 3,
                "maxItems": 5,
                "items": {"type": "string", "pattern": "^#[A-Za-z][A-Za-z0-9_]*$"},
            },
        },
    }
)


def _build_script(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    kind = job.state["type"]
    files = [_job_files(ctx, job)["research"], "VIDEO_PLAYBOOK.md", "ROCDUERT_CONTEXT.md", "playbook/learnings.md"]
    extra = ""
    if kind == "story":
        name = job.state.get("series")
        ep = job.state.get("episode")
        files += _series_files(ctx, name)
        base = series.episode_dir(ctx.paths, name, int(ep)) / "script.json" if name and ep else None
        if base is not None and base.is_file():
            files.append(ctx.rel(base))
            extra += (
                f" Episode {ep} already has a written script ({ctx.rel(base)}): adapt it into this schema, keeping "
                "its dialogue lines word for word unless a rule forces a change. "
            )
        extra += (
            "Story rules (ROCDUERT section 3): hook in the first 1-2 s; no 'Part N' text anywhere on screen; a "
            "complete standalone story; no topic labels or sales pitch; end with a cliffhanger and a comment CTA; "
            "ending.end_card must be exactly ['തുടരും', 'wordmark']. Dialogue in Malayalam (language 'ml'). Every "
            "technical claim must be one of the bible's allowed_claims (set allowed_claim_id)."
        )
    elif kind == "product":
        extra = "Product framework: pain hook -> problem with a character -> turn -> 3 outcome moments -> result -> CTA rocduert.com. ending.end_card ['wordmark']."
    elif kind == "brand":
        extra = "Brand framework: cinematic metaphor -> one belief -> people helped -> 'We build the software behind growing businesses.' -> Rocduert. No product or service names. ending.end_card ['wordmark']."
    else:
        extra = "Skill framework: result-first hook -> why it matters -> 3 fast steps ('step' beats) with demo shots -> re-hook ~30 s -> payoff + 'follow for one new skill every day'. ending.end_card ['wordmark']."
    lo, hi = lengths(ctx, kind)
    return {
        "title": f"Write the script ({kind})",
        "read_first": files,
        "instructions": (
            f"Write the script following playbook section 4 for '{kind}'. Full length {lo:.0f}-{hi:.0f} s "
            f"including the {endcard_seconds(kind):.0f} s end card that finishing adds (duration_s counts the "
            "beats only, without the end card). "
            "Hook: a named archetype, at most 12 spoken words ending before 3 s, on-screen text of at most 6 words "
            "in frame 1, real motion in frame 1, never a greeting/logo/black. Place a re-hook at 25-35 s. The "
            "climax is the visual peak. Short spoken sentences, ~140-160 words per minute, no filler. Beats are "
            "contiguous from 0 s to duration_s. Mark beats for the 45-60 s Reel cut with reel=true and list them in "
            "reel_cut (if the full video is 60 s or less, every beat is in the reel). caption_seed = the English post "
            "caption body (no links, no hashtags, no AI line: the pipeline adds rocduert.com, work.rocduert.com, "
            "the AI line and your 3-5 'hashtags'). Every factual claim cites a "
            f"source URL from the research. {extra}"
        ),
        "context": {
            "type": kind,
            "length_s": [lo, hi],
            "reel_s": list(reel_range(ctx)),
            "language": job.state.get("language"),
        },
    }


def _all_text(out: dict[str, Any]) -> list[str]:
    texts = [out["hook"]["spoken"], out["hook"]["on_screen_text"], out.get("rehook", {}).get("line", "")]
    for beat in out["beats"]:
        texts += [beat["narration"], beat["on_screen_text"], *(d["line"] for d in beat["dialogue"])]
    return texts


def _check_script(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    kind = job.state["type"]
    hook = out["hook"]
    duration = float(out["duration_s"])
    card = endcard_seconds(kind)
    lo, hi = lengths(ctx, kind)
    if not lo <= duration + card <= hi:
        problems.append(f"duration_s + {card:.0f} s end card must be {lo:.0f}-{hi:.0f} s for {kind}")
    if textcheck.word_count(hook["spoken"]) > 12:
        problems.append("the hook has more than 12 spoken words")
    if hook["spoken_ends_s"] > 3.0:
        problems.append("the spoken hook must end before 3 s")
    if textcheck.word_count(hook["on_screen_text"]) > 6:
        problems.append("hook on-screen text must be at most 6 words")
    if kind != "story" and not hook["on_screen_text"].strip():
        problems.append("hook needs on-screen text in frame 1")
    if textcheck.starts_with_greeting(hook["spoken"]):
        problems.append("never open with a greeting or 'today I'm going to show you'")
    beats = out["beats"]
    if beats[0]["start_s"] != 0:
        problems.append("the first beat must start at 0 s")
    if beats[0]["purpose"] not in ("hook", "cold_open"):
        problems.append("the first beat's purpose must be hook or cold_open")
    for prev, nxt in itertools.pairwise(beats):
        if abs(nxt["start_s"] - prev["end_s"]) > 0.6:
            problems.append(f"beats {prev['id']} and {nxt['id']} are not contiguous")
    for beat in beats:
        if beat["end_s"] <= beat["start_s"]:
            problems.append(f"beat {beat['id']} ends before it starts")
    if abs(beats[-1]["end_s"] - duration) > 1.0:
        problems.append("the last beat must end at duration_s")
    ids = [b["id"] for b in beats]
    if len(set(ids)) != len(ids):
        problems.append("beat ids must be unique")
    line_ids = [d["id"] for b in beats for d in b["dialogue"]]
    if len(set(line_ids)) != len(line_ids):
        problems.append("dialogue ids must be unique")
    if rehook_needed(ctx, duration):
        rehook = out.get("rehook")
        if not rehook or not 25.0 <= float(rehook["at_s"]) <= 35.0:
            problems.append("place the re-hook at 25-35 s")
    if not 0 < float(out["climax"]["at_s"]) <= duration:
        problems.append("climax.at_s must be inside the video")
    narration = " ".join(b["narration"] for b in beats)
    if kind != "story" and narration.strip():
        spoken_s = sum(b["end_s"] - b["start_s"] for b in beats if b["narration"].strip())
        wpm = textcheck.word_count(narration) / max(spoken_s, 1.0) * 60.0
        if not 110.0 <= wpm <= 185.0:
            problems.append(f"narration pace is {wpm:.0f} words/min; aim for 140-160")
    for text in _all_text(out):
        if any(f in text.lower() for f in textcheck.FILLER):
            problems.append(f"remove filler words in: {text[:50]!r}")
        if textcheck.INVENTED_PRODUCT.search(text):
            problems.append(f"invented product name in: {text[:50]!r}")
    reel_ids = set(out["reel_cut"]["beat_ids"])
    if not reel_ids <= set(ids):
        problems.append("reel_cut lists unknown beat ids")
    reel_s = sum(b["end_s"] - b["start_s"] for b in beats if b["id"] in reel_ids)
    if any(b["reel"] != (b["id"] in reel_ids) for b in beats):
        problems.append("beat.reel must match reel_cut.beat_ids")
    reel_lo, reel_hi = reel_range(ctx)
    if not reel_lo - 0.5 <= reel_s + card <= reel_hi + 0.5:
        problems.append(
            f"the Reel cut is {reel_s + card:.1f} s with the end card; it must be {reel_lo:.0f}-{reel_hi:.0f} s"
        )
    if duration + card <= reel_hi and reel_ids != set(ids):
        problems.append("a video of 60 s or less is its own Reel cut: every beat must be in reel_cut")
    research = read_json(job.dir / "research" / "research.json", default={})
    sources = {s["url"] for s in research.get("sources", [])} | {
        u for f in research.get("facts", []) for u in f.get("source_urls", [])
    }
    for claim in out["claims"]:
        if claim["source_url"] not in sources:
            problems.append(f"claim '{claim['text'][:40]}' cites a URL that is not in the research")
    problems += _type_rules(ctx, job, out, kind)
    problems += [f"post caption: {p}" for p in post.problems(post.caption(out, ctx.brand.data), ctx.brand.data)]
    return problems


def _type_rules(ctx: Ctx, job: Job, out: dict[str, Any], kind: str) -> list[str]:
    problems: list[str] = []
    beats = out["beats"]
    texts = _all_text(out)
    ending = out["ending"]
    on_screen = [out["hook"]["on_screen_text"], *(b["on_screen_text"] for b in beats)]
    if kind == "story":
        name = job.state.get("series")
        bible = series.load_bible(ctx.paths, name) if name else {}
        cast = {c["name"] for c in bible.get("characters", [])}
        allowed = {c["id"] for c in bible.get("allowed_claims", [])}
        for beat in beats:
            for line in beat["dialogue"]:
                if cast and line["character"] not in cast:
                    problems.append(f"{line['character']} is not a character in the series bible")
        for claim in out["claims"]:
            if claim.get("allowed_claim_id") not in allowed:
                problems.append(f"story claim '{claim['text'][:40]}' is not one of the bible's allowed_claims")
        if ending["kind"] != "cliffhanger" or not ending["comment_cta"].strip():
            problems.append("a story part must end on a cliffhanger with a comment CTA")
        if ending["end_card"] != ["തുടരും", "wordmark"]:
            problems.append("story end_card must be exactly ['തുടരും', 'wordmark']")
        for text in on_screen:
            if textcheck.PART_LABEL.search(text):
                problems.append(f"no 'Part N' label inside the video: {text!r}")
        for text in texts:
            if textcheck.contains_any(text, textcheck.SALES_PITCH):
                problems.append(f"no sales pitch inside a story: {text[:50]!r}")
        if not any(b["purpose"] == "climax" for b in beats):
            problems.append("a story needs a climax beat")
    else:
        if ending["end_card"] != ["wordmark"]:
            problems.append("end_card must be ['wordmark'] (2 s max, no long outro)")
    if kind == "product":
        purposes = [b["purpose"] for b in beats]
        for needed in ("problem", "turn", "cta"):
            if needed not in purposes:
                problems.append(f"product framework needs a '{needed}' beat")
        if sum(p in ("solution", "proof", "result") for p in purposes) < 3:
            problems.append("product framework needs 3 outcome moments (solution/proof/result beats)")
        cta = " ".join(b["narration"] + " " + b["on_screen_text"] for b in beats if b["purpose"] == "cta")
        if "rocduert.com" not in cta.lower():
            problems.append("the CTA must point to rocduert.com")
    if kind == "brand":
        for text in texts:
            found = textcheck.contains_any(text, textcheck.SERVICE_WORDS)
            if found:
                problems.append(f"brand videos name no products or services (found {found} in {text[:40]!r})")
            if any(p.lower() in text.lower() for p in textcheck.PORTFOLIO):
                problems.append("brand videos name no portfolio products")
    if kind == "skill":
        if sum(b["purpose"] == "step" for b in beats) < 3:
            problems.append("skill framework needs 3 'step' beats")
        tail = " ".join(b["narration"] + " " + b["on_screen_text"] for b in beats[-2:]).lower()
        if "follow" not in tail:
            problems.append("end the skill video with 'follow for one new skill every day'")
    return problems


def _apply_script(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    write_json(job.dir / "script.json", out)
    job.state["title"] = out["title"]
    job.state["hook_archetype"] = out["hook"]["archetype"]
    job.state["description"] = out["caption_seed"]
    job.state["hashtags"] = list(out["hashtags"])
    job.tick(ctx.clock, "hook", _item_text(ctx, "hook"), f"{out['hook']['archetype']}: {out['hook']['spoken'][:80]}")
    job.tick(ctx.clock, "script", _item_text(ctx, "script"), f"{job.state['type']} framework, re-hook placed")
    if job.stage == "SCRIPT":
        job.set_stage(ctx.clock, "SHOTLIST", "script accepted")


register(TaskDef("script", SCRIPT_SCHEMA, _build_script, _check_script, _apply_script, creative=True))


# --------------------------------------------------------------------------- shotlist
SHOT = {
    "type": "object",
    "required": [
        "id",
        "beat_id",
        "duration_edit_s",
        "gen_frames",
        "tier",
        "keyframe",
        "motion",
        "negative_prompt",
        "characters",
        "speaking",
        "speaker_visibility",
        "hold",
        "on_screen_text",
        "overlay",
        "reel",
        "risk_notes",
    ],
    "properties": {
        "id": {"type": "string", "pattern": "^s[0-9]{2}$"},
        "beat_id": {"type": "string"},
        "duration_edit_s": {"type": "number", "minimum": 0.5, "maximum": 6.0},
        "gen_frames": {"type": "integer", "minimum": 17, "maximum": 121},
        "tier": {"enum": ["hero", "standard"]},
        "keyframe": {
            "type": "object",
            "required": ["mode", "prompt", "refs"],
            "properties": {
                "mode": {"enum": ["txt2img", "edit"]},
                "prompt": {"type": "string", "minLength": 20},
                "refs": {"type": "array", "items": {"type": "string"}},
            },
        },
        "motion": {
            "type": "object",
            "required": ["prompt", "camera"],
            "properties": {
                "prompt": {"type": "string", "minLength": 10},
                "camera": {"enum": list(textcheck.CAMERA_MOVES)},
            },
        },
        "negative_prompt": {"type": "string"},
        "characters": {"type": "array", "items": {"type": "string"}},
        "speaking": {
            "type": ["object", "null"],
            "properties": {"character": {"type": "string"}, "line_id": {"type": "string"}},
        },
        "speaker_visibility": {"enum": VISIBILITY},
        "hold": {"type": "boolean"},
        "on_screen_text": {"type": "string"},
        "overlay": {
            "type": ["object", "null"],
            "properties": {
                "kind": {"enum": OVERLAY_KINDS},
                "lines": {"type": "array", "items": {"type": "string"}},
                "highlight": {"type": "string"},
                "position": {"enum": ["center", "upper", "lower"]},
            },
        },
        "reel": {"type": "boolean"},
        "risk_notes": {"type": "string"},
    },
}
SHOTLIST_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["shots", "refs_needed"],
        "properties": {
            "shots": {"type": "array", "minItems": 4, "maxItems": 60, "items": SHOT},
            "refs_needed": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["character", "description"],
                    "properties": {"character": {"type": "string"}, "description": {"type": "string", "minLength": 20}},
                },
            },
            "checklist_extra": {"type": "object"},
        },
    }
)


def _tier_fps(ctx: Ctx, tier: str) -> int:
    entry = capabilities.tier_model(ctx.caps, tier)
    return int(entry.get("fps", 16 if tier == "hero" else 24))


def _build_shotlist(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    files = [_job_files(ctx, job)["script"], "VIDEO_PLAYBOOK.md", "ROCDUERT_CONTEXT.md"]
    if job.state["type"] == "story":
        files += _series_files(ctx, job.state.get("series"))
    lips = capabilities.lip_sync(ctx.caps)
    lip_rule = (
        "A lip-sync model is available: speaking shots may use speaker_visibility 'lips_synced'."
        if lips
        else "No lip-sync model on the iPad: re-block every spoken line so the line plays over reactions, "
        "over-the-shoulder, backs, hands, listeners or wide shots (speaker_visibility one of off_screen, back, "
        "over_shoulder, wide, hands, listener, silhouette). Never show the speaker's moving lips; no 'talking', "
        "'speaking', 'mouth' or 'lips' in the prompts of speaking shots."
    )
    extra = [
        t for k, t in gate.checklist_items(ctx.paths.playbook.read_text(encoding="utf-8")) if k.startswith("extra")
    ]
    return {
        "title": "Write the shot list",
        "read_first": files,
        "instructions": (
            "Turn the script into shots (playbook sections 5-8). Every shot is a real motion clip from Wan "
            "image-to-video: keyframe prompt (what), motion prompt (how it moves: ONE motion), camera = ONE move "
            "from the list. tier 'hero' for every shot in the first 3 s (hook) and in the climax beat, 'standard' "
            "otherwise. gen_frames must be 4n+1 (49, 81, 121) and give at least duration_edit_s + 0.2 s of footage "
            f"(hero fps {_tier_fps(ctx, 'hero')}, standard fps {_tier_fps(ctx, 'standard')}). Pace map: hook shots "
            "<= 1.6 s (story <= 2 s), first 30 s <= 3.2 s (story <= 5 s), middle <= 5.5 s, climax shots <= 2.2 s. "
            "Shots with characters use keyframe mode 'edit' with refs = the character names (series refs or the "
            "refs_needed sheets). Keyframe prompts never ask for text, logos, UI or screens with content: screens, "
            "UI, timers and labels are overlays (overlay field) rendered in finishing. Avoid complex hands, fights, "
            "crowds, mirrors, reading text: re-plan them as reactions, close-ups, silhouettes or objects and say so "
            f"in risk_notes. hold=true only for a planned still beat of at most 1.0 s. {lip_rule} reel=true for "
            "shots of beats in the Reel cut. negative_prompt: start from the playbook baseline. Look: realistic "
            "live-action film only (owner rule): describe real people, places, light and lens; never cartoon, anime, "
            "3D render, CGI, illustration or 'stylized'. The pipeline adds the photorealistic look words itself."
            + (f" Also confirm these extra checklist items in checklist_extra: {extra}" if extra else "")
        ),
        "context": {"lip_sync_available": lips, "camera_moves": list(textcheck.CAMERA_MOVES)},
    }


def _check_shotlist(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    script = read_json(job.dir / "script.json")
    beats = {b["id"]: b for b in script["beats"]}
    kind = job.state["type"]
    lips = capabilities.lip_sync(ctx.caps)
    cast: set[str] = set()
    if kind == "story" and job.state.get("series"):
        cast = {c["name"] for c in series.load_bible(ctx.paths, job.state["series"]).get("characters", [])}
    sheet_chars = {r["character"] for r in out["refs_needed"]}
    line_ids = {d["id"] for b in script["beats"] for d in b["dialogue"]}
    ids: list[str] = []
    t = 0.0
    total_reel = 0.0
    for shot in out["shots"]:
        sid = shot["id"]
        ids.append(sid)
        beat = beats.get(shot["beat_id"])
        if beat is None:
            problems.append(f"{sid}: unknown beat {shot['beat_id']}")
            continue
        dur = float(shot["duration_edit_s"])
        frames = int(shot["gen_frames"])
        if not textcheck.is_4n_plus_1(frames):
            problems.append(f"{sid}: gen_frames {frames} is not 4n+1")
        fps = _tier_fps(ctx, shot["tier"])
        if frames / fps < dur + 0.2:
            problems.append(f"{sid}: {frames} frames at {fps} fps is too short for {dur} s in the edit")
        if t < 3.0 and shot["tier"] != "hero":
            problems.append(f"{sid}: hook shots (first 3 s) must be tier hero")
        if beat["purpose"] == "climax" and shot["tier"] != "hero":
            problems.append(f"{sid}: climax shots must be tier hero")
        limit = _pace_limit(kind, t, beat["purpose"])
        if dur > limit:
            problems.append(f"{sid}: {dur} s is too long here (pace map allows {limit} s)")
        if shot["hold"] and dur > 1.0:
            problems.append(f"{sid}: a hold shot may last at most 1.0 s")
        prompt = shot["keyframe"]["prompt"]
        bad = textcheck.contains_any(prompt, textcheck.BANNED_PROMPT_WORDS)
        if bad:
            problems.append(f"{sid}: keyframe prompt asks for {bad}; text/UI/logos are overlays, never generated")
        problems += _likeness_problems(sid, prompt, shot["motion"]["prompt"])
        extra_cams = [w for w in textcheck.camera_words(shot["motion"]["prompt"]) if w not in shot["motion"]["camera"]]
        if extra_cams:
            problems.append(f"{sid}: motion prompt adds camera moves {extra_cams}; one camera move per shot")
        risky = textcheck.contains_any(shot["motion"]["prompt"] + " " + prompt, textcheck.RISKY_ACTIONS)
        if risky:
            problems.append(f"{sid}: risky action {risky}; re-plan it (playbook section 6)")
        if shot["characters"]:
            if shot["keyframe"]["mode"] != "edit":
                problems.append(f"{sid}: shots with characters use keyframe mode 'edit' from reference images")
            for name in shot["characters"]:
                if name not in cast and name not in sheet_chars:
                    problems.append(f"{sid}: {name} has no series refs and no refs_needed sheet")
        if shot["speaking"]:
            if shot["speaking"].get("line_id") not in line_ids:
                problems.append(f"{sid}: speaking.line_id is not a dialogue id in the script")
            vis = shot["speaker_visibility"]
            if vis == "none" or (vis == "lips_synced" and not lips):
                problems.append(
                    f"{sid}: re-block the spoken line (no lip-sync model): pick off_screen/back/over_shoulder/wide/hands/listener/silhouette"
                )
            if not lips and textcheck.contains_any(prompt + " " + shot["motion"]["prompt"], SPEAKING_WORDS):
                problems.append(f"{sid}: no talking/lips in prompts of a speaking shot (no lip-sync model)")
        if textcheck.word_count(shot["on_screen_text"]) > 6:
            problems.append(f"{sid}: on-screen text max 6 words")
        if kind == "story" and textcheck.PART_LABEL.search(shot["on_screen_text"]):
            problems.append(f"{sid}: no 'Part N' label inside the video")
        if shot["reel"] != bool(beat["reel"]):
            problems.append(f"{sid}: reel flag must match its beat")
        if shot["reel"]:
            total_reel += dur
        t += dur
    if len(set(ids)) != len(ids):
        problems.append("shot ids must be unique")
    target = float(script["duration_s"])
    if not target * 0.9 - 0.5 <= t <= target * 1.1 + 0.5:
        problems.append(f"shots add up to {t:.1f} s; the script's beats need about {target:.1f} s")
    covered = {s["beat_id"] for s in out["shots"]}
    missing = [b for b in beats if b not in covered]
    if missing:
        problems.append(f"beats without shots: {missing}")
    return problems


def _pace_limit(kind: str, t: float, purpose: str) -> float:
    story = kind == "story"
    if purpose == "climax":
        return 2.2
    if t < 3.0:
        return 2.0 if story else 1.6
    if t < 30.0:
        return 5.0 if story else 3.2
    return 5.5


def _apply_shotlist(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    for shot in out["shots"]:
        shot["negative_prompt"] = textcheck.ensure_negative(shot["negative_prompt"])
    write_json(job.dir / "shotlist.json", out)
    job.tick(ctx.clock, "shotlist", _item_text(ctx, "shotlist"), f"{len(out['shots'])} real-motion shots")
    for key, text in gate.checklist_items(ctx.paths.playbook.read_text(encoding="utf-8")):
        if key.startswith("extra") and text in (out.get("checklist_extra") or {}):
            job.tick(ctx.clock, key, text, str(out["checklist_extra"][text])[:200])
    if job.stage == "SHOTLIST":
        job.set_stage(ctx.clock, "REFS", "shot list accepted")


register(TaskDef("shotlist", SHOTLIST_SCHEMA, _build_shotlist, _check_shotlist, _apply_shotlist, creative=True))


# --------------------------------------------------------------------------- replan (ladder level 2)
REPLAN_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["replace", "shots"],
        "properties": {
            "replace": {"type": "array", "minItems": 2, "items": {"type": "string"}},
            "shots": {"type": "array", "minItems": 1, "items": SHOT},
        },
    }
)


def _build_replan(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": "Behind schedule: re-plan pending standard shots into fewer, longer shots",
        "read_first": [_job_files(ctx, job)["script"], _job_files(ctx, job)["shotlist"]],
        "instructions": (
            "The iPad is behind schedule (deadline ladder level 2). Replace some of these pending standard shots "
            f"{params.get('candidates')} with FEWER, longer shots that cover the same beats and keep real motion "
            "(one motion + one camera move each; gen_frames 4n+1, at most 121). List the replaced ids in "
            "'replace' and give the new shots with new ids (s60 and up). Same rules as the shot list."
        ),
        "context": params,
    }


def _check_replan(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    candidates = set(params.get("candidates", []))
    if not set(out["replace"]) <= candidates:
        problems.append("only the listed pending standard shots may be replaced")
    if len(out["shots"]) >= len(out["replace"]):
        problems.append("the new plan must have fewer shots than it replaces")
    for shot in out["shots"]:
        if not textcheck.is_4n_plus_1(int(shot["gen_frames"])):
            problems.append(f"{shot['id']}: gen_frames must be 4n+1")
        if textcheck.contains_any(shot["keyframe"]["prompt"], textcheck.BANNED_PROMPT_WORDS):
            problems.append(f"{shot['id']}: keyframe prompt must not ask for text/UI/logos")
        problems += _likeness_problems(shot["id"], shot["keyframe"]["prompt"], shot["motion"]["prompt"])
        if int(shot["id"][1:]) < 60:
            problems.append(f"{shot['id']}: new shots use ids s60 and up")
    return problems


def _apply_replan(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    job.state.setdefault("replans", []).append(out)
    job.log(ctx.clock, "replan_accepted", replaced=out["replace"], new=[s["id"] for s in out["shots"]])


register(TaskDef("replan", REPLAN_SCHEMA, _build_replan, _check_replan, _apply_replan, creative=True))


# --------------------------------------------------------------------------- reangle (third QA retry)
REANGLE_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["shot_id", "keyframe", "motion", "why"],
        "properties": {
            "shot_id": {"type": "string"},
            "keyframe": SHOT["properties"]["keyframe"],
            "motion": SHOT["properties"]["motion"],
            "why": {"type": "string", "minLength": 10},
        },
    }
)


def _build_reangle(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": f"New camera angle for shot {params['shot_id']}",
        "read_first": [ctx.rel(job.dir / "shots" / f"{params['shot_id']}.json"), _job_files(ctx, job)["script"]],
        "instructions": (
            f"Shot {params['shot_id']} failed QA after a new seed and simpler motion (notes: {params.get('notes')}). "
            "Re-plan it from a different camera angle that tells the same beat with simpler, safer real motion "
            "(one motion, one camera move different from the old one). Keep the same characters and refs."
        ),
        "context": params,
    }


def _check_reangle(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if out["shot_id"] != params["shot_id"]:
        problems.append("shot_id does not match the task")
    if out["motion"]["camera"] == params.get("old_camera") and out["keyframe"]["prompt"] == params.get("old_prompt"):
        problems.append("the new angle must change the camera or the framing")
    if textcheck.contains_any(out["keyframe"]["prompt"], textcheck.BANNED_PROMPT_WORDS):
        problems.append("keyframe prompt must not ask for text/UI/logos")
    problems += _likeness_problems(out["shot_id"], out["keyframe"]["prompt"], out["motion"].get("prompt", ""))
    return problems


def _likeness_problems(sid: str, *prompts: str) -> list[str]:
    problems: list[str] = []
    hits = textcheck.contains_any(" ".join(prompts), textcheck.LIKENESS_WORDS)
    if hits:
        problems.append(
            f"{sid}: prompt names a real person or someone else's character/brand {hits}; "
            "use original characters and places only"
        )
    looks = textcheck.stylized_words(*prompts)
    if looks:
        problems.append(
            f"{sid}: prompt asks for a drawn/animated/rendered look {looks}; the owner wants realistic "
            "live-action video only (photorealistic film look)"
        )
    return problems


def _apply_reangle(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    job.state.setdefault("reangles", {})[out["shot_id"]] = out


register(TaskDef("reangle", REANGLE_SCHEMA, _build_reangle, _check_reangle, _apply_reangle, creative=True))


# --------------------------------------------------------------------------- regen (owner's REGEN note)
REGEN_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["summary", "reshoot", "edit_notes"],
        "properties": {
            "summary": {"type": "string", "minLength": 5},
            "reshoot": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["shot_id", "change"],
                    "properties": {
                        "shot_id": {"type": "string"},
                        "change": {"type": "string"},
                        "keyframe": SHOT["properties"]["keyframe"],
                        "motion": SHOT["properties"]["motion"],
                    },
                },
            },
            "edit_notes": {"type": "array", "items": {"type": "string"}},
            "caption": {"type": "string"},
        },
    }
)


def _build_regen(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": "The owner asked for changes (REGEN)",
        "read_first": [
            _job_files(ctx, job)["script"],
            _job_files(ctx, job)["shotlist"],
            ctx.rel(job.dir / "qa" / "report.json"),
        ],
        "instructions": (
            f"The owner replied REGEN with this note: {params.get('note')!r}. Decide the smallest set of changes "
            "that does what the owner asked: shots to regenerate (with new keyframe/motion if needed), and edit "
            "notes for re-editing (captions, order, timing, music). Real motion only."
        ),
        "context": params,
    }


def _check_regen(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    from pipeline.shots import load_shots

    known = set(load_shots(job.dir))
    unknown = [r["shot_id"] for r in out["reshoot"] if r["shot_id"] not in known]
    problems = [f"unknown shot ids: {unknown}"] if unknown else []
    if not out["reshoot"] and not out["edit_notes"] and not out.get("caption"):
        problems.append("REGEN needs at least one reshoot, edit note or caption change")
    return problems


def _apply_regen(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    job.state.setdefault("regens", []).append(out)


register(TaskDef("regen", REGEN_SCHEMA, _build_regen, _check_regen, _apply_regen, creative=True))


def endcard_seconds(kind: str) -> float:
    """Story parts: 'തുടരും' 2 s + wordmark 2 s (ROCDUERT rule 5). Others: a 2 s wordmark card (playbook 8)."""
    return 4.0 if kind == "story" else 2.0


def ceil_div(a: int, b: int) -> int:
    return math.ceil(a / b)


# --------------------------------------------------------------------------- recap (after a story part is posted)
RECAP_SCHEMA = with_task_id(
    {
        "type": "object",
        "required": ["episode", "title", "plot_so_far", "open_threads", "character_states", "visual_look", "ends_on"],
        "properties": {
            "episode": {"type": "integer", "minimum": 1},
            "title": {"type": "string"},
            "plot_so_far": {"type": "string", "minLength": 20},
            "open_threads": {"type": "array", "items": {"type": "string"}},
            "character_states": {"type": "object"},
            "visual_look": {"type": "string"},
            "ends_on": {"type": "string"},
        },
    }
)


def _build_recap(ctx: Ctx, job: Job, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": f"Write recap.json for episode {params['episode']}",
        "read_first": [_job_files(ctx, job)["script"], *_series_files(ctx, job.state.get("series"))],
        "instructions": (
            f"Episode {params['episode']} of the series was approved and posted. Write its recap for future "
            "episodes: plot so far (whole series), open threads, each main character's state, the visual look "
            "used, and exactly what it ends on. Only what is in the script; nothing invented."
        ),
        "context": params,
    }


def _check_recap(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> list[str]:
    return [] if out["episode"] == params["episode"] else [f"episode must be {params['episode']}"]


def _apply_recap(ctx: Ctx, job: Job, out: dict[str, Any], params: dict[str, Any]) -> None:
    name = job.state["series"]
    write_json(series.episode_dir(ctx.paths, name, int(out["episode"])) / "recap.json", out)
    series.advance_episode(ctx.paths, name, int(out["episode"]))
    job.state["recap_written"] = True


register(TaskDef("recap", RECAP_SCHEMA, _build_recap, _check_recap, _apply_recap, creative=True))
