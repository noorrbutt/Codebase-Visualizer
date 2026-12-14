from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import app.api.dependencies as dependencies_module


def make_request(token: str | None = None) -> Request:
    headers = []
    if token is not None:
        headers.append((b"x-turnstile-token", token.encode()))
    return Request({"type": "http", "headers": headers})


def test_turnstile_verification_is_skipped_when_disabled(monkeypatch):
    monkeypatch.setattr(dependencies_module.settings, "TURNSTILE_SECRET", None)
    monkeypatch.setattr(
        dependencies_module.requests,
        "post",
        lambda *args, **kwargs: pytest.fail("siteverify should not be called"),
    )

    asyncio.run(dependencies_module.verify_turnstile(make_request()))


def test_turnstile_verification_requires_a_token(monkeypatch):
    monkeypatch.setattr(dependencies_module.settings, "TURNSTILE_SECRET", "secret")

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(dependencies_module.verify_turnstile(make_request()))

    assert exc_info.value.status_code == 428


def test_turnstile_verification_accepts_siteverify_success(monkeypatch):
    monkeypatch.setattr(dependencies_module.settings, "TURNSTILE_SECRET", "secret")
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": True}

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    monkeypatch.setattr(dependencies_module.requests, "post", fake_post)
    asyncio.run(dependencies_module.verify_turnstile(make_request("valid-token")))

    assert calls == [
        (
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            {
                "data": {"secret": "secret", "response": "valid-token"},
                "timeout": 5,
            },
        )
    ]


def test_turnstile_verification_rejects_siteverify_failure(monkeypatch):
    monkeypatch.setattr(dependencies_module.settings, "TURNSTILE_SECRET", "secret")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": False}

    monkeypatch.setattr(
        dependencies_module.requests, "post", lambda *args, **kwargs: FakeResponse()
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            dependencies_module.verify_turnstile(make_request("invalid-token"))
        )

    assert exc_info.value.status_code == 403
