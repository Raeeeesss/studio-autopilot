"""Brand palette and fonts (``playbook/brand.json``, filled from ROCDUERT_CONTEXT section 2).

Every colour our own graphics use (captions, on-screen text, overlays, end card, thumbnail text) must be in the
palette; QA fails any render whose graphics manifest holds another colour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline.config import Paths, load_brand

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class BrandError(ValueError):
    pass


def norm(hex_colour: str) -> str:
    if not HEX.match(hex_colour):
        raise BrandError(f"not a #RRGGBB colour: {hex_colour!r}")
    return hex_colour.upper()


@dataclass
class Brand:
    data: dict[str, Any]
    root: Path
    used: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, paths: Paths) -> Brand:
        brand = cls(load_brand(paths), paths.root)
        problems = brand.problems()
        if problems:
            raise BrandError("; ".join(problems))
        return brand

    @property
    def palette(self) -> set[str]:
        return {norm(v) for v in self.data.get("palette", {}).values()}

    def colour(self, role: str) -> str:
        """A role's colour (records it as used). Raises if the role is unknown or off-palette."""
        roles: dict[str, str] = self.data.get("roles", {})
        if role not in roles:
            raise BrandError(f"brand.json has no colour role {role!r}")
        value = norm(roles[role])
        if value not in self.palette:
            raise BrandError(f"role {role} uses {value}, which is not in the brand palette")
        self.used.add(value)
        return value

    def rgb(self, role: str) -> tuple[int, int, int]:
        value = self.colour(role)
        return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)

    def font(self, role: str) -> Path:
        fonts: dict[str, str] = self.data.get("fonts", {})
        if role not in fonts:
            raise BrandError(f"brand.json has no font {role!r}")
        return self.root / fonts[role]

    def font_family(self, role: str) -> str:
        return str(self.data.get("font_families", {}).get(role, "Manrope"))

    def problems(self) -> list[str]:
        out: list[str] = []
        palette = self.data.get("palette")
        if not isinstance(palette, dict) or not palette:
            return ["brand.json: palette is empty"]
        for name, value in palette.items():
            if not isinstance(value, str) or not HEX.match(value):
                out.append(f"brand.json: palette {name} is not #RRGGBB")
        valid = {str(v).upper() for v in palette.values() if isinstance(v, str)}
        for role, value in self.data.get("roles", {}).items():
            if str(value).upper() not in valid:
                out.append(f"brand.json: role {role} = {value} is not in the palette")
        for role, rel in self.data.get("fonts", {}).items():
            if not (self.root / rel).is_file():
                out.append(f"brand.json: font {role} file {rel} is missing")
        for key in ("website", "work_portal", "disclosure", "wordmark_text"):
            if not self.data.get(key):
                out.append(f"brand.json: {key} is empty")
        return out


def off_palette(colours: list[str] | set[str], palette: set[str]) -> list[str]:
    bad: list[str] = []
    for value in sorted(set(colours)):
        try:
            if norm(value) not in palette:
                bad.append(value)
        except BrandError:
            bad.append(value)
    return bad
