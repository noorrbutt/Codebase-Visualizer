from __future__ import annotations

import asyncio

import pytest
from redis.exceptions import RedisError

from app.config import settings
from app.exceptions import AIServiceError
from app.services.ai import AIService
from tests.conftest import InMemoryRedis


def test_analyze_file_retries_on_json_validate(monkeypatch):
    service = AIService()

    # Provide an in-memory redis so budget checks pass
    service._redis_client = InMemoryRedis()

    # Capture create() kwargs and simulate first-call failure, second-call success
    create_calls = {"count": 0}
    captured_kwargs = []

    class FakeResponse:
        def __init__(self, text):
            class Msg:
                def __init__(self, content):
                    self.content = content

            class Choice:
                def __init__(self, msg):
                    self.message = msg

            self.choices = [Choice(Msg(text))]
            self.usage = {"tokens": 42}

    def fake_create(*args, **kwargs):
        create_calls["count"] += 1
        captured_kwargs.append(kwargs)
        if create_calls["count"] == 1:
            e = Exception("json_validate_failed")
            e.body = {"error": {"code": "json_validate_failed"}}
            raise e
        return FakeResponse('{"summary":"s","summary_detail":"d","complexity":"low","role":"utility"}')

    # Hook the fake client onto the service
    class Completions:
        create = staticmethod(fake_create)

    class Chat:
        completions = Completions()

    service.client = type("C", (), {"chat": Chat()})()

    result = asyncio.run(service.analyze_file("/tmp/file.py", "print(\"hi\")\n" * 10))

    assert create_calls["count"] == 2
    # Ensure max_tokens was set to 900 in the create kwargs
    assert captured_kwargs[0]["max_tokens"] == 900
    assert result["summary"] == "s"
    assert result["complexity"] == "low"


def test_analyze_file_normalizes_and_limits_ai_fields():
    service = AIService()

    class FakeResponse:
        def __init__(self, content):
            class Message:
                def __init__(self, value):
                    self.content = value

            class Choice:
                def __init__(self, message):
                    self.message = message

            self.choices = [Choice(Message(content))]

    class Completions:
        @staticmethod
        def create(*args, **kwargs):
            import json

            return FakeResponse(json.dumps({
                "summary": f"  {'s' * 598}. {'x' * 100}  ",
                "summary_detail": f"  {'d' * 590}. {'y' * 100}  ",
                "complexity": " HIGH ",
                "role": "API Router",
            }))

    class Chat:
        completions = Completions()

    service.client = type("C", (), {"chat": Chat()})()

    result = service._call_analyze_file("file.py", "content")

    assert result == {
        "summary": "s" * 598 + ".",
        "summary_detail": "d" * 590 + ".",
        "complexity": "high",
        "role": "api_router",
    }


def test_analyze_file_uses_safe_defaults_for_unknown_ai_categories():
    service = AIService()

    class FakeResponse:
        def __init__(self):
            class Message:
                content = '{"summary":" summary ","summary_detail":" detail ","complexity":"extreme","role":"new kind"}'

            class Choice:
                message = Message()

            self.choices = [Choice()]

    class Completions:
        @staticmethod
        def create(*args, **kwargs):
            return FakeResponse()

    class Chat:
        completions = Completions()

    service.client = type("C", (), {"chat": Chat()})()

    result = service._call_analyze_file("file.py", "content")

    assert result == {
        "summary": "summary",
        "summary_detail": "detail",
        "complexity": "medium",
        "role": "unknown",
    }


def test_generate_repo_summary_includes_optional_repository_context(monkeypatch):
    service = AIService()
    service.ensure_budget_available = lambda client_ip=None, **kwargs: None
    captured = {}

    class FakeResponse:
        def __init__(self):
            message = type(
                "Message",
                (),
                {"content": '{"summary":"A concise repository summary."}'},
            )()
            self.choices = [type("Choice", (), {"message": message})()]
            self.usage = None

    class Completions:
        @staticmethod
        def create(*args, **kwargs):
            captured.update(kwargs)
            return FakeResponse()

    class Chat:
        completions = Completions()

    service.client = type("C", (), {"chat": Chat()})()

    summary = service.generate_repo_summary(
        "owner/project",
        ["src/main.py", "src/util.py"],
        readme_excerpt="# Project README",
        manifest_excerpt="[project]\nname = 'project'",
        top_files=["src/main.py"],
    )

    prompt = captured["messages"][0]["content"]
    assert summary == "A concise repository summary."
    assert "# Project README" in prompt
    assert "[project]\nname = 'project'" in prompt
    assert "src/main.py" in prompt
    assert "src/util.py" in prompt
    assert "no longer than 80 words" in prompt
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["max_tokens"] == 900


def test_analyze_file_retries_on_malformed_json(monkeypatch):
    service = AIService()
    service._redis_client = InMemoryRedis()

    create_calls = {"count": 0}

    class FakeResponse:
        def __init__(self, text):
            class Msg:
                def __init__(self, content):
                    self.content = content

            class Choice:
                def __init__(self, msg):
                    self.message = msg

            self.choices = [Choice(Msg(text))]

    def fake_create(*args, **kwargs):
        create_calls["count"] += 1
        if create_calls["count"] == 1:
            # return truncated/invalid JSON to trigger JSONDecodeError -> AIMalformedResponseError
            return FakeResponse('{"summary": "s",')
        return FakeResponse('{"summary":"s","summary_detail":"d","complexity":"low","role":"utility"}')

    class Completions:
        create = staticmethod(fake_create)

    class Chat:
        completions = Completions()

    service.client = type("C", (), {"chat": Chat()})()

    try:
        asyncio.run(service.analyze_file("/tmp/file.py", "print(\"hi\")\n" * 10))
        assert False, "Expected AIServiceError"
    except Exception as exc:
        # Malformed model output should not be retried by default
        assert create_calls["count"] == 1
        from app.exceptions import AIServiceError

        assert isinstance(exc, AIServiceError)
        assert "invalid_json" in str(exc)


def test_analyze_file_does_not_retry_on_unrelated_exception(monkeypatch):
    service = AIService()
    service._redis_client = InMemoryRedis()

    create_calls = {"count": 0}

    def fake_create(*args, **kwargs):
        create_calls["count"] += 1
        raise ValueError("unexpected failure")

    class Completions:
        create = staticmethod(fake_create)

    class Chat:
        completions = Completions()

    service.client = type("C", (), {"chat": Chat()})()

    try:
        asyncio.run(service.analyze_file("/tmp/file.py", "print(\"hi\")\n" * 10))
        assert False, "Expected AIServiceError"
    except Exception as exc:
        # ensure we surfaced as AIServiceError and only one attempt was made
        assert create_calls["count"] == 1
        from app.exceptions import AIServiceError

        assert isinstance(exc, AIServiceError)


class UnavailableRedis:
    def register_script(self, script):
        raise RedisError("Redis unavailable")


def test_ai_budget_fails_open_when_redis_optional_in_development(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "REDIS_REQUIRED", False)
    service = AIService(redis_client=UnavailableRedis())

    service.ensure_budget_available()


def test_ai_budget_fails_closed_when_redis_unavailable_in_production(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "REDIS_REQUIRED", False)
    service = AIService(redis_client=UnavailableRedis())

    with pytest.raises(AIServiceError, match="AI budget unavailable"):
        service.ensure_budget_available()


def test_ai_budget_refund_does_not_raise_when_redis_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "REDIS_REQUIRED", True)
    service = AIService(redis_client=UnavailableRedis())

    service.refund_budget()