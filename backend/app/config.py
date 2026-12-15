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
