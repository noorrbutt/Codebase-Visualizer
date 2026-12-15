from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from redis.exceptions import RedisError

import app.main as main_module
from app.config import Settings


def test_no_raise_in_production_when_api_key_missing(monkeypatch):
    async def _nop():
        return None

    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _nop)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_module.settings, "API_KEY", None)
    monkeypatch.setattr(main_module.settings, "GITHUB_TOKEN", "present")
    monkeypatch.setattr(main_module.settings, "DATABASE_URL", "postgresql://user@localhost/db")

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    asyncio.run(runner())


def test_no_raise_in_development_when_api_key_missing(monkeypatch):
    async def _nop():
        return None
    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _nop)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "development")
    monkeypatch.setattr(main_module.settings, "API_KEY", None)

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    # Should not raise
    asyncio.run(runner())


def test_requires_github_token_in_production_when_api_key_present(monkeypatch):
    async def _nop():
        return None
    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _nop)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_module.settings, "API_KEY", "present")
    monkeypatch.setattr(main_module.settings, "GITHUB_TOKEN", None)

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    with pytest.raises(RuntimeError, match="GITHUB_TOKEN must be set when APP_ENV=production"):
        asyncio.run(runner())


def test_no_raise_in_production_when_both_keys_present(monkeypatch):
    async def _nop():
        return None
    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _nop)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_module.settings, "API_KEY", "present")
    monkeypatch.setattr(main_module.settings, "GITHUB_TOKEN", "present")
    # Ensure DATABASE_URL is not sqlite for production in this test
    monkeypatch.setattr(main_module.settings, "DATABASE_URL", "postgresql://user@localhost/db")

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    # Should not raise
    asyncio.run(runner())


def test_redis_unavailable_does_not_block_development_startup(monkeypatch):
    async def _raise_redis_error():
        raise RedisError("Redis unavailable")

    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _raise_redis_error)
    monkeypatch.setattr(main_module, "initialize_repo_analysis_concurrency_gate", lambda: None)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "development")
    monkeypatch.setattr(main_module.settings, "REDIS_REQUIRED", False)

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    asyncio.run(runner())


def test_redis_unavailable_blocks_production_startup_even_when_not_required(monkeypatch):
    async def _raise_redis_error():
        raise RedisError("Redis unavailable")

    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _raise_redis_error)
    monkeypatch.setattr(main_module, "initialize_repo_analysis_concurrency_gate", lambda: None)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_module.settings, "REDIS_REQUIRED", False)
    monkeypatch.setattr(main_module.settings, "API_KEY", "present")
    monkeypatch.setattr(main_module.settings, "GITHUB_TOKEN", "present")
    monkeypatch.setattr(main_module.settings, "DATABASE_URL", "postgresql://user@localhost/db")

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    with pytest.raises(RedisError, match="Redis unavailable"):
        asyncio.run(runner())


@pytest.mark.parametrize(
    ("app_env", "redis_required", "expected"),
    [
        ("development", None, False),
        ("development", True, True),
        ("development", False, False),
        ("production", None, True),
        ("production", True, True),
        ("production", False, False),
    ],
)
def test_redis_required_default_depends_on_environment(app_env, redis_required, expected):
    settings = Settings(
        APP_ENV=app_env,
        REDIS_REQUIRED=redis_required,
        _env_file=None,
    )

    assert settings.REDIS_REQUIRED is expected


def test_production_with_optional_redis_warns_without_crashing(monkeypatch):
    async def _nop():
        return None

    warning = []
    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _nop)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_module.settings, "REDIS_REQUIRED", False)
    monkeypatch.setattr(main_module.settings, "API_KEY", "present")
    monkeypatch.setattr(main_module.settings, "GITHUB_TOKEN", "present")
    monkeypatch.setattr(main_module.settings, "DATABASE_URL", "postgresql://user@localhost/db")
    monkeypatch.setattr(main_module, "initialize_repo_analysis_concurrency_gate", lambda: None)
    monkeypatch.setattr(main_module.logger, "warning", lambda *args: warning.append(args))

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    asyncio.run(runner())

    assert any("REDIS_REQUIRED=false" in message[0] for message in warning)
