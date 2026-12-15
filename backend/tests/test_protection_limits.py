import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import time
from types import SimpleNamespace

import pytest

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from starlette.requests import Request

from app.api.dependencies import _require_api_key
from app.config import settings
import app.api.routes.repos as repos_module
import app.services.ai as ai_module
import app.main as main_module
from app.exceptions import (
    AIBudgetExceededError,
    AIServiceError,
    AIMalformedResponseError,
    RepoNotFoundError,
)
from app.schemas.repository import AnalyzeRequest
from app.services.ai import AIService
from app.services.github import GithubService
from app.services.rate_limit import IPRateLimiter


class DummyResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError("request failed")


class DummyGroqMessage:
    def __init__(self, content: str):
        self.content = content


class DummyGroqChoice:
    def __init__(self, content: str):
        self.message = DummyGroqMessage(content)


class DummyGroqResponse:
    def __init__(self, content: str):
        self.choices = [DummyGroqChoice(content)]
        self.usage = None


class FakeRedis:
    def __init__(self):
        self.values: dict[str, int] = {}
        self.expirations: dict[str, int] = {}
        self.sorted_sets: dict[str, dict[str, float]] = {}
        self._script_lock = Lock()

    def incr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    def decr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) - 1
        return self.values[key]

    def register_script(self, script: str):
        def execute(*, keys: list[str], args: list[int]) -> int:
            with self._script_lock:
                if "DECR" in script:
                    for key in keys:
                        if self.values.get(key, 0) > 0:
                            self.decr(key)
                    return 0

                for index, key in enumerate(keys):
                    if self.values.get(key, 0) >= int(args[index]):
                        return index + 1

                for index, key in enumerate(keys):
                    self.incr(key)
                    if self.ttl(key) == -1:
                        self.expire(key, int(args[index + len(keys)]))
                return 0

        return execute

    def expire(self, key: str, ttl: int) -> bool:
        self.expirations[key] = ttl
        return True

    def ttl(self, key: str) -> int:
        return self.expirations.get(key, -1)

    def set(self, key: str, value, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self.values:
            return False
        self.values[key] = int(value)
        if ex is not None:
            self.expirations[key] = ex
        return True

    def get(self, key: str):
        value = self.values.get(key)
        return None if value is None else str(value)

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        entries = self.sorted_sets.setdefault(key, {})
        for member, score in mapping.items():
            entries[str(member)] = float(score)
        return len(mapping)

    def zremrangebyscore(self, key: str, min_score: float, max_score: float) -> int:
        entries = self.sorted_sets.get(key)
        if not entries:
            return 0

        to_remove = [member for member, score in entries.items() if score <= max_score]
        for member in to_remove:
            entries.pop(member, None)
        return len(to_remove)

    def zcard(self, key: str) -> int:
        return len(self.sorted_sets.get(key, {}))


class DummyGroqCompletions:
    def __init__(self, handler):
        self._handler = handler

    def create(self, *args, **kwargs):
        return self._handler(*args, **kwargs)


class DummyGroqChat:
    def __init__(self, handler):
        self.completions = DummyGroqCompletions(handler)


class DummyGroqClient:
    def __init__(self, handler):
        self.chat = DummyGroqChat(handler)


@pytest.fixture(autouse=True)
def disable_ai_summary_reservation_for_budget_unit_tests(monkeypatch):
    monkeypatch.setattr(settings, "AI_SUMMARY_RESERVED_HOURLY", 0)


def test_github_service_caps_large_file_tree(monkeypatch):
    service = GithubService()
    tree_payload = {
        "tree": [
            {"type": "blob", "path": f"src/file_{index}.py", "size": 10}
            for index in range(350)
        ]
    }

    monkeypatch.setattr("app.services.github.requests.get", lambda *args, **kwargs: DummyResponse(200, tree_payload))

    capped_files = service.get_file_tree("octocat", "hello-world", "main")

    assert len(capped_files) == 300
    assert capped_files[0]["path"] == "src/file_0.py"
    assert capped_files.discovered_files == 350


def test_rate_limiter_allows_exact_limit_and_rejects_next(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr("app.services.rate_limit.time.time", lambda: 1000)
    limiter = IPRateLimiter(max_requests=2, window_seconds=60, redis_client=fake_redis)

    assert limiter.allow("203.0.113.1") is True
    assert limiter.allow("203.0.113.1") is True
    assert limiter.allow("203.0.113.1") is False


def test_rate_limiter_peek_reports_capacity_without_incrementing(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr("app.services.rate_limit.time.time", lambda: 1000)
    limiter = IPRateLimiter(
        max_requests=2,
        window_seconds=60,
        redis_client=fake_redis,
        key_prefix="peek_test",
    )

    assert limiter.peek("203.0.113.1") is True
    assert fake_redis.values == {}
    assert limiter.allow("203.0.113.1") is True
    assert limiter.peek("203.0.113.1") is True
    assert limiter.allow("203.0.113.1") is True
    assert limiter.peek("203.0.113.1") is False
    assert len(fake_redis.values) == 1


def test_rate_limiter_prefixes_isolate_independent_limits(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr("app.services.rate_limit.time.time", lambda: 1000)
    repo_limiter = IPRateLimiter(
        max_requests=1,
        window_seconds=60,
        key_prefix="repo_analysis",
        redis_client=fake_redis,
    )
    file_limiter = IPRateLimiter(
        max_requests=1,
        window_seconds=60,
        key_prefix="file_analysis",
        redis_client=fake_redis,
    )

    assert repo_limiter.allow("203.0.113.3") is True
    assert repo_limiter.allow("203.0.113.3") is False
    assert file_limiter.allow("203.0.113.3") is True


def test_rate_limiter_window_expiry_allows_new_requests(monkeypatch):
    fake_redis = FakeRedis()
    current_time = [1000]
    monkeypatch.setattr("app.services.rate_limit.time.time", lambda: current_time[0])
    limiter = IPRateLimiter(max_requests=2, window_seconds=5, redis_client=fake_redis)

    assert limiter.allow("203.0.113.2") is True
    assert limiter.allow("203.0.113.2") is True

    current_time[0] += 6

    assert limiter.allow("203.0.113.2") is True


@pytest.mark.parametrize("operation", ["allow", "peek"])
def test_rate_limiter_fails_open_when_redis_optional_in_development(
    monkeypatch, operation
):
    class UnavailableRedis:
        def incr(self, key):
            raise RedisError("Redis unavailable")

        def get(self, key):
            raise RedisError("Redis unavailable")

    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "REDIS_REQUIRED", False)
    limiter = IPRateLimiter(
        1,
        60,
        redis_client=UnavailableRedis(),
        key_prefix=f"dev_optional_{operation}",
    )

    assert getattr(limiter, operation)("192.0.2.1") is True


@pytest.mark.parametrize("operation", ["allow", "peek"])
def test_rate_limiter_fails_closed_in_production(
    monkeypatch, operation
):
    class UnavailableRedis:
        def incr(self, key):
            raise RedisError("Redis unavailable")

        def get(self, key):
            raise RedisError("Redis unavailable")

    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "REDIS_REQUIRED", False)
    limiter = IPRateLimiter(
        1,
        60,
        redis_client=UnavailableRedis(),
        key_prefix=f"production_required_{operation}",
    )

    with pytest.raises(HTTPException) as exc_info:
        getattr(limiter, operation)("192.0.2.1")

    assert exc_info.value.status_code == 503


def _forwarded_request(header: str | None, client_host: str = "203.0.113.5"):
    headers = {} if header is None else {"x-forwarded-for": header}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=client_host))


