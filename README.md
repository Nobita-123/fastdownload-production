# FastDownload — Production Direct-Link Media Downloader

Boss, this is the production version: a real FastAPI backend + React/TypeScript frontend that downloads **direct http/https file links** to content you own or have the right to download. **YouTube downloading is explicitly rejected** (youtube.com, youtu.be, googlevideo.com) — there is no yt-dlp and no extraction anywhere in this codebase. YouTube links instead return official oEmbed metadata + an embedded player (see below).

## Features (all implemented and tested — see TEST-RESULTS.txt)
- File probe: filename, size, content type, Range support, host (HEAD with ranged-GET fallback)
- Real multi-connection Range downloads (1–16 connections), single-stream fallback
- Real progress over Server-Sent Events: bytes, percent, speed, ETA, status (queued/downloading/converting/completed/failed/cancelled)
- Audio-only mode: FFmpeg transcode to MP3 (192k) / M4A (192k) / Opus (128k), ffprobe-verified
- Cancel that actually stops threads/FFmpeg and cleans temp files; retry for failed/cancelled
- Duplicate active job (same URL+mode+format) → HTTP 409 with the existing job ID
- Persistent SQLite history (survives restart; interrupted jobs are marked failed on startup), delete/clear, re-download
- SSRF guard: private/loopback/link-local IPs blocked, every redirect re-validated, credentials-in-URL rejected
- Limits: max concurrent jobs (default 3, extras queue), max file size (default 2 GB), timeouts, safe filenames, temp dir separate from downloads
- Dark/light theme, responsive, keyboard accessible, paste/clear/Enter in the URL box

## Requirements
- Python 3.11+ · FFmpeg + ffprobe on PATH · Node 18+ only if you want to rebuild the frontend (a prebuilt `frontend/dist` is included)

## Install & run (production, one command after install)

### Linux / macOS
```bash
cd fastdownload-production/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
```
Open http://127.0.0.1:8000 — the backend serves the built frontend and the API.

### Windows (PowerShell)
```powershell
cd fastdownload-production\backend
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run.py
```
Open http://127.0.0.1:8000. (Install FFmpeg from https://ffmpeg.org and add it to PATH.)

## Development mode (hot reload)
```bash
# terminal 1
cd backend && .venv/bin/python run.py
# terminal 2
cd frontend && npm install && npm run dev   # http://localhost:5173, /api proxied to :8000
# rebuild production frontend:
npm run build
```

## Configuration (environment variables, see .env.example)
| Variable | Default | Meaning |
|---|---|---|
| HOST / PORT | 127.0.0.1 / 8000 | Bind address |
| FASTDOWNLOAD_MAX_CONCURRENT | 3 | Parallel jobs (rest queue) |
| FASTDOWNLOAD_MAX_FILE_SIZE | 2147483648 | Max bytes per file |
| FASTDOWNLOAD_TIMEOUT | 30 | Network timeout (seconds) |
| FASTDOWNLOAD_DATA_DIR | ./data | SQLite DB + downloads/ + temp/ |
| FASTDOWNLOAD_ALLOW_PRIVATE | off | **Tests only** — allows localhost/private URLs. Never enable in production. |

## API
| Endpoint | Purpose |
|---|---|
| POST /api/file/info | Probe a direct link (YouTube rejected) |
| POST /api/youtube/info | YouTube oEmbed metadata + embed info (no download) |
| POST /api/download | Start job {url, mode: original\|audio, audio_format, connections} |
| GET /api/download/{id} | Job status/progress |
| GET /api/download/{id}/events | SSE progress stream |
| POST /api/download/{id}/cancel · /retry | Cancel / retry |
| GET /api/download/{id}/file | Download the finished file |
| GET /api/history · DELETE /api/history/{id} · DELETE /api/history | History |
| GET /api/health | Health + FFmpeg check |

Interactive docs at http://127.0.0.1:8000/docs

## Project structure
```
backend/app/main.py       API routes, SSE, static frontend serving
backend/app/jobs.py       queue, progress, cancel/retry, FFmpeg conversion
backend/app/downloader.py probe + multi-connection Range download
backend/app/security.py   URL validation, YouTube block, SSRF guard, safe filenames
backend/app/db.py         SQLite persistence
backend/app/config.py     environment configuration
frontend/src/App.tsx      React UI (lucide icons, theme toggle)
tests/run_tests.py        end-to-end test suite
data/                     created at runtime: fastdownload.db, downloads/, temp/
```

## Tests
```bash
cd fastdownload-production
backend/.venv/bin/python tests/run_tests.py
```
Generates a sample MP4 with FFmpeg, serves it from a local Range-capable server, and verifies: health, probe, invalid/YouTube/private URL rejection, byte-identical SHA-256 download, SSE, duplicate 409, cancel + temp cleanup, retry, MP3 conversion via ffprobe, frontend serving, history across a backend restart, delete/clear, and a real public direct link (MDN flower.mp4). Results land in TEST-RESULTS.txt.

## Troubleshooting
- **"FFmpeg conversion failed" / health shows ffmpeg:false** — install FFmpeg and ensure `ffmpeg`/`ffprobe` are on PATH, then restart.
- **"Local/private network addresses are blocked"** — by design (SSRF guard). Only set FASTDOWNLOAD_ALLOW_PRIVATE=1 for local testing.
- **Slow / single-stream** — the source server may not support Range requests; the info card tells you. Multi-connection only helps when the server allows parallel ranges.
- **HTTP 403/404 from source** — the direct link is expired or hotlink-protected; get a fresh direct link.
- **Port in use** — set PORT=8001 (and update the Vite proxy if developing).
- **Deploying publicly** — put it behind a reverse proxy with HTTPS and your own authentication; this build is single-user (no accounts), so anyone who can reach it can use it and read its history. Keep HOST=127.0.0.1 unless you add auth.

## Retention
Completed files stay in `data/downloads/` until you delete their history record (which deletes the file) or clear history. Temp files are removed on completion, failure, and cancel.

## YouTube support — what is and isn't implemented (college project notes)

Three different things are often confused; FastDownload implements only the permitted ones:

1. **Metadata retrieval (implemented, permitted):** `POST /api/youtube/info` accepts
   youtube.com/watch?v=, youtu.be/, /shorts/, /embed/, /live/ URLs, extracts the
   11-character video ID, and fetches title/channel/thumbnail from YouTube's official
   oEmbed endpoint. The frontend shows the metadata card and an embedded
   youtube-nocookie player. Private/unavailable videos return a clear 403/404.
2. **Authorized own-video download (guided, not automated):** YouTube provides no API
   to download original files. Owners download their own uploads in YouTube Studio
   (studio.youtube.com -> Content -> options -> Download). The UI links there.
   After downloading your own original, paste/host it as a direct link to use
   FastDownload's download/MP3 features.
3. **Unsupported (intentionally blocked):** extracting/downloading YouTube media,
   stream/format detection for download, MP3 ripping, DRM/auth bypass. `/api/download`
   and `/api/file/info` still reject YouTube hosts; no yt-dlp anywhere.
