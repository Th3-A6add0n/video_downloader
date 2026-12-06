from __future__ import annotations

import json
import logging
import platform
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)

USER_AGENT = "VideoDownloader/1.0 (+https://github.com/Th3-A6add0n/video-downloader)"


@dataclass
class ResolvedBinary:
    name: str
    version: str
    url: str
    archive: str                 # "none" | "zip" | "tar.xz" | "tar.gz"
    executables: list[str]
    sha256: str = ""             # empty -> skip verification (log a warning)
    strip_components: int = 0
    source: str = ""             # for diagnostics: "github:yt-dlp", "btbn", "evermeet"


class Resolver(Protocol):
    name: str

    def resolve(self) -> ResolvedBinary: ...


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

_RETRYABLE = (403, 429, 500, 502, 503, 504)
_MAX_ATTEMPTS = 4


class RateLimitedError(RuntimeError):
    """Raised when an upstream host rate-limits us and retries are exhausted."""


def _open_with_retry(req: urllib.request.Request, timeout: float):
    """
    urlopen with bounded exponential backoff for rate-limit / server errors.
    Honors the Retry-After header when present.
    """
    delay = 2.0
    last_exc: Exception | None = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code not in _RETRYABLE or attempt == _MAX_ATTEMPTS - 1:
                if exc.code in (403, 429):
                    raise RateLimitedError(
                        f"The upstream server (HTTP {exc.code}) is rate-limiting "
                        "requests from your network. Wait a few minutes and retry."
                    ) from exc
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                wait = min(float(retry_after), 30.0) if retry_after else delay
            except ValueError:
                wait = delay
            log.warning("HTTP %d from %s; retrying in %.0fs", exc.code, req.full_url, wait)
            time.sleep(wait)
            delay *= 2
    raise RateLimitedError(str(last_exc)) if last_exc else RuntimeError("unreachable")


