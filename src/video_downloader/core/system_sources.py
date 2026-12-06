"""
Discovery of yt-dlp / ffmpeg already installed on the host system.

Search order:
  1. PATH (via shutil.which — covers winget/scoop/choco shims, Homebrew,
     snap, apt, pip user installs on PATH, etc.)
  2. Well-known package-manager locations that are often missing from a
     stale PATH (e.g. right after an install, or when the app was launched
     from an old shell).

Every candidate is verified by actually running `<bin> --version`, so a
broken shim or an unrelated file named ffmpeg.exe is never accepted.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

_VERIFY_TIMEOUT = 10.0

# Known install locations, per OS, appended to PATH during the search.
_KNOWN_DIRS: dict[str, list[Path]] = {
    "windows": [],   # filled by _windows_dirs() (needs env vars at runtime)
    "darwin": [
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        Path("/usr/bin"),
    ],
    "linux": [
        Path("/usr/bin"),
        Path("/usr/local/bin"),
        Path("/snap/bin"),
        Path("/var/lib/flatpak/exports/bin"),
    ],
}

# Maps a directory to a human-readable package-manager label.
_MANAGER_LABELS = (
    ("scoop", "Scoop"),
    ("chocolatey", "Chocolatey"),
    ("winget", "WinGet"),
    ("homebrew", "Homebrew"),
    ("cellar", "Homebrew"),
    ("mambaforge", "Conda"),
    ("miniconda", "Conda"),
    ("anaconda", "Conda"),
)


@dataclass(frozen=True)
class SystemBinary:
    path: Path
    version: str          # best-effort, "unknown" if unparseable
    source: str           # "PATH", "Scoop", "WinGet", ...


# --------------------------------------------------------------------------- #
# Search directories
# --------------------------------------------------------------------------- #

def _windows_dirs() -> list[Path]:
    dirs: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    profile = os.environ.get("USERPROFILE")
    if local:
        base = Path(local)
        dirs += [
            base / "Microsoft" / "WinGet" / "Links",       # winget user links
            base / "scoop" / "shims",                       # scoop (per-user)
            base / "Programs" / "yt-dlp",
            base / ".local" / "bin",                       # pipx / pip --user
        ]
    if programdata:
        dirs.append(Path(programdata) / "chocolatey" / "bin")
    if profile:
        dirs += [
            Path(profile) / "scoop" / "shims",
            Path(profile) / ".localbin",                   # pipx on Windows
        ]
    return dirs


def _extra_dirs() -> list[Path]:
    system = sys.platform
    key = "darwin" if system == "darwin" else "linux" if system.startswith("linux") else "windows"
    dirs = list(_KNOWN_DIRS.get(key, []))
    if key == "windows":
        dirs = _windows_dirs()
    # pip install --user / pipx scripts dir for the running interpreter
    try:
        scripts = Path(sysconfig.get_path("scripts", "nt_user" if key == "windows" else "posix_user"))
        dirs.append(scripts)
    except (KeyError, AssertionError):
        pass
    home = Path.home()
    dirs += [home / ".local" / "bin", home / "bin"]
    return dirs


def _candidates(names: list[str]) -> list[tuple[str, Path]]:
    """Yield (source_label, path) candidates, PATH first, deduplicated."""
    seen: set[Path] = set()
    out: list[tuple[str, Path]] = []

    for name in names:
        found = shutil.which(name)
        if found:
            p = Path(found).resolve()
            if p not in seen:
                seen.add(p)
                out.append(("PATH", p))

    for directory in _extra_dirs():
        try:
            if not directory.is_dir():
                continue
        except OSError:
            continue
        for name in names:
            p = directory / name
            if p.is_file() and p not in seen:
                seen.add(p)
                out.append((_manager_label(directory), p))
    return out


def _manager_label(directory: Path) -> str:
    lowered = str(directory).lower()
    for needle, label in _MANAGER_LABELS:
        if needle in lowered:
            return label
    return directory.name


# --------------------------------------------------------------------------- #
# Verification
# --------------------------------------------------------------------------- #

def _popen_kwargs() -> dict:
    if os.name == "nt":
        # Prevent a console window flashing on every version check.
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


def _run_version(path: Path, args: list[str]) -> str | None:
    """Run `path args` and return stripped stdout, or None on any failure."""
    try:
        result = subprocess.run(
            [str(path), *args],
            capture_output=True,
            text=True,
            timeout=_VERIFY_TIMEOUT,
            **_popen_kwargs(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Version check failed for %s: %s", path, exc)
        return None
    if result.returncode != 0:
        return None
    return (result.stdout or "").strip()


_FFMPEG_VERSION_RE = re.compile(r"version\s+(\S+)")


def _parse_version(text: str) -> str:
    if not text:
        return "unknown"
    first = text.splitlines()[0].strip()
    match = _FFMPEG_VERSION_RE.search(first)
    if match:
        return match.group(1)
    return first if len(first) <= 40 else "unknown"


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def find_yt_dlp() -> SystemBinary | None:
    """Locate and verify a working yt-dlp on this system, or None."""
    for source, path in _candidates(["yt-dlp", "yt-dlp.exe"]):
        output = _run_version(path, ["--version"])
        if output is None:
            log.debug("Candidate yt-dlp at %s failed verification", path)
            continue
        version = _parse_version(output)
        log.info("Found system yt-dlp %s (%s) at %s", version, source, path)
        return SystemBinary(path=path, version=version, source=source)
    return None


def find_ffmpeg() -> tuple[SystemBinary, SystemBinary | None] | None:
    """
    Locate and verify a working ffmpeg on this system.

    Returns (ffmpeg, ffprobe_or_None). ffprobe is optional — the app degrades
    to "always transcode" without it — but package managers almost always
    install both side by side, so the sibling is checked too.
    """
    ffmpeg: SystemBinary | None = None
    for source, path in _candidates(["ffmpeg", "ffmpeg.exe"]):
        output = _run_version(path, ["-version"])
        if output is None:
            log.debug("Candidate ffmpeg at %s failed verification", path)
            continue
        ffmpeg = SystemBinary(
            path=path,
            version=_parse_version(output),
            source=source,
        )
        break
    if ffmpeg is None:
        return None

    # ffprobe: sibling of ffmpeg first (normal layout), then PATH.
    probe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    sibling = ffmpeg.path.parent / probe_name
    if sibling.is_file():
        if _run_version(sibling, ["-version"]) is not None:
            return ffmpeg, SystemBinary(path=sibling, version=ffmpeg.version,
                                        source=ffmpeg.source)
    for source, path in _candidates([probe_name]):
        if _run_version(path, ["-version"]) is not None:
            return ffmpeg, SystemBinary(path=path, version=ffmpeg.version, source=source)

    log.warning(
        "Found system ffmpeg %s at %s but no working ffprobe; "
        "format probing will be unavailable.",
        ffmpeg.version, ffmpeg.path,
    )
    return ffmpeg, None


def find_js_runtime() -> SystemBinary | None:
    """Locate and verify a system Deno, or None.

    Since yt-dlp 2025.11.12, YouTube extraction without an external
    JavaScript runtime is deprecated: yt-dlp prints a warning and silently
    offers fewer formats, and this is expected to get worse over time.
    Deno is yt-dlp's recommended runtime and the only one enabled by
    default, so it is the runtime this app looks for (and provisions when
    missing). Node is supported by yt-dlp but disabled by default for
    security reasons, so it is not treated as a substitute here.
    """
    for source, path in _candidates(["deno", "deno.exe"]):
        output = _run_version(path, ["--version"])
        if output is None:
            log.debug("Candidate deno at %s failed verification", path)
            continue
        version = _parse_version(output).splitlines()[0].strip()
        log.info("Found system Deno %s (%s) at %s", version, source, path)
        return SystemBinary(path=path, version=version, source=source)
    return None
