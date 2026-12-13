"""All on-screen text is ASS subtitles rendered by libass (HarfBuzz shaping, so Malayalam is correct):
word-level captions, hook/on-screen text, overlay labels, end card text and thumbnail titles.

Every colour comes from the brand palette through ``Brand.colour(role)``; ``colours_in`` reads them back out of
the finished .ass file for the QA colour check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline.brand import Brand
from pipeline.textcheck import MALAYALAM

PLAY_W, PLAY_H = 1080, 1920
SAFE_TOP = int(PLAY_H * 0.15)
SAFE_BOTTOM = int(PLAY_H * 0.20)


def ass_colour(hex_colour: str, alpha: int = 0) -> str:
    r, g, b = hex_colour[1:3], hex_colour[3:5], hex_colour[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def ass_inline(hex_colour: str) -> str:
    """Colour for an inline override tag (\\c&HBBGGRR&)."""
    r, g, b = hex_colour[1:3], hex_colour[3:5], hex_colour[5:7]
    return f"&H{b}{g}{r}&".upper()


def colours_in(text: str) -> set[str]:
    """Every colour used in an .ass file, as #RRGGBB."""
    out: set[str] = set()
    for m in re.finditer(r"&H([0-9A-Fa-f]{2})?([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})&?", text):
        b, g, r = m.group(2), m.group(3), m.group(4)
        out.add(f"#{r}{g}{b}".upper())
    return out


def ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    cs = round(seconds * 100)
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def is_ml(text: str) -> bool:
    return bool(MALAYALAM.search(text))


