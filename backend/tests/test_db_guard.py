from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine

import app.main as main_module


def test_production_sqlite_is_rejected(monkeypatch):
    async def _nop():
        return None

    monkeypatch.setattr(main_module, "resume_pending_repo_analyses", _nop)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_module.settings, "API_KEY", "present")
    monkeypatch.setattr(main_module.settings, "GITHUB_TOKEN", "present")
    monkeypatch.setattr(main_module.settings, "DATABASE_URL", "sqlite:///backend/codebase_visualizer.db")

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    with pytest.raises(RuntimeError, match="Postgres required in production, sqlite is dev-only"):
        asyncio.run(runner())


def test_empty_database_is_rejected_with_migration_instructions(tmp_path, monkeypatch):
    empty_engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setattr(main_module, "engine", empty_engine)
    monkeypatch.setattr(main_module.settings, "APP_ENV", "development")

    async def runner():
        async with main_module.lifespan(FastAPI()):
            pass

    message = "Database not migrated: run `alembic upgrade head` in backend/"
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(runner())

    assert str(exc_info.value) == message
