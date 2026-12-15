from __future__ import annotations

import asyncio
import threading
import time
import uuid

from redis import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.logging import get_logger
from app.services.redis_client import get_redis_client

logger = get_logger(__name__)

_fallback_lock = threading.Lock()
_fallback_mutexes: dict[str, tuple[str, float]] = {}
_fallback_concurrency_slots: dict[str, float] = {}
_fallback_warnings: set[str] = set()


def _fallback_enabled(redis_client: Redis | None) -> bool:
    return (
        redis_client is None
        and settings.APP_ENV != "production"
        and not settings.REDIS_REQUIRED
    )


def _warn_fallback_once(class_name: str) -> None:
    with _fallback_lock:
        if class_name not in _fallback_warnings:
            _fallback_warnings.add(class_name)
            logger.warning("Redis unavailable; using in-process {} fallback", class_name)


def _acquire_fallback_mutex(key: str, token: str, ttl_seconds: int) -> bool:
    now = time.monotonic()
    with _fallback_lock:
        current = _fallback_mutexes.get(key)
        if current is not None and current[1] > now:
            return current[0] == token
        _fallback_mutexes[key] = (token, now + ttl_seconds)
        return True


def _release_fallback_mutex(key: str, token: str) -> None:
    with _fallback_lock:
        current = _fallback_mutexes.get(key)
        if current is not None and current[0] == token:
            del _fallback_mutexes[key]


def _acquire_fallback_slot(token: str, max_concurrent: int, ttl_seconds: int) -> bool:
    now = time.time()
    cutoff = now - ttl_seconds
    with _fallback_lock:
        expired = [
            slot_token
            for slot_token, timestamp in _fallback_concurrency_slots.items()
            if timestamp <= cutoff
        ]
        for slot_token in expired:
            del _fallback_concurrency_slots[slot_token]
        if len(_fallback_concurrency_slots) >= max_concurrent:
            return False
        _fallback_concurrency_slots[token] = now
        return True


def _release_fallback_slot(token: str) -> None:
    with _fallback_lock:
        _fallback_concurrency_slots.pop(token, None)


class RedisConcurrencyGate:
    """Distributed cap on concurrently running repo analyses.

    Backed by a Redis sorted set used as an expiring semaphore: each
    acquired slot is a member scored by its acquisition time. If a worker
    crashes or a Render instance sleeps mid-analysis without releasing its
    slot, that slot ages out after `slot_ttl_seconds` instead of leaking
    the counter forever (which a plain Redis INCR/DECR counter would do).

    The acquire check (ZREMRANGEBYSCORE + ZCARD + ZADD) is three round
    trips rather than one atomic Lua script, so two callers arriving in
    the same instant could both slip through when exactly one slot is
    left, admitting max+1 briefly. Given this app's traffic (a single
    free-tier instance, low concurrent usage), that's an acceptable
    trade-off for keeping the Redis surface to plain commands that are
    easy to fake in tests without a real server or Lua support.
    """

    KEY = "repo_analysis:semaphore"

    def __init__(
        self,
        max_concurrent_analyses: int,
        slot_ttl_seconds: int = settings.ANALYSIS_TIMEOUT_SECONDS + 60,
        redis_client: Redis | None = None,
    ) -> None:
        self._max_concurrent_analyses = max_concurrent_analyses
        self._slot_ttl_seconds = slot_ttl_seconds
        self._redis_client = redis_client

    def _client(self) -> Redis:
        return self._redis_client or get_redis_client()

    def _try_acquire_sync(self) -> str | None:
        now = time.time()
        token = uuid.uuid4().hex

        try:
            client = self._client()
            client.zremrangebyscore(self.KEY, "-inf", now - self._slot_ttl_seconds)
            if client.zcard(self.KEY) < self._max_concurrent_analyses:
                client.zadd(self.KEY, {token: now})
                return token
            return None
        except RedisError:
            if not _fallback_enabled(self._redis_client):
                raise
            _warn_fallback_once(type(self).__name__)
            if _acquire_fallback_slot(
                token, self._max_concurrent_analyses, self._slot_ttl_seconds
            ):
                return token
            return None

    def _release_sync(self, token: str) -> None:
        try:
            client = self._client()
            client.zrem(self.KEY, token)
        except RedisError:
            if not _fallback_enabled(self._redis_client):
                raise
            _warn_fallback_once(type(self).__name__)
        if self._redis_client is None:
            _release_fallback_slot(token)

    async def try_acquire(self) -> str | None:
        return await asyncio.to_thread(self._try_acquire_sync)

    async def release(self, token: str) -> None:
        await asyncio.to_thread(self._release_sync, token)


class RedisMutex:
    """Distributed per-key mutex backed by Redis SET NX EX.

    Replaces a module-level `dict[str, asyncio.Lock]`, which only
    coordinated requests within a single process and was wiped on every
    restart. Acquisition polls with a timeout rather than blocking forever,
    since a distributed lock can otherwise wait indefinitely on a holder
    that has crashed and never released.

    Release does a plain GET-then-DEL (not an atomic Lua compare-and-delete)
    to keep the Redis surface to commands the in-memory test fake can
    trivially implement. There's a narrow window where a lock could expire
    and be re-acquired by someone else between the GET and the DEL, in
    which case this could delete a lock we no longer own — acceptable here
    since the mutex only guards a brief synchronous section per request,
    not the actual repo analysis.
    """

    def __init__(
        self, key_prefix: str = "repo_lock", ttl_seconds: int = 30, redis_client: Redis | None = None
    ) -> None:
        self._key_prefix = key_prefix
        self._ttl_seconds = ttl_seconds
        self._redis_client = redis_client

    def _client(self) -> Redis:
        return self._redis_client or get_redis_client()

    def _key(self, name: str) -> str:
        return f"{self._key_prefix}:{name}"

    def _acquire_sync(self, key: str, token: str) -> bool:
        try:
            client = self._client()
            return bool(client.set(key, token, nx=True, ex=self._ttl_seconds))
        except RedisError:
            if not _fallback_enabled(self._redis_client):
                raise
            _warn_fallback_once(type(self).__name__)
            return _acquire_fallback_mutex(key, token, self._ttl_seconds)

    def _release_sync(self, key: str, token: str) -> None:
        try:
            client = self._client()
            if client.get(key) == token:
                client.delete(key)
        except RedisError:
            if not _fallback_enabled(self._redis_client):
                raise
            _warn_fallback_once(type(self).__name__)
        if self._redis_client is None:
            _release_fallback_mutex(key, token)

    async def acquire(self, name: str, timeout: float = 20.0, poll_interval: float = 0.2) -> str | None:
        key = self._key(name)
        token = uuid.uuid4().hex
        deadline = time.monotonic() + timeout
        while True:
            if await asyncio.to_thread(self._acquire_sync, key, token):
                return token
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(poll_interval)

    async def release(self, name: str, token: str) -> None:
        key = self._key(name)
        await asyncio.to_thread(self._release_sync, key, token)