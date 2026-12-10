from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Small in-process limiter suitable for a single Render instance.

    Keys are (client IP, auth fingerprint, path) so hundreds of candidates
    behind one shared lab/NAT IP each get their own allowance instead of
    throttling one another. Candidate exam endpoints (attempt-token
    authenticated, latency-sensitive) get a generous bucket. For
    multi-instance deployments, replace with a Redis-backed limiter.
    """

    # Floor for candidate-path buckets (per student token / per IP anonymous).
    CANDIDATE_PER_MINUTE_FLOOR = 1200

    def __init__(self, app, per_minute: int = 120, login_per_minute: int = 10):
        super().__init__(app)
        self.per_minute = per_minute
        self.login_per_minute = login_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _client_key(self, request: Request) -> str:
        forwarded = request.headers.get("x-forwarded-for")
        ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")
        auth = request.headers.get("authorization") or ""
        fingerprint = hashlib.sha256(auth.encode()).hexdigest()[:16] if auth else "anon"
        return f"{ip}:{fingerprint}:{request.url.path}"

    def _allowed(self, key: str, limit: int) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            window = self._hits[key]
            while window and window[0] <= now - 60:
                window.popleft()
            if len(window) >= limit:
                return False, 0
            window.append(now)
            if len(self._hits) > 10000:
                # Bound memory: drop keys whose windows have fully expired.
                for stale in [k for k, w in self._hits.items() if not w or w[0] <= now - 60]:
                    del self._hits[stale]
            return True, limit - len(window)

    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS":
            return await call_next(request)
        path = request.url.path
        if path in ("/api/health", "/"):
            return await call_next(request)
        is_login = path.endswith("/auth/login") or path.endswith("/auth/lecturer/login")
        is_candidate = "/candidate" in path
        if is_login:
            limit = self.login_per_minute
        elif is_candidate:
            limit = max(self.per_minute * 10, self.CANDIDATE_PER_MINUTE_FLOOR)
        else:
            limit = self.per_minute
        allowed, remaining = self._allowed(self._client_key(request), limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please wait a minute and try again."},
                headers={"Retry-After": "60"},
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        return response