def test_rate_limiter_uses_leftmost_forwarded_for_when_count_is_zero(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 0)

    request = _forwarded_request("198.51.100.7, 10.0.0.1")

    assert IPRateLimiter.resolve_client_ip(request) == "198.51.100.7"


def test_rate_limiter_ignores_spoofed_leftmost_entry_with_count_one(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 1)

    # Client forged "1.2.3.4"; the trusted proxy appended the real client "198.51.100.7".
    request = _forwarded_request("1.2.3.4, 198.51.100.7")

    assert IPRateLimiter.resolve_client_ip(request) == "198.51.100.7"


def test_rate_limiter_count_two_picks_entry_two_from_right(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 2)

    request = _forwarded_request("1.2.3.4, 198.51.100.7, 10.0.0.1")

    assert IPRateLimiter.resolve_client_ip(request) == "198.51.100.7"


def test_rate_limiter_strips_whitespace_around_entries(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 1)

    request = _forwarded_request("  1.2.3.4 ,   198.51.100.7  ")

    assert IPRateLimiter.resolve_client_ip(request) == "198.51.100.7"


def test_rate_limiter_falls_back_when_header_is_shorter_than_count(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 2)

    request = _forwarded_request("198.51.100.7")

    assert IPRateLimiter.resolve_client_ip(request) == "203.0.113.5"


def test_rate_limiter_falls_back_when_selected_entry_is_invalid(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 1)

    request = _forwarded_request("198.51.100.7, not-an-ip")

    assert IPRateLimiter.resolve_client_ip(request) == "203.0.113.5"


