"""YouTube metadata and media downloading powered by yt-dlp."""
import json
import mimetypes
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

import yt_dlp

from . import config
from .security import safe_filename

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = ("youtube.com", "youtube-nocookie.com")
SHORT_HOSTS = ("youtu.be",)
PATH_PREFIXES = ("shorts", "embed", "live", "v")


class YouTubeError(ValueError):
    """User-facing error; `status` is the HTTP status to return."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class YouTubeCancelled(Exception):
    """Raised inside yt-dlp hooks when a job is cancelled."""


def _host_matches(host: str, domains: tuple) -> bool:
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


def is_youtube_url(url: str) -> bool:
    """Return True if `url` points to a recognized YouTube domain."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        p = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    host = p.hostname.lower()
    return _host_matches(host, YOUTUBE_HOSTS) or _host_matches(host, SHORT_HOSTS)


def parse_youtube_url(url: str) -> str:
    """Return the 11-char video ID from a supported YouTube URL."""
    if not isinstance(url, str) or not url.strip():
        raise YouTubeError("URL is required.")
    url = url.strip()
    if len(url) > 4096:
        raise YouTubeError("URL is too long.")
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https"):
        raise YouTubeError("Only http:// and https:// YouTube links are supported.")
    if not p.hostname:
        raise YouTubeError("URL has no host.")
    host = p.hostname.lower()
    segments = [s for s in p.path.split("/") if s]

    video_id = None
    if _host_matches(host, SHORT_HOSTS):
        if segments:
            video_id = segments[0]
    elif _host_matches(host, YOUTUBE_HOSTS):
        if segments == ["watch"] or (segments and segments[0] == "watch"):
            video_id = urllib.parse.parse_qs(p.query).get("v", [None])[0]
        elif len(segments) >= 2 and segments[0] in PATH_PREFIXES:
            video_id = segments[1]
    else:
        raise YouTubeError("That is not a YouTube URL.")

    if not video_id or not VIDEO_ID_RE.match(video_id):
        raise YouTubeError(
            "Could not find a valid 11-character video ID in that YouTube URL. "
            "Supported forms: youtube.com/watch?v=..., youtu.be/..., "
            "youtube.com/shorts/..., youtube.com/embed/..., youtube.com/live/..."
        )
    return video_id


def _base_ydl_opts(timeout: float) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": timeout,
        "extractor_args": {"youtube": {"player_client": ["tv", "android", "web"]}},
    }
    if config.YTDLP_COOKIES_FILE:
        opts["cookiefile"] = config.YTDLP_COOKIES_FILE
    return opts


def _map_ytdlp_error(err: Exception) -> YouTubeError:
    msg = str(err).strip()
    low = msg.lower()
    if "not a bot" in low or "confirm you" in low:
        return YouTubeError(
            "YouTube blocked this server IP with a bot check. "
            "Set FASTDOWNLOAD_YTDLP_COOKIES (or FASTDOWNLOAD_COOKIES_FILE) on the server to authenticate yt-dlp.",
            status=403,
        )
    if "private video" in low or "members-only" in low or "sign in" in low:
        return YouTubeError("YouTube reports this video as private or restricted.", status=403)
    if "video unavailable" in low or "not available" in low or "404" in low:
        return YouTubeError("YouTube could not find that video or it is unavailable.", status=404)
    return YouTubeError(f"yt-dlp error: {msg}", status=502)


