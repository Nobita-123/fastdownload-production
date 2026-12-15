#!/usr/bin/env python3
"""End-to-end tests: real backend + real Range file server + real files."""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading, time
import urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_PORT, FILE_PORT = 18099, 18098
API = f"http://127.0.0.1:{API_PORT}"
results = []

def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")

def req(method, path, body=None, timeout=30):
    r = urllib.request.Request(API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try: return e.code, json.loads(raw)
        except Exception: return e.code, {"raw": raw.decode(errors="replace")}

def wait_status(job_id, targets, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, j = req("GET", f"/api/download/{job_id}")
        if j["status"] in targets:
            return j
        time.sleep(0.4)
    return j

# ---------- sample media + range server ----------
tmp = Path(tempfile.mkdtemp(prefix="fd-test-"))
sample = tmp / "sample.mp4"
subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=8",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
                "-c:v", "libx264", "-b:v", "2500k", "-c:a", "aac", "-shortest", str(sample)],
               check=True, capture_output=True)
data = sample.read_bytes()
src_sha = hashlib.sha256(data).hexdigest()
state = {"flaky_ok": False}

class FileHandler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _serve(self, head=False):
        if self.path == "/__enable_flaky":
            state["flaky_ok"] = True; self.send_response(200); self.end_headers(); return
        if self.path == "/flaky.mp4" and not state["flaky_ok"]:
            self.send_response(404); self.end_headers(); return
        if self.path not in ("/sample.mp4", "/slow.mp4", "/flaky.mp4"):
            self.send_response(404); self.end_headers(); return
        slow = self.path == "/slow.mp4"
        rng = self.headers.get("Range")
        if rng and not slow:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            start, end = int(m.group(1)), int(m.group(2)) if m.group(2) else len(data) - 1
            chunk = data[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        else:
            chunk = data
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        if head: return
        if slow:
            for i in range(0, len(chunk), 32768):
                try: self.wfile.write(chunk[i:i + 32768]); self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError): return
                time.sleep(0.25)
        else:
            self.wfile.write(chunk)
    def do_GET(self): self._serve()
    def do_HEAD(self): self._serve(head=True)

file_server = ThreadingHTTPServer(("127.0.0.1", FILE_PORT), FileHandler)
threading.Thread(target=file_server.serve_forever, daemon=True).start()
FILE = f"http://127.0.0.1:{FILE_PORT}"

# ---------- backend ----------
data_dir = tmp / "appdata"
env = {**os.environ, "FASTDOWNLOAD_ALLOW_PRIVATE": "1", "FASTDOWNLOAD_DATA_DIR": str(data_dir),
       "HOST": "127.0.0.1", "PORT": str(API_PORT)}
py = ROOT / "backend" / ".venv" / "bin" / "python"
if not py.exists(): py = Path(sys.executable)

