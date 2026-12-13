"""Story series: ``series/<name>/bible.json``, ``refs/``, ``episodes/<n>/recap.json`` (+ script/outline).

A story episode may only start when:
- every main character has a reference image in ``refs/`` OR a locked description in the bible. Without an image
  the first episode makes a photorealistic reference sheet from the description on the iPad, and the cloud keeps
  it in ``refs/<name>-generated-<date>.<ext>`` so every later episode uses the same face. Frames the owner puts in
  ``refs/`` (without any watermark) always win over generated ones;
- the episode has dialogue in Malayalam -> an owner-approved Malayalam voice exists (``voices/approved.json``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.config import Paths
from pipeline.jsonio import read_json, write_json

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def series_dir(paths: Paths, name: str) -> Path:
    return paths.series / name


def load_bible(paths: Paths, name: str) -> dict[str, Any]:
    data = read_json(series_dir(paths, name) / "bible.json")
    if not isinstance(data, dict):
        raise ValueError(f"series/{name}/bible.json must be an object")
    return data


def episode_dir(paths: Paths, name: str, number: int) -> Path:
    return series_dir(paths, name) / "episodes" / f"{number:02d}"


def recaps(paths: Paths, name: str) -> list[dict[str, Any]]:
    folder = series_dir(paths, name) / "episodes"
    out: list[dict[str, Any]] = []
    if folder.is_dir():
        for ep in sorted(folder.iterdir()):
            recap = ep / "recap.json"
            if recap.is_file():
                data = read_json(recap)
                if isinstance(data, dict):
                    out.append(data)
    return out


def character_refs(paths: Paths, name: str, character: str) -> list[str]:
    folder = series_dir(paths, name) / "refs"
    if not folder.is_dir():
        return []
    key = character.lower()
    files = [
        f.relative_to(paths.root).as_posix()
        for f in folder.iterdir()
        if f.suffix.lower() in IMAGE_SUFFIXES and f.name.lower().startswith(key)
    ]
    # the owner's own frames first, generated reference sheets after them
    return sorted(files, key=lambda f: ("-generated-" in f.lower(), f))


def character_descriptions(paths: Paths, name: str) -> dict[str, str]:
    bible = load_bible(paths, name)
    return {
        str(c["name"]): str(c.get("description", "")).strip()
        for c in bible.get("characters", [])
        if str(c.get("description", "")).strip()
    }


def approved_voices(paths: Paths) -> dict[str, Any]:
    data = read_json(paths.voices / "approved.json", default={})
    return data if isinstance(data, dict) else {}


def malayalam_voice_ready(paths: Paths, characters: list[str]) -> tuple[bool, str]:
    approved = approved_voices(paths).get("ml", {})
    cast = approved.get("characters", {}) if isinstance(approved, dict) else {}
    missing = [c for c in characters if c not in cast]
    if missing:
        return False, "no owner-approved Malayalam voice for " + ", ".join(missing)
    return True, "voices approved"


def story_readiness(paths: Paths, name: str | None) -> tuple[bool, str]:
    if not name:
        return False, "no active series in topics.json"
    try:
        bible = load_bible(paths, name)
    except (OSError, ValueError) as exc:
        return False, str(exc)
    characters = [str(c["name"]) for c in bible.get("characters", []) if c.get("main", True)]
    described = character_descriptions(paths, name)
    missing_refs = [c for c in characters if not character_refs(paths, name, c) and c not in described]
    if missing_refs:
        return False, "no reference image and no description in the bible for " + ", ".join(missing_refs)
    if bible.get("dialogue_language") == "ml":
        ok, why = malayalam_voice_ready(paths, characters)
        if not ok:
            return False, why
    return True, "ready"


def next_episode(paths: Paths, name: str) -> int:
    return int(load_bible(paths, name).get("next_episode", 1))


def advance_episode(paths: Paths, name: str, finished: int) -> None:
    file = series_dir(paths, name) / "bible.json"
    bible = load_bible(paths, name)
    if int(bible.get("next_episode", 1)) <= finished:
        bible["next_episode"] = finished + 1
        write_json(file, bible)
