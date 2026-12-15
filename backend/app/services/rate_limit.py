from __future__ import annotations

import ipaddress
import threading
import time

from fastapi import HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.logging import get_logger
from app.services.redis_client import get_redis_client

logger = get_logger(__name__)

_warned_redis_prefixes: set[str] = set()
_warned_redis_prefixes_lock = threading.Lock()


class IPRateLimiter:
    def __init__(
        self,
        max_requests: int,
        window_seconds: int,
        redis_client: Redis | None = None,
        key_prefix: str = "default",
        fail_open_on_redis_error: bool = False,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.key_prefix = key_prefix
        self._redis_client = redis_client
        self.fail_open_on_redis_error = fail_open_on_redis_error

    @staticmethod
    def resolve_client_ip(request: Request) -> str:
        client_host = request.client.host if request.client and request.client.host else None

        if settings.TRUST_PROXY_HEADERS and settings.TRUSTED_PROXY_COUNT > 0:
            forwarded_for = request.headers.get("x-forwarded-for", "")
            logger.debug("client.host={} x-forwarded-for={!r}", client_host, forwarded_for)

            # Each trusted proxy appends the address it saw, so the entry that many
            # positions from the right is the one the outermost trusted proxy recorded.
            entries = [entry.strip() for entry in forwarded_for.split(",")]
            if len(entries) >= settings.TRUSTED_PROXY_COUNT:
                candidate = entries[-settings.TRUSTED_PROXY_COUNT]
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    pass
        elif settings.TRUST_PROXY_HEADERS:
            # Count of 0 keeps the legacy behavior: trust the leftmost entry.
            forwarded_for = request.headers.get("x-forwarded-for", "")
            if forwarded_for:
                forwarded_ip = forwarded_for.split(",")[0].strip()
                if forwarded_ip:
                    return forwarded_ip

        if client_host:
            return client_host

        return "unknown"

    def _get_redis_client(self) -> Redis:
        return self._redis_client or get_redis_client()

    @staticmethod
    def _redis_optional() -> bool:
        return settings.APP_ENV != "production" and not settings.REDIS_REQUIRED

    def _warn_redis_unavailable_once(self, exc: RedisError) -> None:
        with _warned_redis_prefixes_lock:
            if self.key_prefix not in _warned_redis_prefixes:
                _warned_redis_prefixes.add(self.key_prefix)
                logger.warning(
                    "Rate limiter Redis unavailable for {}: {}", self.key_prefix, exc
                )

    def peek(self, ip_address: str, fail_open: bool = False) -> bool:
        """Check remaining capacity without incrementing the fixed-window counter."""
        now = time.time()
        window_id = int(now // self.window_seconds)
        try:
            redis_client = self._get_redis_client()
            key = f"rate_limit:{self.key_prefix}:{ip_address}:{window_id}"
            count = redis_client.get(key)
            current_count = int(count) if count is not None else 0
        except RedisError as exc:
            if fail_open or self.fail_open_on_redis_error or self._redis_optional():
                self._warn_redis_unavailable_once(exc)
                return True
            logger.warning(
                "Rate limiter Redis unavailable for {}: {}", self.key_prefix, exc
            )
            raise HTTPException(
                status_code=503,
                detail="Rate limiter unavailable, try again shortly",
            ) from exc

        return current_count < self.max_requests

    def allow(self, ip_address: str, fail_open: bool = False) -> bool:
        """Fixed-window counter: O(1) redis ops per call.

        Requests are bucketed into non-overlapping windows of size
        `window_seconds`. Each bucket has its own counter key that expires
        on its own, so there is no need to scan or sum multiple keys.
        """
        now = time.time()
        window_id = int(now // self.window_seconds)
        try:
            redis_client = self._get_redis_client()
            key = f"rate_limit:{self.key_prefix}:{ip_address}:{window_id}"
            count = int(redis_client.incr(key))
            if count == 1:
                redis_client.expire(key, self.window_seconds + 1)
        except RedisError as exc:
            if fail_open or self.fail_open_on_redis_error or self._redis_optional():
                self._warn_redis_unavailable_once(exc)
                return True
            logger.warning(
                "Rate limiter Redis unavailable for {}: {}", self.key_prefix, exc
            )
            raise HTTPException(
                status_code=503,
                detail="Rate limiter unavailable, try again shortly",
            ) from exc

        return count <= self.max_requests