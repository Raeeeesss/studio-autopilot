"""Text-to-speech backends. All free; none needs a card.

- ``piper``: Piper ONNX voices on CPU. Malayalam: the IMaSC model (8 speakers, model Apache-2.0, trained on the
  IMaSC corpus, CC BY-SA 4.0). Runtime ``piper-tts`` (GPL-3.0) is run as a tool; its licence does not cover
  the audio it makes.
- ``kokoro``: Kokoro-82M ONNX on CPU (weights Apache-2.0) via ``kokoro-onnx`` (MIT). English.
- ``gemini``: Gemini API speech (gemini-3.8-flash-tts), free tier, online; the most natural Malayalam voices
  (needs GEMINI_API_KEY; on the free tier Google may use the text to improve its products; DECISIONS D-VOICE-4).
  A free-tier limit (HTTP 429) raises ``VoiceRateLimited``: the job simply continues in a later hour.
- ``tone``: NOT a voice. Syllable-like test tones for --dry-run, --simulate and tests only.
"""

from __future__ import annotations

import base64
import io
import json
import math
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from pipeline.config import read_secret

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_MODEL = "gemini-3.8-flash-tts"
GEMINI_KEY_ENV = "GEMINI_API_KEY"


class VoiceError(RuntimeError):
    pass


class VoiceRateLimited(VoiceError):
    """The free tier said 'not now' (HTTP 429). Not a failure: try again in a later hour, never pay, never switch
    accounts."""


class Backend(Protocol):
    name: str

    def synth(self, text: str, cfg: dict[str, Any]) -> tuple[np.ndarray, int]: ...


class ToneBackend:
    """Placeholder speech for tests: one short tone burst per syllable-ish chunk. Never used for real jobs."""

    name = "tone"

    def synth(self, text: str, cfg: dict[str, Any]) -> tuple[np.ndarray, int]:
        rate = 16000
        words = [w for w in text.split() if w.strip()]
        parts: list[np.ndarray] = []
        base = float(cfg.get("pitch", 180.0))
        speed = max(0.5, float(cfg.get("speed", 1.0)))
        for i, word in enumerate(words):
            length = (0.09 + 0.045 * min(len(word), 10)) / speed
            t = np.arange(int(length * rate)) / rate
            env = np.sin(np.pi * t / length) ** 2
            tone = 0.3 * env * np.sin(2 * np.pi * (base + 25 * (i % 4)) * t)
            parts.append(tone.astype(np.float32))
            gap = 0.22 if word.endswith((".", "?", "!")) else 0.06
            parts.append(np.zeros(int(gap * rate), dtype=np.float32))
        audio = np.concatenate(parts) if parts else np.zeros(rate // 2, dtype=np.float32)
        return audio, rate


class PiperBackend:
    name = "piper"

    def __init__(self, model_path: Path, config_path: Path | None = None) -> None:
        try:
            from piper_tts import PiperVoice, SynthesisConfig
        except ImportError as exc:  # pragma: no cover - depends on the voice extra
            raise VoiceError("piper-tts is not installed (pip install -r requirements-voice.txt)") from exc
        self._config = SynthesisConfig
        self._voice = PiperVoice.load(str(model_path), config_path=str(config_path) if config_path else None)

    def synth(self, text: str, cfg: dict[str, Any]) -> tuple[np.ndarray, int]:
        conf = self._config(
            speaker_id=int(cfg.get("speaker", 0)),
            length_scale=float(cfg.get("length_scale", 1.0)),
            noise_scale=cfg.get("noise_scale"),
            noise_w_scale=cfg.get("noise_w"),
        )
        chunks = list(self._voice.synthesize(text, conf))
        if not chunks:
            raise VoiceError("Piper produced no audio")
        rate = int(chunks[0].sample_rate)
        audio = np.concatenate([np.asarray(c.audio_float_array, dtype=np.float32) for c in chunks])
        return audio, rate


class KokoroBackend:
    name = "kokoro"

    def __init__(self, model_path: Path, voices_path: Path) -> None:
        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:  # pragma: no cover - depends on the voice extra
            raise VoiceError("kokoro-onnx is not installed (pip install -r requirements-voice.txt)") from exc
        self._k = Kokoro(str(model_path), str(voices_path))

    def synth(self, text: str, cfg: dict[str, Any]) -> tuple[np.ndarray, int]:
        audio, rate = self._k.create(
            text,
            voice=str(cfg.get("voice", "am_michael")),
            speed=float(cfg.get("speed", 1.0)),
            lang=str(cfg.get("lang", "en-us")),
        )
        return np.asarray(audio, dtype=np.float32), int(rate)


class GeminiBackend:
    name = "gemini"

    def __init__(self, key: str | None = None) -> None:
        self._key = key if key is not None else read_secret(GEMINI_KEY_ENV)
        if not self._key:
            raise VoiceError(f"{GEMINI_KEY_ENV} is not set, so Gemini voices are skipped")

    def synth(self, text: str, cfg: dict[str, Any]) -> tuple[np.ndarray, int]:
        item: dict[str, Any] = {"type": "text", "text": text}
        if cfg.get("style"):
            item["annotations"] = [{"type": "speech_metadata", "style": str(cfg["style"])[:300]}]
        body = {
            "model": cfg.get("model", GEMINI_MODEL),
            "input": [{"type": "user_input", "content": [item]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": str(cfg.get("voice", "Kore"))}]},
        }
        req = urllib.request.Request(GEMINI_ENDPOINT, data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("x-goog-api-key", self._key)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 # nosec B310 - fixed https Google host
                reply = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise VoiceRateLimited(
                    "Gemini free-tier limit reached (HTTP 429); continuing in a later hour"
                ) from None
            raise VoiceError(f"Gemini refused the request (HTTP {exc.code}); not retried, never paid for") from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise VoiceError(f"Gemini could not be reached: {str(exc).replace(self._key, '***')[:200]}") from None
        data = None
        for step in reply.get("steps", []) if isinstance(reply, dict) else []:
            for part in step.get("content", []) if step.get("type") == "model_output" else []:
                if isinstance(part, dict) and part.get("type") == "audio" and isinstance(part.get("data"), str):
                    data = part["data"]
        if data is None:
            raise VoiceError("Gemini sent no audio")
        raw = base64.b64decode(data)
        if raw[:4] == b"RIFF":
            return read_wav_bytes(raw)
        pcm = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
        return pcm, 24000


def read_wav_bytes(raw: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(raw)) as w:
        rate = w.getframerate()
        frames = w.readframes(w.getnframes())
        channels = w.getnchannels()
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def write_wav(path: Path, audio: np.ndarray, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    return read_wav_bytes(path.read_bytes())


def db(value: float) -> float:
    return 20 * math.log10(max(value, 1e-9))
