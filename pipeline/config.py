"""Where things live in the repo, and the owner's settings (``topics.json``, ``playbook/brand.json``).

Secrets never live here: the cloud reads ``AUTOPILOT_GITHUB_TOKEN`` (and optionally ``GEMINI_API_KEY``) from
the scheduled task's environment, or from a secrets file outside the repo (see ``secrets_file``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline.jsonio import JsonError, read_json

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = PACKAGE_DIR.parent

TOKEN_ENV = "AUTOPILOT_GITHUB_TOKEN"  # noqa: S105 - the variable NAME, not a secret
SECRETS_ENV = "AUTOPILOT_SECRETS_FILE"
DEFAULT_SECRETS = Path.home() / ".config" / "studio-autopilot" / "secrets.json"


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def jobs(self) -> Path:
        return self.root / "jobs"

    @property
    def playbook(self) -> Path:
        return self.root / "VIDEO_PLAYBOOK.md"

    @property
    def context(self) -> Path:
        return self.root / "ROCDUERT_CONTEXT.md"

    @property
    def learnings(self) -> Path:
        return self.root / "playbook" / "learnings.md"

    @property
    def brand(self) -> Path:
        return self.root / "playbook" / "brand.json"

    @property
    def topics(self) -> Path:
        return self.root / "topics.json"

    @property
    def capabilities(self) -> Path:
        return self.root / "ipad" / "capabilities.json"

    @property
    def ipad_status(self) -> Path:
        return self.root / "ipad" / "status.json"

    @property
    def series(self) -> Path:
        return self.root / "series"

    @property
    def voices(self) -> Path:
        return self.root / "voices"

    @property
    def assets(self) -> Path:
        return self.root / "assets"

    @property
    def fonts(self) -> Path:
        return self.root / "assets" / "fonts"

    @property
    def local(self) -> Path:
        """Untracked scratch space (.gitignored): session id, downloads, renders before upload."""
        return self.root / ".autopilot"

    @property
    def cache(self) -> Path:
        return self.local / "cache"

    def job_dir(self, job_date: str) -> Path:
        return self.jobs / job_date

    def work_dir(self, job_date: str) -> Path:
        return self.local / "work" / job_date


def paths_from_env() -> Paths:
    root = os.environ.get("AUTOPILOT_ROOT")
    return Paths(Path(root).resolve() if root else DEFAULT_ROOT)


DEFAULT_SETTINGS: dict[str, Any] = {
    "timezone": "Asia/Kolkata",
    "rotation": {
        "weekly_rhythm": {
            "mon": ["skill"],
            "tue": ["product"],
            "wed": ["story"],
            "thu": ["skill"],
            "fri": ["brand", "product"],
            "sat": ["story"],
            "sun": ["skill"],
        },
        "product_order": [
            "product_crm",
            "product_app",
            "product_website",
            "product_ecommerce",
            "product_ai",
            "product_design",
            "product_cloud",
        ],
        "product_gap_days": 7,
        "active_series": "onnara-lakshathinte-swapnam",
    },
    "queue": [],
    "qa": {
        "motion_min_mean_diff": 0.6,
        "freeze_noise_db": -50,
        "freeze_max_s": 1.0,
        "black_max_s": 0.5,
        "silence_max_s": 1.2,
        "lufs_min": -16.0,
        "lufs_max": -13.0,
        "av_sync_max_s": 0.1,
        "visual_min_score": 8,
    },
    "deadline": {
        "behind_margin_h": 6,
        "modal_margin_h": 4,
        "ipad_unreachable_h": 3,
        "cloud_finish_h": 1.5,
        "stale_running_min": 50,
    },
    "fallbacks": {"modal": {"enabled": False, "credit_confirmed_until": None}},
    "email": {"reminder_hours_ist": [9, 18], "subject_tag": "[Rocduert Autopilot]"},
    "publishing": {
        "media_repo": "Raeeeesss/rocduert-media",
        "reel_platforms": ["instagram", "facebook", "threads", "linkedin"],
        "full_platforms": ["youtube"],
        "tools": {
            "instagram": "metricool",
            "facebook": "metricool",
            "threads": "metricool",
            "youtube": "metricool",
            "linkedin": "buffer",
        },
        "posting_time_ist": "19:00",
    },
    "repo": {"slug": "", "branch": "main"},
    "voice": {"en": {"backend": "kokoro", "voice": "am_michael", "speed": 1.0}},
    "language_default": "en",
}


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Settings:
    data: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_SETTINGS))

    @classmethod
    def load(cls, paths: Paths) -> Settings:
        raw = read_json(paths.topics, default={})
        if not isinstance(raw, dict):
            raise JsonError("topics.json must hold a JSON object")
        return cls(_merge(DEFAULT_SETTINGS, raw))

    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.data
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node


def load_brand(paths: Paths) -> dict[str, Any]:
    brand = read_json(paths.brand)
    if not isinstance(brand, dict):
        raise JsonError("playbook/brand.json must hold a JSON object")
    return brand


def read_secret(name: str) -> str:
    """A secret from the environment, else from the secrets file outside the repo. '' when absent.

    Never printed, logged or written into the repo.
    """
    value = os.environ.get(name, "").strip()
    if value:
        return value
    file = Path(os.environ.get(SECRETS_ENV, str(DEFAULT_SECRETS)))
    try:
        data = read_json(file, default={})
    except JsonError:
        return ""
    if isinstance(data, dict) and isinstance(data.get(name), str):
        return str(data[name]).strip()
    return ""
