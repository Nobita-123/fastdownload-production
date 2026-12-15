"""Direct-link probing and Range downloading (stdlib only, no shell)."""
import mimetypes
import re
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import config
from .security import safe_filename, validate_url

UA = "FastDownload/1.0 (+direct-link downloader)"

class DownloadError(RuntimeError):
    pass

class _RedirectGuard(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, allow_private=config.ALLOW_PRIVATE)  # re-validate every hop
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def _open(url: str, headers: dict | None = None, method: str = "GET"):
    validate_url(url, allow_private=config.ALLOW_PRIVATE)
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})}, method=method)
    opener = urllib.request.build_opener(_RedirectGuard())
    return opener.open(req, timeout=config.REQUEST_TIMEOUT)

def _filename_from(headers, final_url: str) -> str:
    cd = headers.get("Content-Disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    if m:
        return safe_filename(unquote(m.group(1)))
    name = unquote(urlparse(final_url).path.rsplit("/", 1)[-1])
    if not name:
        ext = mimetypes.guess_extension((headers.get("Content-Type") or "").split(";")[0].strip()) or ""
        name = "download" + ext
    return safe_filename(name)

def probe(url: str) -> dict:
    """HEAD first; fall back to a 1-byte ranged GET."""
    last_err = None
    for method, headers in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            with _open(url, headers, method) as r:
                h = r.headers
                total = None
                cr = h.get("Content-Range", "")
                m = re.match(r"bytes \d+-\d+/(\d+)", cr)
                if m:
                    total = int(m.group(1))
                elif h.get("Content-Length") and method == "HEAD":
                    total = int(h["Content-Length"])
                elif h.get("Content-Length") and r.status == 200:
                    total = int(h["Content-Length"])
                range_ok = (h.get("Accept-Ranges", "").lower() == "bytes") or r.status == 206
                return {
                    "url": url, "final_url": r.geturl(),
                    "host": urlparse(r.geturl()).hostname,
                    "filename": _filename_from(h, r.geturl()),
                    "size": total,
                    "content_type": (h.get("Content-Type") or "application/octet-stream").split(";")[0].strip(),
                    "range_support": bool(range_ok),
                }
        except urllib.error.HTTPError as e:
            last_err = e
            if method == "GET" or e.code not in (403, 405, 501):
                raise DownloadError(f"Server returned HTTP {e.code} for that link.") from e
        except Exception as e:
            last_err = e
            if method == "GET":
                raise DownloadError(f"Could not reach that link: {e}") from e
    raise DownloadError(f"Could not probe that link: {last_err}")

def _stream_to_file(url, dest: Path, headers, cancel_event, on_bytes):
    with _open(url, headers) as r:
        if headers.get("Range") and r.status != 206:
            raise DownloadError("Server ignored the Range request.")
        with open(dest, "wb") as f:
            while True:
                if cancel_event.is_set():
                    raise DownloadError("__cancelled__")
                chunk = r.read1(256 * 1024) if hasattr(r, 'read1') else r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                on_bytes(len(chunk))

def download_file(url, info, connections, work_dir: Path, cancel_event, on_bytes) -> Path:
    """Download into work_dir/source.<ext>; multi-connection when ranges+size known."""
    import threading
    work_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(info["filename"]).suffix
    source = work_dir / f"source{ext}"
    total = info.get("size")
    if total and total > config.MAX_FILE_SIZE:
        raise DownloadError(f"File is {total} bytes, over the {config.MAX_FILE_SIZE}-byte limit.")
    if info.get("range_support") and total and connections > 1 and total > 256 * 1024:
        n = min(connections, 16)
        part_size = (total + n - 1) // n
        parts, errors = [], []
        def worker(i, start, end):
            part = work_dir / f"part{i}"
            parts.append((i, part))
            try:
                _stream_to_file(url, part, {"Range": f"bytes={start}-{end}"}, cancel_event, on_bytes)
                if part.stat().st_size != end - start + 1:
                    raise DownloadError(f"Part {i} incomplete.")
            except Exception as e:  # noqa: BLE001 - collected and re-raised
                errors.append(e)
        threads = []
        for i in range(n):
            start, end = i * part_size, min(total - 1, (i + 1) * part_size - 1)
            if start > end:
                break
            t = threading.Thread(target=worker, args=(i, start, end), daemon=True)
            t.start(); threads.append(t)
        for t in threads:
            t.join()
        if cancel_event.is_set():
            raise DownloadError("__cancelled__")
        if errors:
            raise errors[0]
        with open(source, "wb") as out:
            for _, part in sorted(parts):
                with open(part, "rb") as pf:
                    while chunk := pf.read(1024 * 1024):
                        out.write(chunk)
                part.unlink(missing_ok=True)
    else:
        _stream_to_file(url, source, {}, cancel_event, on_bytes)
    if cancel_event.is_set():
        raise DownloadError("__cancelled__")
    size = source.stat().st_size
    if size == 0:
        raise DownloadError("Downloaded file is empty.")
    if size > config.MAX_FILE_SIZE:
        raise DownloadError("File exceeded the maximum size limit.")
    if total and size != total:
        raise DownloadError(f"Size mismatch: got {size} of {total} bytes.")
    return source
