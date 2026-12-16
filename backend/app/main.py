import asyncio
import json
import shutil
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, db
from .downloader import DownloadError, probe
from .jobs import AUDIO_CODECS, manager
from .security import ValidationError, validate_url
from .youtube import YouTubeError, fetch_youtube_info, is_youtube_url, parse_youtube_url

app = FastAPI(title="FastDownload API", version="1.2.0",
              description="Direct-link and YouTube media downloader powered by yt-dlp and FFmpeg.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

@app.on_event("startup")
def _startup():
    db.init_db()

class InfoRequest(BaseModel):
    url: str

class DownloadRequest(BaseModel):
    url: str
    mode: str = Field(default="original", pattern="^(original|audio)$")
    audio_format: str | None = Field(default=None, pattern="^(mp3|m4a|opus)$")
    connections: int = Field(default=4, ge=1, le=16)

def public_job(job: dict) -> dict:
    total, done = job.get("total_bytes"), job.get("bytes_downloaded") or 0
    return {
        "id": job["id"], "url": job["url"], "filename": job.get("filename"),
        "mode": job["mode"], "audio_format": job.get("audio_format"),
        "connections": job["connections"], "status": job["status"],
        "bytes_downloaded": done, "total_bytes": total,
        "percent": round(done * 100 / total, 1) if total else (100.0 if job["status"] == "completed" else None),
        "speed": job.get("speed") or 0, "eta": job.get("eta"),
        "error": job.get("error"), "content_type": job.get("content_type"),
        "file_available": bool(job.get("file_name") and (config.DOWNLOADS_DIR / job["file_name"]).exists()),
        "created_at": job["created_at"], "completed_at": job.get("completed_at"),
    }

def _validated(url: str) -> str:
    try:
        return validate_url(url, allow_private=config.ALLOW_PRIVATE)
    except ValidationError as e:
        raise HTTPException(400, str(e)) from e

@app.get("/api/health")
def health():
    return {"status": "ok", "ffmpeg": bool(shutil.which("ffmpeg")), "ytdlp": True,
            "ytdlp_cookies": bool(config.YTDLP_COOKIES_FILE),
            "max_concurrent": config.MAX_CONCURRENT, "max_file_size": config.MAX_FILE_SIZE}

@app.post("/api/file/info")
def file_info(req: InfoRequest):
    url = _validated(req.url)
    if is_youtube_url(url):
        raise HTTPException(400, "Use /api/youtube/info for YouTube links.")
    try:
        return probe(url)
    except ValidationError as e:
        raise HTTPException(400, str(e)) from e
    except DownloadError as e:
        raise HTTPException(502, str(e)) from e

@app.post("/api/youtube/info")
def youtube_info(req: InfoRequest):
    """YouTube metadata + embed info via yt-dlp."""
    try:
        return fetch_youtube_info(req.url)
    except YouTubeError as e:
        raise HTTPException(e.status, str(e)) from e

@app.post("/api/download", status_code=201)
def start_download(req: DownloadRequest):
    url = _validated(req.url)
    if is_youtube_url(url):
        try:
            parse_youtube_url(url)
        except YouTubeError as e:
            raise HTTPException(e.status, str(e)) from e
    audio_format = req.audio_format if req.mode == "audio" else None
    if req.mode == "audio" and audio_format not in AUDIO_CODECS:
        raise HTTPException(400, "Choose an audio format: mp3, m4a, or opus.")
    dup = db.find_active_duplicate(url, req.mode, audio_format)
    if dup:  # documented choice: 409 + existing job id, no duplicate work
        raise HTTPException(409, {"message": "This download is already active.", "job_id": dup["id"]})
    job = manager.create(url, req.mode, audio_format, req.connections)
    return public_job(job)

def _job_or_404(job_id: str) -> dict:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return job

@app.get("/api/download/{job_id}")
def get_download(job_id: str):
    return public_job(_job_or_404(job_id))

@app.get("/api/download/{job_id}/events")
async def download_events(job_id: str):
    _job_or_404(job_id)
    async def stream():
        last = None
        while True:
            job = db.get_job(job_id)
            if not job:
                yield "event: error\ndata: {\"error\": \"Job not found\"}\n\n"
                return
            payload = public_job(job)
            blob = json.dumps(payload)
            if blob != last:
                yield f"data: {blob}\n\n"
                last = blob
            if job["status"] in ("completed", "failed", "cancelled"):
                return
            await asyncio.sleep(0.5)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@app.post("/api/download/{job_id}/cancel")
def cancel_download(job_id: str):
    _job_or_404(job_id)
    if not manager.cancel(job_id):
        raise HTTPException(409, "Only an active download can be cancelled.")
    return {"id": job_id, "cancelling": True}

@app.post("/api/download/{job_id}/retry")
def retry_download(job_id: str):
    _job_or_404(job_id)
    if not manager.retry(job_id):
        raise HTTPException(409, "Only a failed or cancelled download can be retried.")
    return public_job(db.get_job(job_id))

@app.get("/api/download/{job_id}/file")
def download_file(job_id: str):
    job = _job_or_404(job_id)
    if job["status"] != "completed" or not job.get("file_name"):
        raise HTTPException(409, "File is not ready yet.")
    path = (config.DOWNLOADS_DIR / job["file_name"]).resolve()
    if config.DOWNLOADS_DIR.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "File no longer exists on the server.")
    return FileResponse(path, filename=path.name, media_type="application/octet-stream")

@app.get("/api/history")
def history():
    return [public_job(j) for j in db.list_jobs()]

@app.delete("/api/history/{job_id}")
def delete_history(job_id: str):
    job = _job_or_404(job_id)
    if job["status"] in ("queued", "downloading", "converting"):
        raise HTTPException(409, "Cancel the active download before deleting it.")
    if job.get("file_name"):
        p = (config.DOWNLOADS_DIR / job["file_name"]).resolve()
        if config.DOWNLOADS_DIR.resolve() in p.parents:
            p.unlink(missing_ok=True)
    db.delete_job(job_id)
    return {"deleted": job_id}

@app.delete("/api/history")
def clear_history():
    deleted = skipped = 0
    for job in db.list_jobs(limit=10000):
        if job["status"] in ("queued", "downloading", "converting"):
            skipped += 1
            continue
        if job.get("file_name"):
            p = (config.DOWNLOADS_DIR / job["file_name"]).resolve()
            if config.DOWNLOADS_DIR.resolve() in p.parents:
                p.unlink(missing_ok=True)
        db.delete_job(job["id"])
        deleted += 1
    return {"deleted": deleted, "skipped_active": skipped}

# Production: serve the built frontend (API routes above take priority).
if config.FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
else:
    @app.get("/")
    def root():
        return {"app": "FastDownload API", "docs": "/docs",
                "note": "Frontend not built yet. Run: cd frontend && npm install && npm run build"}