@dataclass
class AssDoc:
    brand: Brand
    events: list[str] = field(default_factory=list)
    caption_raise: int = 0  # QA edit fix 'captions_higher' moves captions up (pixels at 1080x1920)

    def header(self) -> str:
        b = self.brand
        white = ass_colour(b.colour("text_light"))
        ink = ass_colour(b.colour("text_dark"))
        edge = ass_colour(b.colour("edge"))
        shade = ass_colour(b.colour("edge"), 0x60)
        box = ass_colour(b.colour("box"))
        accent = ass_colour(b.colour("accent"))
        head = b.font_family("headline")
        body = b.font_family("body")
        ml = b.font_family("malayalam")
        cap_v = SAFE_BOTTOM + 60 + max(0, min(400, int(self.caption_raise)))
        styles = [
            f"Style: Caption,{head},66,{white},{accent},{edge},{shade},0,0,0,0,100,100,0,0,1,5,0,2,90,90,{cap_v},1",
            f"Style: CaptionML,{ml},70,{white},{accent},{edge},{shade},0,0,0,0,100,100,0,0,1,5,0,2,90,90,{cap_v},1",
            f"Style: OnScreen,{head},84,{white},{accent},{box},{box},0,0,0,0,100,100,0,0,3,18,0,8,80,80,{SAFE_TOP + 70},1",
            f"Style: OnScreenML,{ml},86,{white},{accent},{box},{box},0,0,0,0,100,100,0,0,3,18,0,8,80,80,{SAFE_TOP + 70},1",
            f"Style: Overlay,{body},44,{ink},{accent},{edge},{edge},0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
            f"Style: OverlayML,{ml},46,{ink},{accent},{edge},{edge},0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
            f"Style: EndCard,{head},120,{white},{accent},{edge},{edge},0,0,0,0,100,100,0,0,1,0,0,5,60,60,60,1",
            f"Style: EndCardML,{ml},130,{white},{accent},{edge},{edge},0,0,0,0,100,100,0,0,1,0,0,5,60,60,60,1",
            f"Style: Title,{head},104,{white},{accent},{edge},{shade},0,0,0,0,100,100,0,0,1,6,0,2,80,80,{SAFE_BOTTOM + 120},1",
            f"Style: TitleML,{ml},110,{white},{accent},{edge},{shade},0,0,0,0,100,100,0,0,1,6,0,2,80,80,{SAFE_BOTTOM + 120},1",
        ]
        return "\n".join(
            [
                "[Script Info]",
                "ScriptType: v4.00+",
                f"PlayResX: {PLAY_W}",
                f"PlayResY: {PLAY_H}",
                "WrapStyle: 0",
                "ScaledBorderAndShadow: yes",
                "",
                "[V4+ Styles]",
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding",
                *styles,
                "",
                "[Events]",
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            ]
        )

    def add(self, start: float, end: float, style: str, text: str, layer: int = 0) -> None:
        if end - start < 0.04:
            return
        self.events.append(f"Dialogue: {layer},{ts(start)},{ts(end)},{style},,0,0,0,,{text}")

    def write(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.header() + "\n" + "\n".join(self.events) + "\n", encoding="utf-8")
        return path

    # ----------------------------------------------------------------- builders
    def captions(self, words: list[dict[str, Any]], *, max_chars: int = 30, keywords: set[str] | None = None) -> None:
        """Word-level captions: pages of up to two lines; the spoken word is shown in the accent colour."""
        accent = ass_inline(self.brand.colour("accent"))
        keywords = {k.lower() for k in (keywords or set())}
        pages: list[list[dict[str, Any]]] = []
        page: list[dict[str, Any]] = []
        for word in words:
            text = " ".join(w["w"] for w in [*page, word])
            gap = page and float(word["start"]) - float(page[-1]["end"]) > 0.6
            if page and (len(text) > max_chars * 2 or gap or str(page[-1]["w"]).endswith((".", "?", "!"))):
                pages.append(page)
                page = []
            page.append(word)
        if page:
            pages.append(page)
        for page in pages:
            style = "CaptionML" if any(is_ml(str(w["w"])) for w in page) else "Caption"
            lines = _wrap([str(w["w"]) for w in page], max_chars)
            for i, word in enumerate(page):
                start = float(word["start"])
                end = float(page[i + 1]["start"]) if i + 1 < len(page) else float(word["end"]) + 0.25
                parts: list[str] = []
                index = 0
                for line_no, line in enumerate(lines):
                    rendered = []
                    for token in line:
                        tok = escape(token)
                        if index == i:
                            rendered.append(f"{{\\c{accent}}}{tok}{{\\r}}")
                        elif token.strip(".,!?").lower() in keywords:
                            rendered.append(f"{{\\c{accent}}}{tok}{{\\r}}")
                        else:
                            rendered.append(tok)
                        index += 1
                    parts.append(" ".join(rendered))
                    if line_no < len(lines) - 1:
                        parts.append("\\N")
                self.add(start, end, style, "".join(parts), layer=2)

    def on_screen(self, start: float, end: float, text: str) -> None:
        """Short on-screen text that appears with motion (slide up + fade), at least 1.2 s."""
        if not text.strip():
            return
        end = max(end, start + 1.2)
        style = "OnScreenML" if is_ml(text) else "OnScreen"
        y = SAFE_TOP + 70
        self.add(start, end, style, f"{{\\fad(160,160)\\move(540,{y + 46},540,{y},0,220)\\an8}}{escape(text)}", layer=3)

    def at(self, start: float, end: float, x: int, y: int, text: str, style: str = "Overlay", fade: int = 150) -> None:
        style = style + "ML" if is_ml(text) and not style.endswith("ML") else style
        self.add(start, end, style, f"{{\\an5\\pos({x},{y})\\fad({fade},{fade})}}{escape(text)}", layer=4)

    def end_card(self, start: float, text: str, seconds: float = 2.0) -> None:
        style = "EndCardML" if is_ml(text) else "EndCard"
        self.add(
            start,
            start + seconds,
            style,
            f"{{\\an5\\fad(260,200)\\move(540,1000,540,960,0,500)}}{escape(text)}",
            layer=5,
        )

    def title(self, text: str, accent_word: str | None = None) -> None:
        style = "TitleML" if is_ml(text) else "Title"
        body = escape(text)
        if accent_word and accent_word in text:
            body = body.replace(
                escape(accent_word), f"{{\\c{ass_inline(self.brand.colour('accent'))}}}{escape(accent_word)}{{\\r}}", 1
            )
        self.add(0, 10, style, body)


def _wrap(tokens: list[str], max_chars: int) -> list[list[str]]:
    lines: list[list[str]] = [[]]
    for tok in tokens:
        candidate = " ".join([*lines[-1], tok])
        if lines[-1] and len(candidate) > max_chars and len(lines) < 2:
            lines.append([])
        lines[-1].append(tok)
    return lines