def test_rate_limiter_ignores_forwarded_for_when_flag_is_off(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", False)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_COUNT", 1)

    request = _forwarded_request("198.51.100.7")

    assert IPRateLimiter.resolve_client_ip(request) == "203.0.113.5"


def test_ai_service_enforces_budget_limits():
    service = AIService(hourly_limit=1, daily_limit=1, redis_client=FakeRedis())

    service.ensure_budget_available()
    with pytest.raises(AIServiceError):
        service.ensure_budget_available()


def test_file_budget_reserves_hourly_capacity_for_repo_summaries(monkeypatch):
    monkeypatch.setattr(settings, "AI_SUMMARY_RESERVED_HOURLY", 2)
    redis = FakeRedis()
    service = AIService(
        hourly_limit=5,
        daily_limit=20,
        client_hourly_limit=20,
        client_daily_limit=20,
        redis_client=redis,
    )

    for index in range(3):
        service.ensure_budget_available(client_ip=f"file-client-{index}")

    with pytest.raises(AIBudgetExceededError, match="hourly budget exceeded"):
        service.ensure_budget_available(client_ip="file-client-extra")
    assert redis.get("ai_budget:hourly") == "3"

    service.client = DummyGroqClient(
        lambda *args, **kwargs: DummyGroqResponse('{"summary":"summary"}')
    )
    assert service.generate_repo_summary("owner/repo", ["src/app.py"]) == "summary"
    assert redis.get("ai_budget:hourly") == "4"

    assert service.generate_repo_summary("owner/repo", ["src/app.py"]) == "summary"
    assert redis.get("ai_budget:hourly") == "5"
    with pytest.raises(AIBudgetExceededError, match="hourly budget exceeded"):
        service.generate_repo_summary("owner/repo", ["src/app.py"])


def test_ai_service_global_budget_exceeded_even_with_new_client_ip():
    service = AIService(
        hourly_limit=2,
        daily_limit=100,
        client_hourly_limit=1,
        client_daily_limit=100,
        redis_client=FakeRedis(),
    )

    service.ensure_budget_available(client_ip="198.51.100.7")
    service.ensure_budget_available(client_ip="198.51.100.8")

    with pytest.raises(AIServiceError, match="hourly budget exceeded"):
        service.ensure_budget_available(client_ip="198.51.100.9")


def test_ai_service_client_budget_exceeded_while_global_budget_has_room():
    service = AIService(
        hourly_limit=10,
        daily_limit=100,
        client_hourly_limit=1,
        client_daily_limit=100,
        redis_client=FakeRedis(),
    )

    service.ensure_budget_available(client_ip="198.51.100.7")

    with pytest.raises(AIBudgetExceededError, match="client"):
        service.ensure_budget_available(client_ip="198.51.100.7")


def test_ai_auto_client_uses_automatic_hourly_budget(monkeypatch, fake_redis):
    monkeypatch.setattr(settings, "AI_AUTO_HOURLY_LIMIT", 60)
    monkeypatch.setattr(settings, "AI_AUTO_DAILY_LIMIT", 300)
    service = AIService(
        hourly_limit=100,
        daily_limit=1000,
        client_hourly_limit=20,
        client_daily_limit=60,
        redis_client=fake_redis,
    )

    for _ in range(60):
        service.ensure_budget_available(client_ip="system:auto")

    with pytest.raises(AIBudgetExceededError, match="client"):
        service.ensure_budget_available(client_ip="system:auto")


def test_ai_auto_client_uses_automatic_daily_budget(monkeypatch, fake_redis):
    monkeypatch.setattr(settings, "AI_AUTO_HOURLY_LIMIT", 60)
    monkeypatch.setattr(settings, "AI_AUTO_DAILY_LIMIT", 2)
    service = AIService(
        hourly_limit=100,
        daily_limit=1000,
        client_hourly_limit=20,
        client_daily_limit=1,
        redis_client=fake_redis,
    )

    service.ensure_budget_available(client_ip="system:auto")
    service.ensure_budget_available(client_ip="system:auto")

    with pytest.raises(AIBudgetExceededError, match="daily client"):
        service.ensure_budget_available(client_ip="system:auto")


def test_ai_normal_client_remains_capped_at_client_hourly_budget(fake_redis):
    service = AIService(
        hourly_limit=100,
        daily_limit=1000,
        client_hourly_limit=20,
        client_daily_limit=60,
        redis_client=fake_redis,
    )

    for _ in range(20):
        service.ensure_budget_available(client_ip="198.51.100.7")

    with pytest.raises(AIBudgetExceededError, match="client"):
        service.ensure_budget_available(client_ip="198.51.100.7")


