#!/usr/bin/env bash
# Studio Autopilot: setup script for the Claude cloud environment (SETUP.md step 8).
# Paste the whole file into the environment's "Setup script" box. It installs ffmpeg and the Python packages.
# Free sources only: Ubuntu packages, PyPI. No secrets here.
set -uo pipefail

log() { echo "[autopilot-setup] $*"; }

install_ffmpeg() {
  if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    log "ffmpeg already installed: $(ffmpeg -version | head -1)"
    return 0
  fi
  local SUDO=""
  if [ "$(id -u)" != "0" ] && command -v sudo >/dev/null 2>&1; then SUDO="sudo -n"; fi
  if $SUDO apt-get update -qq && $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg; then
    log "ffmpeg installed from Ubuntu packages"
    return 0
  fi
  log "apt-get failed; trying the static-ffmpeg package from PyPI (downloads the binaries from GitHub)"
  python3 -m pip install --quiet "static-ffmpeg==3.0" || return 1
  python3 - <<'PY' || return 1
import os, pathlib, static_ffmpeg.run as r
ffmpeg, ffprobe = r.get_or_fetch_platform_executables_else_raise()
bin_dir = pathlib.Path.home() / ".local" / "bin"
bin_dir.mkdir(parents=True, exist_ok=True)
for src, name in ((ffmpeg, "ffmpeg"), (ffprobe, "ffprobe")):
    dest = bin_dir / name
    if dest.exists() or dest.is_symlink():
        dest.unlink()
    dest.symlink_to(src)
print("linked", ffmpeg, ffprobe, "into", bin_dir)
PY
  export PATH="$HOME/.local/bin:$PATH"
  grep -q '.local/bin' "$HOME/.bashrc" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
}

install_python() {
  python3 -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
  python3 -m pip install --quiet \
    "pillow==13.0.0" "numpy==2.4.6" \
    "onnxruntime==1.32.0" "piper-tts==1.9.1" "kokoro-onnx==0.6.1"
}

install_ffmpeg || log "WARNING: ffmpeg could not be installed; renders will wait (the pipeline says so)"
install_python || log "WARNING: pip install failed; the run will report the missing package"
# read the filter list into a variable first: with pipefail, "ffmpeg | grep -q" reports a false failure (SIGPIPE)
FILTERS="$(ffmpeg -hide_banner -filters 2>/dev/null || true)"
if printf '%s\n' "$FILTERS" | grep -E '^ *[A-Z.|]* +(ass|subtitles) ' >/dev/null; then
  log "ffmpeg has the subtitles (libass) filter"
else
  log "WARNING: ffmpeg without libass: captions cannot render"
fi
python3 -c "import PIL, numpy; print('[autopilot-setup] python packages OK')"
