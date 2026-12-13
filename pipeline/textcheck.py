"""Plain text rules used by the validators (hooks, greetings, product names, sales pitch, caption rules)."""

from __future__ import annotations

import re
from typing import Any

GREETINGS = (
    "hi ",
    "hello",
    "hey ",
    "welcome",
    "so today",
    "today i",
    "in this video",
    "namaskaram",
    "നമസ്കാരം",
)
FILLER = ("basically", "in this video")
SALES_PITCH = ("rocduert.com", "contact us", "hire us", "book a call", "dm us", "call us", "visit our", "sign up")
INVENTED_PRODUCT = re.compile(r"\bRocduert\s+(CRM|App|Apps|Cloud|AI|Suite|Pro|Studio|Commerce|Store|Shop)\b", re.I)
PART_LABEL = re.compile(r"\b(part|episode|ep\.?)\s*\d+\b|ഭാഗം\s*\d+", re.I)
SERVICE_WORDS = (
    "crm",
    "website",
    "web app",
    "e-commerce",
    "ecommerce",
    "mobile app",
    "flutter",
    "react native",
    "ui/ux",
    "hosting",
    "ci/cd",
    "rag",
    "ai agent",
    "automation",
)
PORTFOLIO = (
    "Rocvenue",
    "Buykko",
    "SFR Creative",
    "TwoInOneOrder",
    "Buda Luxe Lighting",
    "London Holidays",
    "TalentAxiss",
    "Plenora",
    "Khoj Cafe",
    "Event Kitchen",
    "Neo Ocular",
    "VroxHub",
)
BANNED_PROMPT_WORDS = (
    "text",
    "logo",
    "watermark",
    "caption",
    "subtitle",
    "letters",
    "typography",
    "words",
    "sign that says",
    "screen showing",
    "displaying",
    "user interface",
    " ui ",
)
# Hard rule: original characters only. Picture/motion prompts must not ask for a real person's likeness or for
# someone else's characters, studios or franchises. A word list cannot know every name: the LLM tasks repeat the
# rule, and this list catches the common slips.
LIKENESS_WORDS = (
    "celebrity",
    "celebrities",
    "famous actor",
    "famous actress",
    "film star",
    "movie star",
    "superstar",
    "lookalike",
    "look-alike",
    "look alike",
    "resembling a famous",
    "looks like a famous",
    "real person",
    "politician",
    "prime minister",
    "chief minister",
    "president of",
    "mohanlal",
    "mammootty",
    "fahadh",
    "dulquer",
    "prithviraj",
    "nivin pauly",
    "tovino",
    "manju warrier",
    "nayanthara",
    "rajinikanth",
    "vijay sethupathi",
    "shah rukh",
    "salman khan",
    "amitabh",
    "narendra modi",
    "rahul gandhi",
    "pinarayi",
    "mahatma gandhi",
    "elon musk",
    "disney",
    "pixar",
    "dreamworks",
    "marvel",
    "dc comics",
    "studio ghibli",
    "ghibli",
    "pokemon",
    "pokémon",
    "pikachu",
    "mickey mouse",
    "spider-man",
    "spiderman",
    "batman",
    "superman",
    "iron man",
    "avengers",
    "harry potter",
    "star wars",
    "naruto",
    "doraemon",
    "chhota bheem",
    "shin-chan",
    "minion*",
    "super mario",
    "sonic the hedgehog",
    "hello kitty",
    "barbie",
)
RISKY_ACTIONS = (
    "fight",
    "punch",
    "crowd",
    "many people",
    "mirror",
    "reading a",
    "reads the",
    "juggl*",
    "dancing",
    "typing fast",
    "shuffling cards",
    "playing piano",
    "playing guitar",
)
CAMERA_MOVES = (
    "fixed camera",
    "slow dolly-in",
    "slow dolly-out",
    "tracking shot following",
    "orbit around subject",
    "crane up",
    "handheld subtle",
    "whip pan",
    "slow push-in",
    "slow pan",
)
_CAMERA_WORDS = ("dolly", "orbit", "crane", "tracking", "whip pan", "pan left", "pan right", "tilt", "zoom")
NEGATIVE_BASELINE = (
    "blurry, distorted face, extra fingers, deformed hands, warped body, flicker, jitter, morphing, text, "
    "watermark, logo, low quality, static image, frozen, cartoon, anime, 3d render, cgi, illustration, painting, "
    "plastic skin, doll face, oversaturated"
)
# Owner, 2026-12-13: "realistic videos only". Every picture and motion prompt gets this look (live-action film,
# original fictional people), and prompts asking for a drawn / animated / rendered look are sent back.
REALISM_KEYFRAME = (
    "photorealistic live-action film still, lifelike original fictional people, natural skin texture with pores, "
    "real Kerala location, natural light, 35mm cinema lens, shallow depth of field, subtle film grain"
)
REALISM_MOTION = "realistic live-action footage, natural real-world motion and physics"
STYLIZED_WORDS = (
    "cartoon*",
    "anime",
    "manga",
    "3d render*",
    "3d animat*",
    "3d style",
    "3d character",
    "cgi",
    "pixar*",
    "claymation",
    "clay animation",
    "stop motion",
    "illustration",
    "illustrated",
    "digital art",
    "concept art",
    "digital painting",
    "oil painting",
    "watercolor",
    "watercolour",
    "pencil sketch",
    "line art",
    "comic book",
    "comic style",
    "toon",
    "toon shading",
    "vector art",
    "low poly",
    "stylized",
    "stylised",
    "chibi",
    "video game",
    "unreal engine",
    "octane render",
    "isometric",
    "flat design",
    "motion graphics",
)
DISCLOSURE = "AI-generated visuals. All characters are fictional."
MALAYALAM = re.compile(r"[ഀ-ൿ]")


