import base64
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]          # project root
DATA_DIR = Path(os.environ.get("FASTDOWNLOAD_DATA_DIR", BASE_DIR / "data")).resolve()
DOWNLOADS_DIR = DATA_DIR / "downloads"
TEMP_DIR = DATA_DIR / "temp"
DB_PATH = Path(os.environ.get("FASTDOWNLOAD_DB", DATA_DIR / "fastdownload.db")).resolve()
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

MAX_CONCURRENT = max(1, int(os.environ.get("FASTDOWNLOAD_MAX_CONCURRENT", "3")))
MAX_FILE_SIZE = int(os.environ.get("FASTDOWNLOAD_MAX_FILE_SIZE", str(2 * 1024**3)))
ALLOW_PRIVATE = os.environ.get("FASTDOWNLOAD_ALLOW_PRIVATE", "0") == "1"
REQUEST_TIMEOUT = float(os.environ.get("FASTDOWNLOAD_TIMEOUT", "30"))

for d in (DATA_DIR, DOWNLOADS_DIR, TEMP_DIR):
    d.mkdir(parents=True, exist_ok=True)


def get_ytdlp_cookies_file() -> str | None:
    """Return path to a Netscape cookies.txt file if configured via env vars."""
    explicit = os.environ.get("FASTDOWNLOAD_COOKIES_FILE", "").strip()
    if explicit and Path(explicit).is_file():
        return explicit
    raw = os.environ.get("FASTDOWNLOAD_YTDLP_COOKIES", "").strip().strip('"').strip("'")
    if not raw:
        return None
    if not raw.startswith("#"):
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except Exception:
            pass
    cookie_path = DATA_DIR / "yt-cookies.txt"
    cookie_path.write_text(raw, encoding="utf-8")
    return str(cookie_path)


YTDLP_COOKIES_FILE = get_ytdlp_cookies_file()