def test_ai_client_budget_rejection_does_not_increment_global_counters():
    redis = FakeRedis()
    service = AIService(
        hourly_limit=10,
        daily_limit=10,
        client_hourly_limit=1,
        client_daily_limit=10,
        redis_client=redis,
    )

    service.ensure_budget_available(client_ip="198.51.100.7")
    global_counts = (redis.get("ai_budget:hourly"), redis.get("ai_budget:daily"))

    with pytest.raises(AIBudgetExceededError):
        service.ensure_budget_available(client_ip="198.51.100.7")

    assert (redis.get("ai_budget:hourly"), redis.get("ai_budget:daily")) == global_counts


def test_ai_global_budget_rejection_does_not_increment_counters():
    redis = FakeRedis()
    service = AIService(
        hourly_limit=1,
        daily_limit=10,
        client_hourly_limit=10,
        client_daily_limit=10,
        redis_client=redis,
    )

    service.ensure_budget_available(client_ip="198.51.100.7")
    counts = dict(redis.values)

    with pytest.raises(AIBudgetExceededError):
        service.ensure_budget_available(client_ip="198.51.100.8")

    assert redis.values == counts


def test_concurrent_ai_budget_reservations_never_exceed_limit(fake_redis):
    service = AIService(
        hourly_limit=5,
        daily_limit=100,
        client_hourly_limit=100,
        client_daily_limit=100,
        redis_client=fake_redis,
    )

    def reserve_budget() -> bool:
        try:
            service.ensure_budget_available()
            return True
        except AIBudgetExceededError:
            return False

    with ThreadPoolExecutor(max_workers=24) as executor:
        successes = list(executor.map(lambda _: reserve_budget(), range(60)))

    assert sum(successes) == 5
    assert fake_redis.get("ai_budget:hourly") == "5"


def _track_budget_refunds(service, monkeypatch):
    calls = []
    refund_budget = service.refund_budget

    def tracked_refund(client_ip=None):
        calls.append(client_ip)
        refund_budget(client_ip)

    monkeypatch.setattr(service, "refund_budget", tracked_refund)
    return calls


def _assert_client_budget_refunded(redis, client_ip):
    keys = (
        "ai_budget:hourly",
        "ai_budget:daily",
        f"ai_budget:hourly:{client_ip}",
        f"ai_budget:daily:{client_ip}",
    )
    assert [int(redis.get(key) or 0) for key in keys] == [0, 0, 0, 0]


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        ("provider", AIServiceError),
        ("malformed", AIMalformedResponseError),
    ],
)
def test_generate_repo_summary_refunds_budget_on_failure(
    monkeypatch, failure, expected_error
):
    client_ip = "198.51.100.7"
    redis = FakeRedis()
    service = AIService(redis_client=redis)
    refunds = _track_budget_refunds(service, monkeypatch)

    def fail_provider(*args, **kwargs):
        if failure == "malformed":
            return DummyGroqResponse("not valid json")
        raise RuntimeError("provider unavailable")

    service.client = DummyGroqClient(fail_provider)

    with pytest.raises(expected_error):
        service.generate_repo_summary("owner/repo", ["src/app.py"], client_ip=client_ip)

    assert refunds == [client_ip]
    _assert_client_budget_refunded(redis, client_ip)


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        ("provider", AIServiceError),
        ("malformed", AIMalformedResponseError),
        ("timeout", AIServiceError),
    ],
)
def test_analyze_file_refunds_budget_on_failure(
    monkeypatch, failure, expected_error
):
    client_ip = "198.51.100.7"
    redis = FakeRedis()
    service = AIService(redis_client=redis)
    refunds = _track_budget_refunds(service, monkeypatch)
    service.client = DummyGroqClient(lambda *args, **kwargs: DummyGroqResponse(""))

    def fail_provider(*args, **kwargs):
        if failure == "malformed":
            raise AIMalformedResponseError("invalid_json")
        if failure == "timeout":
            time.sleep(0.2)
            return {}
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(service, "_call_analyze_file", fail_provider)

    with pytest.raises(expected_error):
        asyncio.run(
            service.analyze_file(
                "src/app.py",
                "print('hello')",
                timeout_seconds=0.005 if failure == "timeout" else 1,
                client_ip=client_ip,
            )
        )

    assert refunds == [client_ip]
    _assert_client_budget_refunded(redis, client_ip)


def test_budget_rejection_does_not_refund(monkeypatch):
    service = AIService(hourly_limit=0, redis_client=FakeRedis())
    refunds = _track_budget_refunds(service, monkeypatch)
    service.client = DummyGroqClient(lambda *args, **kwargs: DummyGroqResponse(""))

    with pytest.raises(AIBudgetExceededError):
        service.generate_repo_summary("owner/repo", ["src/app.py"])
    with pytest.raises(AIBudgetExceededError):
        asyncio.run(service.analyze_file("src/app.py", "print('hello')"))

    assert refunds == []


