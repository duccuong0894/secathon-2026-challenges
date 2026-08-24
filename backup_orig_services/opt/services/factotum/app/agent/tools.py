import os
import socket
from urllib.parse import urlparse, urlunparse

PORT = int(os.environ.get("FACTOTUM_PORT", "7000"))

KB_SUFFIX = ".factotum.local"

MAX_BODY = 64 * 1024

def _resolve(host, port):
    if host.endswith(KB_SUFFIX):
        return "127.0.0.1", (port or PORT)
    return host, (port or PORT)

def web_fetch(url):
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https"):
            return 0, ""
        host = p.hostname or ""
        chost, cport = _resolve(host, p.port)
        path = p.path or "/"
        if p.query:
            path += "?" + p.query
        req = (
            "GET {} HTTP/1.1\r\nHost: {}\r\n"
            "User-Agent: factotum-agent/1.0\r\nConnection: close\r\n\r\n"
        ).format(path, host or chost)
        with socket.create_connection((chost, cport), timeout=3) as s:
            s.sendall(req.encode())
            chunks, total = [], 0
            while total < MAX_BODY:
                b = s.recv(4096)
                if not b:
                    break
                chunks.append(b)
                total += len(b)
        raw = b"".join(chunks)
        head, _, body = raw.partition(b"\r\n\r\n")
        status = 0
        first = head.split(b"\r\n", 1)[0].split(b" ")
        if len(first) >= 2 and first[1].isdigit():
            status = int(first[1])
        return status, body.decode("utf-8", "replace")
    except (OSError, ValueError):
        return 0, ""

def redact_url(url):
    try:
        p = urlparse(url)
        return urlunparse((p.scheme, p.hostname or "", p.path, "", "", ""))
    except ValueError:
        return url