def start_backend():
    p = subprocess.Popen([str(py), "run.py"], cwd=ROOT / "backend", env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(60):
        try:
            s, _b = req("GET", "/api/health", timeout=2)
            if s == 200: return p
        except Exception: pass
        time.sleep(0.5)
    raise RuntimeError("backend did not start")

backend = start_backend()
try:
    s, h = req("GET", "/api/health")
    check("health", s == 200 and h["status"] == "ok" and h["ffmpeg"] and h.get("ytdlp"), str(h))

    s, info = req("POST", "/api/file/info", {"url": f"{FILE}/sample.mp4"})
    check("info probe (size/type/range)", s == 200 and info["size"] == len(data)
          and info["content_type"] == "video/mp4" and info["range_support"] and info["filename"] == "sample.mp4",
          f"size={info.get('size')} expected={len(data)}")

    s, _ = req("POST", "/api/file/info", {"url": "not a url"})
    check("invalid URL rejected", s == 400, f"HTTP {s}")
    s, b = req("POST", "/api/file/info", {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"})
    check("YouTube URL on /api/file/info redirects to /api/youtube/info", s == 400 and "/api/youtube/info" in json.dumps(b), f"HTTP {s}")
    s, _ = req("POST", "/api/download", {"url": "https://youtu.be/bad"})
    check("invalid youtu.be video ID rejected", s == 400, f"HTTP {s}")

    sys.path.insert(0, str(ROOT / "backend"))
    from app.security import validate_url, ValidationError
    from app.youtube import is_youtube_url, parse_youtube_url
    check("YouTube URL detection & ID parsing (unit)",
          is_youtube_url("https://youtu.be/dQw4w9WgXcQ") and parse_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ")
    try:
        validate_url("http://127.0.0.1:9999/x.mp4", allow_private=False); priv_ok = False
    except ValidationError: priv_ok = True
    check("private IP rejected without env flag (unit)", priv_ok)

    # full multi-connection download, byte-identical
    s, job = req("POST", "/api/download", {"url": f"{FILE}/sample.mp4", "mode": "original", "connections": 4})
    j = wait_status(job["id"], ("completed", "failed"))
    check("multi-connection download completes", j["status"] == "completed", f"status={j['status']} err={j['error']}")
    with urllib.request.urlopen(f"{API}/api/download/{job['id']}/file", timeout=30) as r:
        got = r.read()
    check("downloaded file SHA-256 identical", hashlib.sha256(got).hexdigest() == src_sha,
          f"{len(got)} bytes")

    # SSE emits a real event
    s, slow_job = req("POST", "/api/download", {"url": f"{FILE}/slow.mp4", "mode": "original", "connections": 1})
    with urllib.request.urlopen(f"{API}/api/download/{slow_job['id']}/events", timeout=10) as r:
        line = r.readline().decode().strip()
    check("SSE progress event", line.startswith("data:") and "downloading" in line or "queued" in line, line[:120])

    # duplicate active job -> 409
    s, dup = req("POST", "/api/download", {"url": f"{FILE}/slow.mp4", "mode": "original", "connections": 1})
    check("duplicate active job rejected 409", s == 409, f"HTTP {s}")

    # cancel actually stops + cleans temp
    time.sleep(1.5)
    _, before = req("GET", f"/api/download/{slow_job['id']}")
    req("POST", f"/api/download/{slow_job['id']}/cancel")
    j = wait_status(slow_job["id"], ("cancelled", "completed", "failed"), timeout=20)
    temp_left = list((data_dir / "temp" / slow_job["id"]).glob("*")) if (data_dir / "temp" / slow_job["id"]).exists() else []
    check("cancel stops download + cleans temp", j["status"] == "cancelled" and not temp_left,
          f"was {before['bytes_downloaded']} bytes, status={j['status']}, temp files={len(temp_left)}")

    # retry after failure
    s, flaky = req("POST", "/api/download", {"url": f"{FILE}/flaky.mp4", "mode": "original", "connections": 2})
    j = wait_status(flaky["id"], ("failed", "completed"), timeout=30)
    check("failing download marked failed", j["status"] == "failed", f"err={j['error']}")
    urllib.request.urlopen(f"{FILE}/__enable_flaky", timeout=5).read()
    s, _ = req("POST", f"/api/download/{flaky['id']}/retry")
    j = wait_status(flaky["id"], ("completed", "failed"))
    check("retry after failure completes", s == 200 and j["status"] == "completed", f"status={j['status']}")

    # audio conversion
    s, ajob = req("POST", "/api/download", {"url": f"{FILE}/sample.mp4", "mode": "audio", "audio_format": "mp3", "connections": 4})
    j = wait_status(ajob["id"], ("completed", "failed"))
    mp3 = tmp / "out.mp3"
    if j["status"] == "completed":
        with urllib.request.urlopen(f"{API}/api/download/{ajob['id']}/file", timeout=30) as r:
            mp3.write_bytes(r.read())
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_name",
                            "-of", "json", str(mp3)], capture_output=True, text=True) if mp3.exists() else None
    pj = json.loads(probe.stdout) if probe and probe.stdout else {}
    dur = float(pj.get("format", {}).get("duration", 0))
    codec = pj.get("streams", [{}])[0].get("codec_name")
    check("audio MP3 conversion playable (ffprobe)", j["status"] == "completed" and codec == "mp3" and dur > 7,
          f"codec={codec} duration={dur:.1f}s size={mp3.stat().st_size if mp3.exists() else 0}")

    # frontend served
    with urllib.request.urlopen(API + "/", timeout=10) as r:
        html = r.read().decode()
    check("built frontend served by backend", "FastDownload" in html and 'id="root"' in html)

    # history + persistence across restart
    s, hist = req("GET", "/api/history")
    check("history lists jobs", s == 200 and len(hist) >= 4, f"{len(hist)} records")
    backend.terminate(); backend.wait(timeout=10)
    backend = start_backend()
    s, hist2 = req("GET", "/api/history")
    done = [x for x in hist2 if x["status"] == "completed" and x["file_available"]]
    check("history + files survive backend restart", len(hist2) == len(hist) and len(done) >= 3,
          f"{len(hist2)} records, {len(done)} completed files available")

    # delete + clear
    victim = done[0]["id"]
    s, _ = req("DELETE", f"/api/history/{victim}")
    s2, _ = req("GET", f"/api/download/{victim}")
    check("delete history record", s == 200 and s2 == 404)
    s, cleared = req("DELETE", "/api/history")
    s, hist3 = req("GET", "/api/history")
    check("clear history", cleared["deleted"] >= 1 and len(hist3) == 0, str(cleared))

    # real public direct link (best effort)
    pub = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
    try:
        s, info = req("POST", "/api/file/info", {"url": pub}, timeout=30)
        if s == 200:
            s, pjob = req("POST", "/api/download", {"url": pub, "mode": "original", "connections": 4})
            j = wait_status(pjob["id"], ("completed", "failed"), timeout=120)
            check("public direct link (MDN flower.mp4)", j["status"] == "completed",
                  f"size={info.get('size')} status={j['status']} err={j['error']}")
        else:
            check("public direct link (MDN flower.mp4)", False, f"info HTTP {s}: {info} (network may block)")
    except Exception as e:
        check("public direct link (MDN flower.mp4)", False, f"network error: {e}")
finally:
    backend.terminate()
    try: backend.wait(timeout=10)
    except Exception: backend.kill()
    file_server.shutdown()

passed = sum(1 for _, ok, _ in results if ok)
summary = f"\n{passed}/{len(results)} tests passed. Sample: {len(data)} bytes, sha256={src_sha[:16]}…\n"
print(summary)
(ROOT / "TEST-RESULTS.txt").write_text(
    "FastDownload Production — test results\n" +
    "\n".join(f"[{'PASS' if ok else 'FAIL'}] {n} {d}" for n, ok, d in results) + summary)
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(0 if passed == len(results) else 1)
