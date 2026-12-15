"""Job lifecycle: queue, progress, cancel, retry, FFmpeg audio conversion."""
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from . import config, db
from .downloader import DownloadError, download_file, probe
from .security import safe_filename
from .youtube import YouTubeCancelled, YouTubeError, download_youtube, is_youtube_url

AUDIO_CODECS = {
    "mp3": ["-codec:a", "libmp3lame", "-b:a", "192k"],
    "m4a": ["-codec:a", "aac", "-b:a", "192k"],
    "opus": ["-codec:a", "libopus", "-b:a", "128k"],
}

class JobManager:
    def __init__(self):
        self._sem = threading.Semaphore(config.MAX_CONCURRENT)
        self._cancel: dict[str, threading.Event] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    # ---------- public ----------
    def create(self, url, mode, audio_format, connections) -> dict:
        job_id = uuid.uuid4().hex
        db.insert_job({
            "id": job_id, "url": url, "filename": None, "mode": mode,
            "audio_format": audio_format, "connections": connections,
            "status": "queued", "bytes_downloaded": 0, "total_bytes": None,
            "speed": 0, "eta": None, "error": None, "file_name": None,
            "content_type": None, "created_at": db.now(), "updated_at": db.now(),
            "completed_at": None,
        })
        self._spawn(job_id)
        return db.get_job(job_id)

    def cancel(self, job_id: str) -> bool:
        job = db.get_job(job_id)
        if not job or job["status"] not in ("queued", "downloading", "converting"):
            return False
        with self._lock:
            ev = self._cancel.get(job_id)
            if ev:
                ev.set()
            proc = self._procs.get(job_id)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not ev:  # queued in DB but no live thread (shouldn't happen)
            db.update_job(job_id, status="cancelled", speed=0, eta=None)
            self._cleanup_temp(job_id)
        return True

    def retry(self, job_id: str) -> bool:
        job = db.get_job(job_id)
        if not job or job["status"] not in ("failed", "cancelled"):
            return False
        db.update_job(job_id, status="queued", bytes_downloaded=0, speed=0, eta=None,
                      error=None, file_name=None, completed_at=None)
        self._spawn(job_id)
        return True

    def is_active(self, job_id: str) -> bool:
        job = db.get_job(job_id)
        return bool(job and job["status"] in ("queued", "downloading", "converting"))

    # ---------- internals ----------
    def _spawn(self, job_id: str):
        ev = threading.Event()
        with self._lock:
            self._cancel[job_id] = ev
        threading.Thread(target=self._run, args=(job_id, ev), daemon=True).start()

    def _cleanup_temp(self, job_id: str):
        shutil.rmtree(config.TEMP_DIR / job_id, ignore_errors=True)

    def _unique_dest(self, filename: str) -> Path:
        dest = config.DOWNLOADS_DIR / filename
        stem, suffix, i = dest.stem, dest.suffix, 1
        while dest.exists():
            dest = config.DOWNLOADS_DIR / f"{stem} ({i}){suffix}"
            i += 1
        return dest

    def _run(self, job_id: str, cancel: threading.Event):
        acquired = False
        try:
            while not self._sem.acquire(timeout=0.25):  # queued; cancellable while waiting
                if cancel.is_set():
                    db.update_job(job_id, status="cancelled", speed=0, eta=None)
                    return
            acquired = True
            if cancel.is_set():
                db.update_job(job_id, status="cancelled", speed=0, eta=None)
                return
            job = db.get_job(job_id)
            work = config.TEMP_DIR / job_id

            if is_youtube_url(job["url"]):
                db.update_job(job_id, status="downloading", error=None)
                yt_state = {"last": 0.0, "titled": False}

                def on_yt_progress(d: dict):
                    if d.get("status") != "downloading":
                        return
                    now = time.monotonic()
                    if now - yt_state["last"] < 0.4:
                        return
                    yt_state["last"] = now
                    fields = {
                        "bytes_downloaded": d.get("downloaded_bytes") or 0,
                        "total_bytes": d.get("total_bytes") or d.get("total_bytes_estimate"),
                        "speed": d.get("speed") or 0,
                        "eta": d.get("eta"),
                    }
                    if not yt_state["titled"]:
                        title = (d.get("info_dict") or {}).get("title")
                        if title:
                            fields["filename"] = safe_filename(title)
                            yt_state["titled"] = True
                    db.update_job(job_id, **fields)

                source, info = download_youtube(
                    job["url"], job["mode"], job["connections"], work, cancel, on_yt_progress
                )
                final_bytes = source.stat().st_size
                db.update_job(
                    job_id,
                    filename=info["filename"],
                    bytes_downloaded=final_bytes,
                    total_bytes=final_bytes,
                    content_type=info["content_type"],
                    speed=0,
                    eta=None,
                )
            else:
                info = probe(job["url"])
                total = info.get("size")
                db.update_job(job_id, status="downloading", filename=info["filename"],
                              total_bytes=total, content_type=info["content_type"], error=None)

                state = {"bytes": 0, "t0": time.monotonic(), "last": 0.0}
                lock = threading.Lock()
                def on_bytes(n):
                    with lock:
                        state["bytes"] += n
                        now = time.monotonic()
                        if now - state["last"] < 0.4:
                            return
                        state["last"] = now
                        elapsed = max(now - state["t0"], 0.001)
                        speed = state["bytes"] / elapsed
                        eta = ((total - state["bytes"]) / speed) if (total and speed > 0) else None
                        db.update_job(job_id, bytes_downloaded=state["bytes"], speed=speed, eta=eta)

                source = download_file(job["url"], info, job["connections"], work, cancel, on_bytes)
                final_bytes = source.stat().st_size
                db.update_job(job_id, bytes_downloaded=final_bytes, total_bytes=total or final_bytes, speed=0, eta=None)

            if job["mode"] == "audio":
                fmt = job["audio_format"]
                db.update_job(job_id, status="converting")
                out_name = safe_filename(Path(info["filename"]).stem + "." + fmt)
                dest = self._unique_dest(out_name)
                tmp_out = work / f"converted.{fmt}"
                cmd = ["ffmpeg", "-y", "-i", str(source), "-vn", *AUDIO_CODECS[fmt], str(tmp_out)]
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                with self._lock:
                    self._procs[job_id] = proc
                _, stderr = proc.communicate()
                with self._lock:
                    self._procs.pop(job_id, None)
                if cancel.is_set():
                    raise DownloadError("__cancelled__")
                if proc.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size == 0:
                    raise DownloadError("FFmpeg conversion failed: " + (stderr or "")[-400:])
                self._verify_audio(tmp_out)
                shutil.move(str(tmp_out), dest)
            else:
                dest = self._unique_dest(safe_filename(info["filename"]))
                shutil.move(str(source), dest)

            db.update_job(job_id, status="completed", file_name=dest.name,
                          filename=dest.name, speed=0, eta=None, completed_at=db.now())
        except (DownloadError, YouTubeCancelled, YouTubeError) as e:
            if isinstance(e, YouTubeCancelled) or str(e) == "__cancelled__" or cancel.is_set():
                db.update_job(job_id, status="cancelled", speed=0, eta=None, error=None)
            else:
                db.update_job(job_id, status="failed", speed=0, eta=None, error=str(e))
        except Exception as e:  # noqa: BLE001
            if cancel.is_set():
                db.update_job(job_id, status="cancelled", speed=0, eta=None, error=None)
            else:
                db.update_job(job_id, status="failed", speed=0, eta=None, error=f"{type(e).__name__}: {e}")
        finally:
            self._cleanup_temp(job_id)
            with self._lock:
                self._cancel.pop(job_id, None)
                self._procs.pop(job_id, None)
            if acquired:
                self._sem.release()

    @staticmethod
    def _verify_audio(path: Path):
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            return
        r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=30)
        try:
            if float(r.stdout.strip()) <= 0:
                raise DownloadError("Converted audio has zero duration.")
        except ValueError:
            raise DownloadError("Converted audio could not be verified by ffprobe.")

manager = JobManager()