def words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", text.strip()) if re.search(r"\w", w)]


def word_count(text: str) -> int:
    return len(words(text))


def starts_with_greeting(text: str) -> bool:
    lowered = " " + text.strip().lower()
    return any(lowered.lstrip().startswith(g.strip()) for g in GREETINGS)


def _needle_pattern(needle: str) -> re.Pattern[str]:
    """Whole words/phrases only ('text' does not match 'texture'); a trailing '*' marks a word stem ('juggl*')."""
    word = needle.strip().lower()
    stem = word.endswith("*")
    body = re.escape(word.rstrip("*"))
    return re.compile(rf"(?<![a-z0-9]){body}" + ("" if stem else r"(?![a-z0-9])"))


def contains_any(text: str, needles: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    return [n for n in needles if _needle_pattern(n).search(lowered)]


def camera_words(text: str) -> list[str]:
    lowered = text.lower()
    return [w for w in _CAMERA_WORDS if w in lowered]


def is_4n_plus_1(frames: int) -> bool:
    return frames >= 5 and (frames - 1) % 4 == 0


def ensure_negative(negative: str) -> str:
    present = negative.lower()
    missing = [t.strip() for t in NEGATIVE_BASELINE.split(",") if t.strip() not in present]
    return ", ".join(x for x in [negative.strip(), *missing] if x)


def ensure_realism(prompt: str, *, motion: bool = False) -> str:
    """Append the live-action look once (keyframe or motion prompt)."""
    look = REALISM_MOTION if motion else REALISM_KEYFRAME
    text = prompt.strip().rstrip(".,; ")
    if look.lower() in text.lower():
        return text
    return f"{text}, {look}" if text else look


def stylized_words(*prompts: str) -> list[str]:
    """Words that ask for a drawn, animated or rendered look (the owner wants realistic video only)."""
    return contains_any(" ".join(prompts), STYLIZED_WORDS)


def hashtags(text: str) -> list[str]:
    return re.findall(r"(?<!\w)#[A-Za-z][A-Za-z0-9_]*", text)


def caption_problems(text: str, brand: dict[str, Any], *, ai_film: bool = True) -> list[str]:
    """ROCDUERT rule 9: English only, both links, 3-5 hashtags, the AI line for AI films."""
    problems: list[str] = []
    if MALAYALAM.search(text):
        problems.append("the post caption must be English only (Malayalam script found)")
    for key in ("website", "work_portal"):
        link = str(brand.get(key, "")).rstrip("/")
        bare = link.replace("https://", "").replace("http://", "")
        if bare and bare.lower() not in text.lower():
            problems.append(f"the caption must include {bare}")
    if re.search(r"rocduert\.in\b", text, re.I):
        problems.append("use rocduert.com, never rocduert.in")
    tags = hashtags(text)
    if not 3 <= len(tags) <= 5:
        problems.append(f"the caption needs 3-5 hashtags (found {len(tags)})")
    if ai_film and DISCLOSURE.lower() not in text.lower():
        problems.append(f"the caption must include: {DISCLOSURE}")
    if INVENTED_PRODUCT.search(text):
        problems.append("the caption names an invented Rocduert product")
    return problems