def _http_json(url: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    with _open_with_retry(req, timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _http_text(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _open_with_retry(req, timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def _latest_release_tag(repo: str, timeout: float = 15.0) -> str:
    """
    Resolve the latest release tag WITHOUT the GitHub REST API.

    github.com/<repo>/releases/latest 302-redirects to /releases/tag/<tag>.
    The plain-HTML endpoint is not subject to the API's strict unauthenticated
    rate limit, so this works on shared/VPN/corporate IPs where the API 403s.
    """
    req = urllib.request.Request(
        f"https://github.com/{repo}/releases/latest",
        headers={"User-Agent": USER_AGENT},
    )
    with _open_with_retry(req, timeout) as r:
        final_url = r.geturl()
    match = re.search(r"/releases/tag/(.+)$", final_url)
    if not match:
        raise RuntimeError(f"Could not determine latest release tag for {repo}")
    return urllib.parse.unquote(match.group(1))


def _norm_arch(machine: str) -> str:
    m = machine.lower()
    return {"amd64": "x86_64", "aarch64": "arm64"}.get(m, m)


def _system() -> str:
    return platform.system().lower()


# --------------------------------------------------------------------------- #
# yt-dlp  (GitHub Releases)
# --------------------------------------------------------------------------- #

class YtDlpResolver:
    """
    Resolves the latest yt-dlp release from GitHub without using the REST API.

    Uses the stable channel by default. To track nightlies, swap REPO to
    "yt-dlp/yt-dlp-nightly-builds" — the asset names are the same.

    Strategy (in order):
      1. Tag via the /releases/latest HTML redirect (no rate limit).
      2. Version-tagged direct asset URLs via /releases/download/<tag>/<asset>.
      3. GitHub REST API only as a last-resort fallback.
    """
    name = "yt-dlp"
    REPO = "yt-dlp/yt-dlp"

    def resolve(self) -> ResolvedBinary:
        asset_name = self._asset_name()
        version = self._resolve_version()

        if version == "latest":
            # Rolling URL: always points at the newest release's asset.
            url = f"https://github.com/{self.REPO}/releases/latest/download/{asset_name}"
            sums_url = f"https://github.com/{self.REPO}/releases/latest/download/SHA2-256SUMS"
        else:
            url = (
                f"https://github.com/{self.REPO}/releases/download/"
                f"{urllib.parse.quote(version)}/{asset_name}"
            )
            sums_url = (
                f"https://github.com/{self.REPO}/releases/download/"
                f"{urllib.parse.quote(version)}/SHA2-256SUMS"
            )

        sha256 = self._fetch_sha(sums_url, asset_name)

        return ResolvedBinary(
            name=self.name,
            version=version,
            url=url,
            archive="none",
            executables=[asset_name],
            sha256=sha256,
            source=f"github:{self.REPO}",
        )

    def _resolve_version(self) -> str:
        """Tag via HTML redirect; fall back to the REST API; then 'latest'."""
        try:
            return _latest_release_tag(self.REPO)
        except Exception as exc:  # noqa: BLE001
            log.warning("Redirect tag lookup failed for %s: %s", self.REPO, exc)
        try:
            release = _http_json(f"https://api.github.com/repos/{self.REPO}/releases/latest")
            return release["tag_name"]
        except Exception as exc:  # noqa: BLE001
            log.warning("API fallback failed for %s: %s; using rolling 'latest' URLs", self.REPO, exc)
            return "latest"

    def _asset_name(self) -> str:
        system = _system()
        arch = _norm_arch(platform.machine())
        if system == "windows":
            return "yt-dlp.exe"
        if system == "darwin":
            return "yt-dlp_macos"
        if system == "linux":
            return {
                "x86_64": "yt-dlp_linux",
                "arm64": "yt-dlp_linux_aarch64",
                "armv7l": "yt-dlp_linux_armv7l",
            }.get(arch, "yt-dlp_linux")
        raise RuntimeError(f"Unsupported platform for yt-dlp: {system}/{arch}")

    @staticmethod
    def _fetch_sha(sums_url: str, target: str) -> str:
        try:
            text = _http_text(sums_url)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not fetch yt-dlp checksums: %s", exc)
            return ""
        for line in text.splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[1] == target:
                return parts[0].lower()
        return ""


# --------------------------------------------------------------------------- #
# FFmpeg — Windows / Linux  (BtbN/FFmpeg-Builds)
# --------------------------------------------------------------------------- #

class BtbNFfmpegResolver:
    """
    Resolves the latest BtbN FFmpeg static build.

    BtbN publishes a rolling `latest` tag plus a `checksums.sha256` asset
    that covers every archive in the release.
    """
    name = "ffmpeg"
    REPO = "BtbN/FFmpeg-Builds"
    BASE = f"https://github.com/{REPO}/releases/download/latest"

    def resolve(self) -> ResolvedBinary:
        asset_name = self._asset_name()
        url = f"{self.BASE}/{asset_name}"

        # BtbN's rolling release keeps the same "latest" tag but the binaries
        # change. Use the per-asset checksum as the version identity so new
        # builds actually trigger a reinstall.
        sha256 = ""
        try:
            text = _http_text(f"{self.BASE}/checksums.sha256")
            for line in text.splitlines():
                parts = line.strip().split()
                if len(parts) == 2 and parts[1] == asset_name:
                    sha256 = parts[0].lower()
                    break
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not fetch BtbN checksums: %s", exc)

        version = f"latest-{sha256[:12]}" if sha256 else "latest"

        return ResolvedBinary(
            name=self.name,
            version=version,
            url=url,
            archive="zip" if asset_name.endswith(".zip") else "tar.xz",
            executables=["ffmpeg.exe", "ffprobe.exe"] if _system() == "windows"
                        else ["ffmpeg", "ffprobe"],
            sha256=sha256,
            source=f"github:{self.REPO}",
        )

    def _asset_name(self) -> str:
        system = _system()
        arch = _norm_arch(platform.machine())

        if system == "windows":
            return "ffmpeg-master-latest-win64-gpl.zip"

        if system == "linux":
            if arch == "arm64":
                return "ffmpeg-master-latest-linuxarm64-gpl.tar.xz"
            return "ffmpeg-master-latest-linux64-gpl.tar.xz"

        raise RuntimeError(f"BtbN resolver does not support {system}")


# --------------------------------------------------------------------------- #
# FFmpeg — macOS  (evermeet.cx)
# --------------------------------------------------------------------------- #

class EvermeetFfmpegResolver:
    """
    Resolves the latest macOS ffmpeg + ffprobe from evermeet.cx.

    evermeet ships ffmpeg and ffprobe as separate archives, so the manager
    installs them into the same versioned directory using two downloads.
    """
    name = "ffmpeg"
    INFO = "https://evermeet.cx/ffmpeg/info"

    def resolve(self) -> ResolvedBinary:
        data = _http_json(f"{self.INFO}/ffmpeg/snapshot")
        version = data["version"]
        url = data["download"]["zip"]["url"]

        return ResolvedBinary(
            name=self.name,
            version=version,
            url=url,
            archive="zip",
            executables=["ffmpeg", "ffprobe"],
            sha256="",
            source="evermeet",
        )

    def resolve_ffprobe(self) -> ResolvedBinary:
        data = _http_json(f"{self.INFO}/ffprobe/snapshot")
        return ResolvedBinary(
            name="ffprobe",
            version=data["version"],
            url=data["download"]["zip"]["url"],
            archive="zip",
            executables=["ffprobe"],
            sha256="",
            source="evermeet",
        )


# --------------------------------------------------------------------------- #
# Deno — JavaScript runtime for YouTube (optional but important)
# --------------------------------------------------------------------------- #

class DenoResolver:
    """
    Resolves the latest Deno release from GitHub, without the REST API.

    Since yt-dlp 2025.11.12, YouTube requires an external JS runtime to solve
    its JavaScript challenges; without one, yt-dlp warns and silently limits
    format availability. Deno is the runtime yt-dlp recommends and the only
    one enabled by default, so it is what this app provisions.

    Deno publishes SHA256SUMS.txt alongside every release.
    """
    name = "deno"
    REPO = "denoland/deno"

    def resolve(self) -> ResolvedBinary:
        asset_name = self._asset_name()
        version = self._resolve_version()

        if version == "latest":
            url = f"https://github.com/{self.REPO}/releases/latest/download/{asset_name}"
            sums_url = f"https://github.com/{self.REPO}/releases/latest/download/SHA256SUMS.txt"
        else:
            quoted = urllib.parse.quote(version)
            url = f"https://github.com/{self.REPO}/releases/download/{quoted}/{asset_name}"
            sums_url = f"https://github.com/{self.REPO}/releases/download/{quoted}/SHA256SUMS.txt"

        sha256 = self._fetch_sha(sums_url, asset_name)

        return ResolvedBinary(
            name=self.name,
            version=version.lstrip("v"),
            url=url,
            archive="zip",
            executables=["deno.exe" if _system() == "windows" else "deno"],
            sha256=sha256,
            source=f"github:{self.REPO}",
        )

    def _resolve_version(self) -> str:
        try:
            return _latest_release_tag(self.REPO)
        except Exception as exc:  # noqa: BLE001
            log.warning("Redirect tag lookup failed for %s: %s; using rolling 'latest' URLs", self.REPO, exc)
            return "latest"

    def _asset_name(self) -> str:
        system = _system()
        arch = _norm_arch(platform.machine())
        if system == "windows":
            return "deno-aarch64-pc-windows-msvc.zip" if arch == "arm64" \
                else "deno-x86_64-pc-windows-msvc.zip"
        if system == "darwin":
            return "deno-aarch64-apple-darwin.zip" if arch == "arm64" \
                else "deno-x86_64-apple-darwin.zip"
        if system == "linux":
            return {
                "arm64": "deno-aarch64-unknown-linux-gnu.zip",
                "armv7l": "deno-armv7-unknown-linux-gnueabihf.zip",
            }.get(arch, "deno-x86_64-unknown-linux-gnu.zip")
        raise RuntimeError(f"Unsupported platform for Deno: {system}/{arch}")

    @staticmethod
    def _fetch_sha(sums_url: str, target: str) -> str:
        try:
            text = _http_text(sums_url)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not fetch Deno checksums: %s", exc)
            return ""
        for line in text.splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[1] == target:
                return parts[0].lower()
        return ""


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #

def default_resolvers() -> dict[str, Resolver]:
    """Returns the resolver for each logical binary name on this platform."""
    system = _system()
    if system == "darwin":
        return {"ffmpeg": EvermeetFfmpegResolver(), "yt-dlp": YtDlpResolver()}
    return {"ffmpeg": BtbNFfmpegResolver(), "yt-dlp": YtDlpResolver()}
