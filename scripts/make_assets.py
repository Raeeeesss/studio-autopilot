"""Build the committed assets from free sources (run once; outputs are committed):

    python -I scripts/make_assets.py --fonts-src <folder with the downloaded Google Fonts files> --out assets

- Fonts (SIL OFL 1.1, no Reserved Font Name): static instances of Manrope 800/600/500 and Anek Malayalam 700,
  cut from the variable fonts in github.com/google/fonts, with their own family names so libass finds them.
  The source files must match the pinned SHA-256 below.
- LUT: a mild film grade (soft S-curve, slightly lifted green shadows, a little less saturation). No orange/teal.
- SFX: whoosh + hit, synthesized here (no third-party audio).
- Music: three short loops synthesized here (no third-party audio, so no licence question).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess  # nosec B404 - fixed ffmpeg argument list
import wave
from pathlib import Path

import numpy as np

SOURCES = {
    "Manrope[wght].ttf": "3ae11c49db0455a3cc33e37d380f20fdb8c7f8b41dc07625c177e3d87a9d6ae6",
    "AnekMalayalam[wdth,wght].ttf": "319ccd3dc61afce2a5f2e5f3ce16f555c1f385390e80d12af7b9d017dd4993fe",
    "OFL-Manrope.txt": "58172e0c0fac2cda8a37b348164bb55e44b0e69051e557e92b1d3f6910141f7b",
    "OFL-AnekMalayalam.txt": "de62be758bba267e653a5f457dfebb4680957e2c343eb3e7de15aff4746bed05",
}
INSTANCES = [
    # (source, axes, family, file)
    ("Manrope[wght].ttf", {"wght": 800}, "Manrope ExtraBold", "Manrope-ExtraBold.ttf"),
    ("Manrope[wght].ttf", {"wght": 600}, "Manrope SemiBold", "Manrope-SemiBold.ttf"),
    ("Manrope[wght].ttf", {"wght": 500}, "Manrope Medium", "Manrope-Medium.ttf"),
    ("AnekMalayalam[wdth,wght].ttf", {"wght": 700, "wdth": 100}, "Anek Malayalam Bold", "AnekMalayalam-Bold.ttf"),
]
RATE = 48000


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- fonts
def make_fonts(src: Path, out: Path) -> None:
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    for name, digest in SOURCES.items():
        got = sha256(src / name)
        if got != digest:
            raise SystemExit(f"{name}: SHA-256 {got} does not match the pinned value; not used")
    out.mkdir(parents=True, exist_ok=True)
    for source, axes, family, file in INSTANCES:
        font = TTFont(src / source)
        static = instantiateVariableFont(font, axes, inplace=False)
        names = static["name"]
        postscript = family.replace(" ", "-")
        for record in list(names.names):
            if record.nameID in (16, 17, 25):
                names.removeNames(nameID=record.nameID)
        names.setName(family, 1, 3, 1, 0x409)
        names.setName("Regular", 2, 3, 1, 0x409)
        names.setName(family, 4, 3, 1, 0x409)
        names.setName(postscript, 6, 3, 1, 0x409)
        names.setName(f"{postscript}-studio-autopilot-instance", 3, 3, 1, 0x409)
        static["OS/2"].usWeightClass = int(axes["wght"])
        static["OS/2"].fsSelection = (static["OS/2"].fsSelection & ~0b1100001) | 0b1000000  # REGULAR bit only
        static["head"].macStyle = 0
        static.save(out / file)
        print(f"font {file}: {family}")
    shutil.copyfile(src / "OFL-Manrope.txt", out / "OFL-Manrope.txt")
    shutil.copyfile(src / "OFL-AnekMalayalam.txt", out / "OFL-AnekMalayalam.txt")


# --------------------------------------------------------------------------- LUT
def make_lut(out: Path, size: int = 17) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ['TITLE "rocduert_film"', f"LUT_3D_SIZE {size}", "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                rgb = np.array([r, g, b], dtype=float) / (size - 1)
                rgb = 0.5 + (rgb - 0.5) * 1.06  # a little contrast
                rgb = rgb + 0.035 * np.sin(math.pi * (rgb - 0.5)) * 0.5  # soft S-curve
                luma = float(rgb @ np.array([0.2126, 0.7152, 0.0722]))
                rgb = luma + (rgb - luma) * 0.92  # slightly less saturation
                shadow = max(0.0, 0.35 - luma) / 0.35
                rgb = rgb + shadow * np.array([-0.004, 0.012, 0.004])  # lifted, slightly green shadows
                rgb = np.clip(rgb, 0.0, 1.0)
                lines.append(f"{rgb[0]:.6f} {rgb[1]:.6f} {rgb[2]:.6f}")
    out.write_text("\n".join(lines) + "\n", encoding="ascii")
    print(f"lut {out.name}")


# --------------------------------------------------------------------------- audio helpers
def write_wav(path: Path, audio: np.ndarray, rate: int = RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.clip(audio, -1.0, 1.0)
    pcm = (data * 32767).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())


def _noise(n: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(n)


def _lowpass(x: np.ndarray, alpha: float) -> np.ndarray:
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc += alpha * (v - acc)
        y[i] = acc
    return y


def make_sfx(folder: Path) -> None:
    n = int(0.6 * RATE)
    t = np.arange(n) / RATE
    noise = _noise(n, 3)
    sweep = np.empty(n)
    acc = 0.0
    for i in range(n):  # a band sweeping up then down: the 'whoosh'
        alpha = 0.02 + 0.25 * math.sin(math.pi * t[i] / t[-1]) ** 2
        acc += alpha * (noise[i] - acc)
        sweep[i] = acc
    env = np.sin(np.pi * t / t[-1]) ** 2
    whoosh = sweep * env
    write_wav(folder / "whoosh.wav", 0.8 * whoosh / np.max(np.abs(whoosh)))
    n = int(0.9 * RATE)
    t = np.arange(n) / RATE
    body = np.sin(2 * np.pi * (48 + 40 * np.exp(-t * 30)) * t) * np.exp(-t * 6)
    click = _lowpass(_noise(n, 5), 0.3) * np.exp(-t * 60)
    hit = body + 0.4 * click
    write_wav(folder / "hit.wav", 0.9 * hit / np.max(np.abs(hit)))
    print("sfx whoosh.wav hit.wav")


def _note(freq: float, length: float, *, attack: float, release: float, bright: float) -> np.ndarray:
    n = int(length * RATE)
    t = np.arange(n) / RATE
    tone = sum((bright**k) * np.sin(2 * np.pi * freq * (k + 1) * t) / (k + 1) for k in range(5))
    env = np.minimum(1.0, t / max(attack, 1e-3)) * np.minimum(1.0, (length - t) / max(release, 1e-3))
    return np.asarray(tone * np.clip(env, 0.0, 1.0))


def _midi(m: int) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _loop(
    chords: list[list[int]], bpm: float, bars_per_chord: int, *, pulse: bool, bright: float, seed: int
) -> np.ndarray:
    beat = 60.0 / bpm
    bar = 4 * beat
    total = len(chords) * bars_per_chord * bar
    out = np.zeros(int(total * RATE) + 1)
    pos = 0.0
    for chord in chords:
        length = bars_per_chord * bar
        for m in chord:  # pad
            note = _note(_midi(m), length, attack=1.2, release=1.2, bright=bright) * 0.16
            start = int(pos * RATE)
            out[start : start + note.size] += note
        if pulse:  # soft eighth-note pulse on the root, one octave up
            for k in range(int(length / (beat / 2))):
                hit = _note(_midi(chord[0] + 12), beat / 2 * 0.9, attack=0.01, release=0.12, bright=0.35) * 0.07
                start = int((pos + k * beat / 2) * RATE)
                out[start : start + hit.size] += hit * (1.0 if k % 2 == 0 else 0.6)
        pos += length
    air = _lowpass(_noise(out.size, seed), 0.05) * 0.01
    out = out + air
    return out / max(1e-6, float(np.max(np.abs(out)))) * 0.8


def make_music(folder: Path, ffmpeg: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    tracks = {
        "pulse": ([[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]], 100, 2, True, 0.45, ["skill", "product"]),
        "warm": ([[48, 55, 64], [53, 57, 64], [45, 52, 60], [50, 57, 65]], 80, 2, False, 0.35, ["brand", "product"]),
        "story": ([[57, 60, 64], [53, 57, 60], [55, 59, 62], [52, 56, 59]], 70, 2, False, 0.3, ["story"]),
    }
    catalog = {"note": "Synthesized by scripts/make_assets.py: no third-party audio, no licence needed.", "tracks": []}
    for i, (name, (chords, bpm, bars, pulse, bright, types)) in enumerate(tracks.items()):
        audio = _loop(chords, bpm, bars, pulse=pulse, bright=bright, seed=10 + i)
        wav = folder / f"{name}.wav"
        write_wav(wav, audio)
        m4a = folder / f"{name}.m4a"
        subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "aac", "-b:a", "160k", str(m4a)],  # nosec B603
            check=True,
        )
        wav.unlink()
        catalog["tracks"].append({"file": m4a.name, "types": types, "bpm": bpm, "source": "synthesized"})
        print(f"music {m4a.name}")
    (folder / "catalog.json").write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fonts-src", type=Path, help="folder with the pinned Google Fonts downloads")
    parser.add_argument("--out", type=Path, default=Path("assets"))
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg")
    args = parser.parse_args()
    if args.fonts_src:
        make_fonts(args.fonts_src, args.out / "fonts")
    make_lut(args.out / "luts" / "rocduert_film.cube")
    make_sfx(args.out / "audio" / "sfx")
    make_music(args.out / "audio" / "music", args.ffmpeg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
