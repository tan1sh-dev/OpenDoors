"""Request-level protections: rate limiting, client IP, and security headers."""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.config import get_settings


class RateLimiter:
    """Sliding-window limiter kept in process memory.

    Good for a single-process deployment (the default Docker image). With several workers or
    hosts each process counts separately, so put a shared limiter (e.g. at the proxy) in front.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> None:
        if not get_settings().RATE_LIMIT_ENABLED:
            return
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                retry = max(1, int(window_seconds - (now - hits[0])))
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Please wait a moment and try again.",
                    headers={"Retry-After": str(retry)},
                )
            hits.append(now)
            if len(self._hits) > 50_000:  # bound memory under abuse
                self._hits.clear()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    # Behind a reverse proxy run uvicorn with --proxy-headers (and --forwarded-allow-ips)
    # so request.client reflects the real client address.
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str, limit: int, window_seconds: int):
    """FastAPI dependency factory: limit requests per client IP for a named bucket."""

    def dependency(request: Request) -> None:
        limiter.check(f"{bucket}:{client_ip(request)}", limit, window_seconds)

    return dependency


CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com data:",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "object-src 'none'",
    ]
)


def apply_security_headers(request: Request, response) -> None:
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    path = request.url.path
    # Swagger/ReDoc pages need inline scripts, so they keep their own defaults.
    if not (path.startswith("/docs") or path.startswith("/redoc")):
        h.setdefault("Content-Security-Policy", CSP)
    if get_settings().IS_PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    elif path == "/" or path.startswith("/static/"):
        # Revalidate on every load (cheap with ETags) so a deploy never leaves browsers running
        # old JavaScript against a changed API.
        h.setdefault("Cache-Control", "no-cache")
