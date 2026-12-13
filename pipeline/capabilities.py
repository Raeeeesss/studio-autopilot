"""``ipad/capabilities.json`` (written by ``ipad/probe.js``): what Draw Things on the iPad can really do.

No job is released to the iPad until a real-motion path is confirmed: an image-to-video run that returned
several different frames (or a video file) through a path the worker can drive.
"""

from __future__ import annotations

from typing import Any

from pipeline.config import Paths
from pipeline.jsonio import read_json

DEFAULT_SECONDS_PER_FRAME = {"hero": 30.0, "standard": 12.0, "fast": 6.0}
KEYFRAME_SECONDS = {"txt2img": 90.0, "edit": 150.0}
UPLOAD_OVERHEAD_S = 90.0


def load(paths: Paths) -> dict[str, Any]:
    data = read_json(paths.capabilities, default={})
    return data if isinstance(data, dict) else {}


def real_motion(caps: dict[str, Any]) -> tuple[bool, str]:
    path = caps.get("real_motion_path") or {}
    if not path.get("confirmed"):
        return False, "ipad/capabilities.json does not confirm a real-motion path yet: run ipad/probe.js"
    via = str(path.get("via", ""))
    if via.startswith("ipad"):
        tiers = caps.get("video", {}).get("tiers", {})
        if not tiers.get("standard") and not tiers.get("hero"):
            return False, "capabilities.json confirms video but names no model for the hero/standard tiers"
    return True, f"real motion confirmed via {via}"


def tier_model(caps: dict[str, Any], tier: str) -> dict[str, Any]:
    """The probe-verified model entry for a tier ('hero', 'standard' or 'fast'), falling back sensibly."""
    video = caps.get("video", {})
    tiers: dict[str, Any] = video.get("tiers", {})
    models: dict[str, Any] = video.get("models", {})
    order = {"hero": ("hero", "standard"), "standard": ("standard", "hero"), "fast": ("fast", "standard", "hero")}
    for name in order.get(tier, (tier,)):
        entry = tiers.get(name)
        if isinstance(entry, str) and models.get(entry, {}).get("ok"):
            return {"model": entry, **models[entry]}
        if isinstance(entry, dict) and entry.get("model") and models.get(entry["model"], {}).get("ok"):
            return {**models[entry["model"]], **entry}
    return {}


def seconds_per_frame(caps: dict[str, Any], tier: str) -> float:
    entry = tier_model(caps, tier)
    value = entry.get("seconds_per_frame")
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_SECONDS_PER_FRAME.get(tier, 20.0)
    return number if number > 0 else DEFAULT_SECONDS_PER_FRAME.get(tier, 20.0)


def lip_sync(caps: dict[str, Any]) -> bool:
    return bool((caps.get("speech_to_video") or {}).get("ok"))


def gen_settings(caps: dict[str, Any], tier: str, frames: int) -> dict[str, Any]:
    """The generation block the cloud writes into a shot: model + the probe's working parameters."""
    entry = tier_model(caps, tier)
    params = dict(entry.get("params", {}))
    params["num_frames"] = frames
    return {
        "tier": tier,
        "model": entry.get("model"),
        "endpoint": entry.get("endpoint", "/sdapi/v1/img2img"),
        "params": params,
        "fps": int(entry.get("fps", 16)),
        "output": entry.get("output", "frames"),
        "seconds_per_frame": seconds_per_frame(caps, tier),  # the worker's 25-minute budget uses this
    }


def keyframe_settings(caps: dict[str, Any], mode: str) -> dict[str, Any]:
    key = "edit" if mode == "edit" else "image"
    entry = caps.get(key, {})
    return {
        "mode": mode,
        "model": entry.get("model"),
        "endpoint": entry.get("endpoint", "/sdapi/v1/img2img" if mode == "edit" else "/sdapi/v1/txt2img"),
        "params": dict(entry.get("params", {})),
    }


def fast_frames(duration_s: float, fps: int, preferred: int = 49) -> int:
    """Frames for the 'fast' setup: 49 by default, more if the edit needs a longer piece (always 4n+1)."""
    needed = max(preferred, int(duration_s * fps * 1.1) + 1)
    return ((needed - 1 + 3) // 4) * 4 + 1