def test_refund_budget_never_decrements_counters_below_zero():
    client_ip = "198.51.100.7"
    redis = FakeRedis()
    service = AIService(redis_client=redis)

    service.refund_budget(client_ip)
    service.ensure_budget_available(client_ip)
    service.refund_budget(client_ip)
    service.refund_budget(client_ip)

    _assert_client_budget_refunded(redis, client_ip)


def test_ai_budget_counters_receive_ttl_when_initialized():
    redis = FakeRedis()
    service = AIService(redis_client=redis)

    service.ensure_budget_available(client_ip="198.51.100.7")

    assert redis.expirations == {
        "ai_budget:hourly:198.51.100.7": 3600,
        "ai_budget:daily:198.51.100.7": 86400,
        "ai_budget:hourly": 3600,
        "ai_budget:daily": 86400,
    }


def test_ai_budget_repairs_legacy_counter_without_ttl():
    redis = FakeRedis()
    redis.values["ai_budget:hourly"] = 1
    service = AIService(redis_client=redis)

    service.ensure_budget_available()

    assert redis.expirations["ai_budget:hourly"] == 3600


def test_ai_service_defaults_use_shared_and_per_client_budget_limits():
    service = AIService(redis_client=FakeRedis())

    assert service.hourly_limit == 300
    assert service.daily_limit == 1500
    assert service.client_hourly_limit == 20
    assert service.client_daily_limit == 60


