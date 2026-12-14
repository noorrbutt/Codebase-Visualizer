from __future__ import annotations

import asyncio
import secrets

import requests
from fastapi import Header, HTTPException, Request

from app.config import settings


async def verify_turnstile(request: Request) -> None:
    if settings.TURNSTILE_SECRET is None:
        return None

    token = request.headers.get("X-Turnstile-Token")
    if not token:
        raise HTTPException(
            status_code=428,
            detail="CAPTCHA verification required",
        )

    try:
        response = await asyncio.to_thread(
            requests.post,
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={"secret": settings.TURNSTILE_SECRET, "response": token},
            timeout=5,
        )
        response.raise_for_status()
        verification = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail="CAPTCHA verification is temporarily unavailable",
        ) from exc

    if not isinstance(verification, dict) or verification.get("success") is not True:
        raise HTTPException(status_code=403, detail="CAPTCHA verification failed")

    return None


def _require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    if settings.API_KEY is None:
        return None

    if not secrets.compare_digest(x_api_key or "", settings.API_KEY or ""):
        raise HTTPException(status_code=401, detail="Invalid API key")

    return None