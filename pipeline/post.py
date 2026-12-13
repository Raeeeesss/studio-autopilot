"""The English post caption (ROCDUERT rule 9): the script's caption text, both links, the AI line, 3-5 hashtags."""

from __future__ import annotations

from typing import Any

from pipeline import textcheck


def caption(script: dict[str, Any], brand: dict[str, Any]) -> str:
    body = script["caption_seed"].strip()
    site = str(brand["website"]).replace("https://", "").rstrip("/")
    portal = str(brand["work_portal"]).replace("https://", "").rstrip("/")
    tags = " ".join(script.get("hashtags", [])[:5])
    return f"{body}\n\n{site} · {portal}\n\n{brand['disclosure']}\n\n{tags}".strip()


def problems(text: str, brand: dict[str, Any]) -> list[str]:
    return textcheck.caption_problems(text, brand, ai_film=True)
