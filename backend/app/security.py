"""URL validation + SSRF guard. Hard boundary: no YouTube extraction."""
import ipaddress
import re
import socket
from urllib.parse import urlparse

BLOCKED_HOSTS = ("youtube.com", "youtu.be", "googlevideo.com", "youtube-nocookie.com")

class ValidationError(ValueError):
    pass

def _is_blocked_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == b or host.endswith("." + b) for b in BLOCKED_HOSTS)

def validate_url(url: str, allow_private: bool = False) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValidationError("URL is required.")
    url = url.strip()
    if len(url) > 4096:
        raise ValidationError("URL is too long.")
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise ValidationError("Only http:// and https:// direct file links are supported.")
    if not p.hostname:
        raise ValidationError("URL has no host.")
    if p.username or p.password:
        raise ValidationError("URLs with embedded credentials are not allowed.")
    host = p.hostname.lower()
    if _is_blocked_host(host):
        raise ValidationError("YouTube links are not supported. Paste a direct file link to content you have the right to download.")
    if allow_private:
        return url
    if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        raise ValidationError("Local/private addresses are blocked.")
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise ValidationError(f"Could not resolve host: {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ValidationError("Local/private network addresses are blocked (SSRF protection).")
    return url

def safe_filename(name: str, fallback: str = "download") -> str:
    name = (name or "").split("/")[-1].split("\\")[-1].strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = fallback
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:160] + dot + ext[:16]) if dot else name[:180]
    return name