def _fetch_oembed_fallback(video_id: str, canonical_url: str, timeout: float) -> dict | None:
    oembed_url = "https://www.youtube.com/oembed?" + urllib.parse.urlencode(
        {"url": canonical_url, "format": "json"}
    )
    req = urllib.request.Request(oembed_url, headers={"User-Agent": "FastDownload/1.2"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return {
        "video_id": video_id,
        "title": data.get("title"),
        "author_name": data.get("author_name"),
        "author_url": data.get("author_url"),
        "thumbnail_url": data.get("thumbnail_url"),
        "duration": None,
        "canonical_url": canonical_url,
        "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}",
        "provider": data.get("provider_name", "YouTube"),
        "download_supported": True,
    }


def fetch_youtube_info(url: str, timeout: float = 15.0) -> dict:
    """Fetch video metadata via yt-dlp (with oEmbed fallback if bot-checked)."""
    video_id = parse_youtube_url(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    ydl_opts = {**_base_ydl_opts(timeout), "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            data = ydl.extract_info(canonical_url, download=False)
    except yt_dlp.utils.DownloadError as e:
        mapped = _map_ytdlp_error(e)
        if mapped.status == 403 and "bot check" in str(mapped).lower():
            fallback = _fetch_oembed_fallback(video_id, canonical_url, timeout)
            if fallback:
                return fallback
        raise mapped from e
    except Exception as e:
        raise YouTubeError(f"Could not fetch YouTube info: {e}", status=502) from e

    if not isinstance(data, dict):
        raise YouTubeError("YouTube returned empty metadata.", status=502)

    return {
        "video_id": video_id,
        "title": data.get("title"),
        "author_name": data.get("uploader") or data.get("channel"),
        "author_url": data.get("uploader_url") or data.get("channel_url"),
        "thumbnail_url": data.get("thumbnail"),
        "duration": data.get("duration"),
        "canonical_url": canonical_url,
        "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}",
        "provider": "YouTube",
        "download_supported": True,
    }


def _find_downloaded_file(work_dir: Path, video_id: str, prepared_path: Path) -> Path:
    if prepared_path.exists() and prepared_path.is_file():
        return prepared_path
    # Merged output (e.g. .mp4) may differ from prepared_path's initial extension.
    mp4_candidate = work_dir / f"{video_id}.mp4"
    if mp4_candidate.exists() and mp4_candidate.is_file():
        return mp4_candidate
    candidates = [
        p for p in work_dir.iterdir()
        if p.is_file() and not p.name.endswith((".part", ".ytdl"))
    ]
    if not candidates:
        raise YouTubeError("yt-dlp finished without producing an output file.", status=502)
    return max(candidates, key=lambda p: p.stat().st_size)


def download_youtube(
    url: str,
    mode: str,
    connections: int,
    work_dir: Path,
    cancel_event: threading.Event,
    on_progress: Callable[[dict], None],
) -> tuple[Path, dict]:
    """Download a YouTube video (or best audio stream) into `work_dir` using yt-dlp."""
    video_id = parse_youtube_url(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    def progress_hook(d: dict):
        if cancel_event.is_set():
            raise YouTubeCancelled("__cancelled__")
        on_progress(d)

    def postprocessor_hook(d: dict):
        if cancel_event.is_set():
            raise YouTubeCancelled("__cancelled__")

    ydl_opts = {
        **_base_ydl_opts(config.REQUEST_TIMEOUT),
        "noprogress": True,
        "outtmpl": str(work_dir / "%(id)s.%(ext)s"),
        "max_filesize": config.MAX_FILE_SIZE,
        "concurrent_fragment_downloads": min(max(1, int(connections)), 8),
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [postprocessor_hook],
    }

    if mode == "audio":
        ydl_opts["format"] = "bestaudio/best"
    else:
        ydl_opts["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
        ydl_opts["merge_output_format"] = "mp4"

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(canonical_url, download=True)
            if cancel_event.is_set():
                raise YouTubeCancelled("__cancelled__")
            prepared = Path(ydl.prepare_filename(info))
    except YouTubeCancelled:
        raise
    except yt_dlp.utils.DownloadError as e:
        if cancel_event.is_set() or "__cancelled__" in str(e):
            raise YouTubeCancelled("__cancelled__") from e
        raise _map_ytdlp_error(e) from e

    source = _find_downloaded_file(work_dir, video_id, prepared)
    size = source.stat().st_size
    if size == 0:
        raise YouTubeError("Downloaded YouTube file is empty.", status=502)
    if size > config.MAX_FILE_SIZE:
        raise YouTubeError(f"File is {size} bytes, over the {config.MAX_FILE_SIZE}-byte limit.", status=400)

    title = (info or {}).get("title") or video_id
    filename = safe_filename(f"{title}{source.suffix}")
    content_type = mimetypes.guess_type(filename)[0] or (
        "audio/webm" if mode == "audio" else "video/mp4"
    )
    return source, {"filename": filename, "content_type": content_type, "size": size}
