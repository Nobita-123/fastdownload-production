"""Legitimate YouTube support: official oEmbed metadata only.

No media extraction, no stream/format detection, no downloading.
Downloading YouTube videos is intentionally unsupported; owners can
download their own originals through YouTube Studio.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = ("youtube.com", "youtube-nocookie.com")
SHORT_HOSTS = ("youtu.be",)
PATH_PREFIXES = ("shorts", "embed", "live", "v")

AUTHORIZED_DOWNLOAD_NOTE = (
    "Direct YouTube downloading is not supported: YouTube provides no API "
    "for downloading original video files, and extracting media would "
    "violate YouTube's Terms of Service. If this is your own upload, "
    "download the original in YouTube Studio: studio.youtube.com -> "
    "Content -> options (three dots) on the video -> Download. "
    "For FastDownload download/MP3 conversion, paste a direct file link "
    "to content you own or have the right to download."
)


class YouTubeError(ValueError):
    """User-facing error; `status` is the HTTP status to return."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _host_matches(host: str, domains: tuple) -> bool:
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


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
        raise YouTubeError("That is not a YouTube URL. Paste a direct file link for downloading, or a YouTube link to view its info.")

    if not video_id or not VIDEO_ID_RE.match(video_id):
        raise YouTubeError("Could not find a valid 11-character video ID in that YouTube URL. Supported forms: youtube.com/watch?v=..., youtu.be/..., youtube.com/shorts/..., youtube.com/embed/..., youtube.com/live/...")
    return video_id


def fetch_youtube_info(url: str, timeout: float = 15.0) -> dict:
    """Fetch public metadata via YouTube's official oEmbed endpoint."""
    video_id = parse_youtube_url(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    oembed_url = "https://www.youtube.com/oembed?" + urllib.parse.urlencode(
        {"url": canonical_url, "format": "json"})
    req = urllib.request.Request(oembed_url, headers={
        "User-Agent": "FastDownload/1.1 (+college project; oEmbed metadata only)",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise YouTubeError(
                "YouTube reports this video as private or embedding-restricted, "
                "so its public metadata is unavailable.", status=403) from e
        if e.code == 404:
            raise YouTubeError(
                "YouTube could not find that video. It may be deleted, "
                "private, or the link is wrong.", status=404) from e
        raise YouTubeError(f"YouTube oEmbed returned HTTP {e.code}.", status=502) from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise YouTubeError(f"Could not reach YouTube's oEmbed service: {e}", status=502) from e

    return {
        "video_id": video_id,
        "title": data.get("title"),
        "author_name": data.get("author_name"),
        "author_url": data.get("author_url"),
        "thumbnail_url": data.get("thumbnail_url"),
        "canonical_url": canonical_url,
        "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}",
        "provider": data.get("provider_name", "YouTube"),
        "download_supported": False,
        "authorized_download_note": AUTHORIZED_DOWNLOAD_NOTE,
        "studio_url": "https://studio.youtube.com",
    }