def test_ai_service_uses_redis_budgets(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(ai_module, "get_redis_client", lambda: fake_redis)

    first_service = AIService(hourly_limit=1, daily_limit=1)
    second_service = AIService(hourly_limit=1, daily_limit=1)

    first_service.ensure_budget_available()

    with pytest.raises(AIServiceError):
        second_service.ensure_budget_available()


def test_repo_api_key_dependency(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", None)
    assert _require_api_key() is None
    assert _require_api_key("secret-token") is None
    assert _require_api_key("wrong-token") is None

    monkeypatch.setattr(settings, "API_KEY", "secret-token")
    assert _require_api_key("secret-token") is None

    with pytest.raises(HTTPException) as exc_info:
        _require_api_key("wrong-token")

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid API key"


def test_ai_service_retries_with_async_sleep_and_timeout(monkeypatch):
    service = AIService(hourly_limit=10, daily_limit=10)
    service.client = object()
    service.ensure_budget_available = lambda client_ip=None: None
    service.refund_budget = lambda client_ip=None: None

    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    class FakeRateLimitError(Exception):
        def __init__(self):
            super().__init__("too many requests")
            self.status_code = 429

    def fake_call_analyze_file(*args, **kwargs):
        raise FakeRateLimitError()

    monkeypatch.setattr(ai_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(service, "_call_analyze_file", fake_call_analyze_file)

    with pytest.raises(AIServiceError):
        asyncio.run(service.analyze_file("foo.py", "print('hi')"))

    assert slept


def test_ai_service_does_not_retry_on_malformed_model_output(monkeypatch):
    service = AIService(hourly_limit=10, daily_limit=10)
    service.client = DummyGroqClient(
        lambda *args, **kwargs: DummyGroqResponse("```json\nnot actually json")
    )
    service.ensure_budget_available = lambda client_ip=None: None
    service.refund_budget = lambda client_ip=None: None

    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    monkeypatch.setattr(ai_module.asyncio, "sleep", fake_sleep)

    with pytest.raises(AIServiceError) as exc_info:
        asyncio.run(service.analyze_file("foo.py", "print('hi')"))

    assert "invalid_json" in str(exc_info.value)
    assert slept == []


def test_ai_service_retries_only_on_actual_rate_limit_errors(monkeypatch):
    service = AIService(hourly_limit=10, daily_limit=10)
    service.client = object()
    service.ensure_budget_available = lambda client_ip=None: None

    slept: list[float] = []
    attempts = {"count": 0}

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    class FakeRateLimitError(Exception):
        def __init__(self):
            super().__init__("too many requests")
            self.status_code = 429

    def fake_call_analyze_file(*args, **kwargs):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise FakeRateLimitError()
        return {
            "summary": "ok",
            "summary_detail": "This file is a simple test stub that verifies retry behavior. It simulates a Groq rate limit error twice before returning a valid result. This lets the service exercise retry delays and timeout handling.",
            "complexity": "low",
            "role": "utility",
        }

    monkeypatch.setattr(ai_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(service, "_call_analyze_file", fake_call_analyze_file)

    result = asyncio.run(service.analyze_file("foo.py", "print('hi')"))

    assert result["summary"] == "ok"
    assert attempts["count"] == 3
    assert len(slept) == 2


def test_ai_service_requests_structured_json_output(monkeypatch):
    service = AIService(hourly_limit=10, daily_limit=10)

    captured_kwargs = {}

    def fake_create(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return DummyGroqResponse(
            '{"summary":"ok","summary_detail":"A simple test response with an extended summary detail field.","complexity":"low","role":"utility"}'
        )

    service.client = DummyGroqClient(fake_create)

    result = service._call_analyze_file("foo.py", "print('hi')")

    assert result == {
        "summary": "ok",
        "summary_detail": "A simple test response with an extended summary detail field.",
        "complexity": "low",
        "role": "utility",
    }
    assert captured_kwargs["response_format"] == {"type": "json_object"}


def test_ai_service_hourly_limit_three(fake_redis):
    service = AIService(hourly_limit=3, daily_limit=1000, redis_client=fake_redis)

    # first three calls should succeed
    service.ensure_budget_available()
    service.ensure_budget_available()
    service.ensure_budget_available()

    # fourth call exceeds hourly budget
    with pytest.raises(AIServiceError):
        service.ensure_budget_available()


def test_ai_service_daily_limit_persists_across_hourly_reset(fake_redis):
    service = AIService(hourly_limit=1000, daily_limit=2, redis_client=fake_redis)

    # two requests consume the daily budget
    service.ensure_budget_available()
    service.ensure_budget_available()

    # simulate hourly key expiring (advance clock past 1 hour)
    fake_redis.advance(3601)

    # next request should still count against daily budget and raise
    with pytest.raises(AIServiceError):
        service.ensure_budget_available()


def test_ip_rate_limiter_per_ip_isolation_and_burst_rejection(fake_redis):
    limiter = IPRateLimiter(max_requests=2, window_seconds=5, redis_client=fake_redis)

    # interleave requests across two IPs; each IP has independent counters
    assert limiter.allow("1.1.1.1") is True
    assert limiter.allow("1.1.1.1") is True
    assert limiter.allow("2.2.2.2") is True
    assert limiter.allow("2.2.2.2") is True

    # further requests for each IP are blocked independently
    assert limiter.allow("1.1.1.1") is False
    assert limiter.allow("2.2.2.2") is False


def test_ip_rate_limiter_burst_within_same_second(fake_redis):
    limiter = IPRateLimiter(max_requests=2, window_seconds=5, redis_client=fake_redis)

    results = [limiter.allow("203.0.113.10") for _ in range(3)]
    assert results == [True, True, False]


def test_redis_rate_limit_failure_fails_open_for_repo_reads_only(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_REQUIRED", True)

    class UnavailableRedis:
        def incr(self, key):
            raise RedisError("Redis unavailable")

    unavailable_redis = UnavailableRedis()
    monkeypatch.setattr(
        repos_module,
        "repo_read_rate_limiter",
        IPRateLimiter(
            60,
            60,
            redis_client=unavailable_redis,
            key_prefix="read_test",
            fail_open_on_redis_error=True,
        ),
    )
    monkeypatch.setattr(
        repos_module,
        "repo_rate_limiter",
        IPRateLimiter(20, 60, redis_client=unavailable_redis, key_prefix="analyze_test"),
    )

    repo = SimpleNamespace(
        id=1,
        github_url="https://github.com/octocat/hello-world",
        repo_name="hello-world",
        owner="octocat",
        default_branch="main",
        commit_sha=None,
        updated_at=None,
        status="ready",
        refresh_status=None,
        refresh_error=None,
        summary="cached",
        total_files=0,
        discovered_files=0,
        skipped_files=0,
        truncated=False,
    )

    class FakeQuery:
        def __init__(self, value=None, values=None):
            self.value = value
            self.values = values or []

        def filter(self, *args):
            return self

        def first(self):
            return self.value

        def all(self):
            return self.values

    class FakeDB:
        def query(self, model):
            if model is repos_module.Repository:
                return FakeQuery(value=repo)
            return FakeQuery(values=[])

    test_app = FastAPI()
    test_app.include_router(repos_module.router)
    test_app.dependency_overrides[repos_module._require_api_key] = lambda: None
    test_app.dependency_overrides[repos_module.get_db] = FakeDB

    with TestClient(test_app, raise_server_exceptions=False) as client:
        read_response = client.get("/repos/1")
        analyze_response = client.post(
            "/repos/analyze",
            json={"github_url": "https://github.com/octocat/new-repo"},
        )

    assert read_response.status_code == 200
    assert read_response.json()["summary"] == "cached"
    assert analyze_response.status_code == 503
    assert analyze_response.json()["detail"] == (
        "Rate limiter unavailable, try again shortly"
    )
    assert IPRateLimiter(1, 60, redis_client=unavailable_redis).allow(
        "192.0.2.1", fail_open=True
    )


def test_redis_lock_failure_returns_service_unavailable_for_analyze(monkeypatch):
    async def fail_lock_acquire(key):
        raise RedisError("Redis unavailable")

    async def skip_pending_recovery():
        return None

    monkeypatch.setattr(
        repos_module, "repo_lock_manager", SimpleNamespace(acquire=fail_lock_acquire)
    )
    monkeypatch.setattr(repos_module.repo_rate_limiter, "allow", lambda ip: True)
    monkeypatch.setattr(main_module, "initialize_repo_analysis_concurrency_gate", lambda: None)
    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", skip_pending_recovery)
    monkeypatch.setitem(
        main_module.app.dependency_overrides,
        repos_module._require_api_key,
        lambda: None,
    )

    with TestClient(main_module.app, raise_server_exceptions=False) as client:
        response = client.post(
            "/repos/analyze",
            json={"github_url": "https://github.com/octocat/hello-world"},
        )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Service temporarily unavailable, try again shortly"
    )


def _prepare_global_analysis_limit(monkeypatch, fake_redis, cached_repo=None):
    async def acquire_lock(key):
        return "lock-token"

    async def release_lock(key, token):
        return None

    async def acquire_slot():
        return "slot-token"

    monkeypatch.setattr(
        repos_module,
        "repo_lock_manager",
        SimpleNamespace(acquire=acquire_lock, release=release_lock),
    )
    monkeypatch.setattr(repos_module.repo_rate_limiter, "allow", lambda ip: True)
    monkeypatch.setattr(
        repos_module,
        "repo_global_analysis_rate_limiter",
        IPRateLimiter(
            max_requests=1,
            window_seconds=3600,
            redis_client=fake_redis,
            key_prefix="repo_analysis_global_test",
        ),
    )
    monkeypatch.setattr(
        repos_module.repo_analysis_ip_hour_limiter, "_redis_client", fake_redis
    )
    monkeypatch.setattr(
        repos_module.repo_analysis_force_ip_hour_limiter, "_redis_client", fake_redis
    )
    monkeypatch.setattr(
        repos_module,
        "_get_fresh_repo_analysis",
        lambda *args: cached_repo,
    )
    monkeypatch.setattr(
        repos_module.github_service,
        "get_repo_metadata",
        lambda *args: {"default_branch": "main"},
    )
    monkeypatch.setattr(repos_module, "acquire_repo_analysis_slot", acquire_slot)
    monkeypatch.setattr(
        repos_module, "_create_repo_analysis_record", lambda *args: 123
    )
    monkeypatch.setattr(
        repos_module,
        "_build_repo_analysis_with_timeout",
        lambda *args, **kwargs: None,
    )


def _analysis_request(client_host):
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/repos/analyze",
            "raw_path": b"/repos/analyze",
            "query_string": b"",
            "headers": [],
            "client": (client_host, 12345),
            "server": ("test", 80),
        }
    )


def _analyze_request(client_host, force=False):
    return asyncio.run(
        repos_module.analyze_repo(
            AnalyzeRequest(
                github_url="https://github.com/octocat/hourly-limit", force=force
            ),
            BackgroundTasks(),
            _analysis_request(client_host),
        )
    )


def test_global_analysis_hourly_limit_caps_new_analyses(monkeypatch, fake_redis):
    _prepare_global_analysis_limit(monkeypatch, fake_redis)

    response = _analyze_request("192.0.2.1")
    assert response.status == "parsing"

    with pytest.raises(HTTPException) as exc_info:
        _analyze_request("192.0.2.2")

    assert exc_info.value.status_code == 429
    assert exc_info.value.detail == "Service is busy, try again later"


def test_per_ip_hourly_analysis_limit_does_not_consume_global_quota(
    monkeypatch, fake_redis
):
    _prepare_global_analysis_limit(monkeypatch, fake_redis)
    monkeypatch.setattr(
        repos_module,
        "repo_global_analysis_rate_limiter",
        IPRateLimiter(
            max_requests=2,
            window_seconds=3600,
            redis_client=fake_redis,
            key_prefix="repo_analysis_global_test",
        ),
    )
    ip_limiter = IPRateLimiter(
        max_requests=1,
        window_seconds=3600,
        key_prefix="repo_analysis_ip_hour_test",
    )
    monkeypatch.setattr(ip_limiter, "_redis_client", fake_redis)
    monkeypatch.setattr(repos_module, "repo_analysis_ip_hour_limiter", ip_limiter)

    assert _analyze_request("192.0.2.1").status == "parsing"

    with pytest.raises(HTTPException) as exc_info:
        _analyze_request("192.0.2.1")

    assert exc_info.value.status_code == 429
    assert exc_info.value.headers["Retry-After"] == "3600"
    assert _analyze_request("192.0.2.2").status == "parsing"


def test_unknown_repository_does_not_consume_per_ip_hourly_quota(
    monkeypatch, fake_redis
):
    _prepare_global_analysis_limit(monkeypatch, fake_redis)
    ip_limiter = IPRateLimiter(
        max_requests=2,
        window_seconds=3600,
        key_prefix="repo_analysis_ip_hour_unknown_test",
    )
    monkeypatch.setattr(ip_limiter, "_redis_client", fake_redis)
    monkeypatch.setattr(repos_module, "repo_analysis_ip_hour_limiter", ip_limiter)

    def missing_repo(*args, **kwargs):
        raise RepoNotFoundError("https://github.com/octocat/unknown")

    monkeypatch.setattr(repos_module.github_service, "get_repo_metadata", missing_repo)

    with pytest.raises(RepoNotFoundError):
        _analyze_request("192.0.2.1")

    assert not any(
        key.startswith("rate_limit:repo_analysis_ip_hour_unknown_test:")
        for key in fake_redis.values
    )


def test_successful_metadata_lookup_consumes_per_ip_hourly_quota(
    monkeypatch, fake_redis
):
    _prepare_global_analysis_limit(monkeypatch, fake_redis)
    ip_limiter = IPRateLimiter(
        max_requests=2,
        window_seconds=3600,
        key_prefix="repo_analysis_ip_hour_success_test",
    )
    monkeypatch.setattr(ip_limiter, "_redis_client", fake_redis)
    monkeypatch.setattr(repos_module, "repo_analysis_ip_hour_limiter", ip_limiter)

    assert _analyze_request("192.0.2.1").status == "parsing"
    assert sum(
        value
        for key, value in fake_redis.values.items()
        if key.startswith("rate_limit:repo_analysis_ip_hour_success_test:")
    ) == 1


def test_force_analysis_hourly_limit_is_per_ip(monkeypatch, fake_redis):
    _prepare_global_analysis_limit(monkeypatch, fake_redis)
    monkeypatch.setattr(
        repos_module,
        "repo_global_analysis_rate_limiter",
        IPRateLimiter(
            max_requests=2,
            window_seconds=3600,
            redis_client=fake_redis,
            key_prefix="repo_analysis_global_test",
        ),
    )
    force_ip_limiter = IPRateLimiter(
        max_requests=1,
        window_seconds=3600,
        key_prefix="repo_analysis_force_ip_hour_test",
    )
    monkeypatch.setattr(force_ip_limiter, "_redis_client", fake_redis)
    monkeypatch.setattr(
        repos_module, "repo_analysis_force_ip_hour_limiter", force_ip_limiter
    )

    assert _analyze_request("192.0.2.1", force=True).status == "parsing"

    with pytest.raises(HTTPException) as exc_info:
        _analyze_request("192.0.2.1", force=True)

    assert exc_info.value.status_code == 429
    assert exc_info.value.headers["Retry-After"] == "3600"
    assert _analyze_request("192.0.2.2").status == "parsing"


def test_cached_analysis_does_not_consume_global_hourly_budget(
    monkeypatch, fake_redis
):
    cached_repo = {
        "id": 41,
        "repo_name": "hourly-limit",
        "owner": "octocat",
        "default_branch": "main",
        "summary": "cached",
        "total_files": 0,
        "discovered_files": 0,
        "skipped_files": 0,
        "truncated": False,
    }
    cache_result = [cached_repo]
    _prepare_global_analysis_limit(monkeypatch, fake_redis)
    monkeypatch.setattr(
        repos_module,
        "_get_fresh_repo_analysis",
        lambda *args: cache_result[0],
    )

    cached_response = _analyze_request("192.0.2.3")
    assert cached_response.status == "ready"

    cache_result[0] = None
    fresh_response = _analyze_request("192.0.2.4")
    assert fresh_response.status == "parsing"

    with pytest.raises(HTTPException) as exc_info:
        _analyze_request("192.0.2.5")
    assert exc_info.value.status_code == 429

def zremrangebyscore(self, key, min_score, max_score):
    members = self.sorted_sets.get(key, {})
    to_remove = [m for m, s in members.items() if min_score <= s <= max_score]
    for m in to_remove:
        del members[m]

def zcard(self, key):
    return len(self.sorted_sets.get(key, {}))

def zadd(self, key, mapping):
    self.sorted_sets.setdefault(key, {}).update(mapping)