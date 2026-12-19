from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone

import requests

from app.config import settings

EXAMPLES = (
    "pallets/itsdangerous",
    "pallets/markupsafe",
    "sindresorhus/escape-string-regexp",
    "sindresorhus/is",
    "BurntSushi/toml",
    "dtolnay/semver",
)
POLL_INTERVAL_SECONDS = 3
MAX_WAIT_SECONDS = 180


def _configured_examples() -> tuple[str, ...]:
    configured = os.environ.get("SEED_REPOS")
    if configured is None:
        return EXAMPLES
    return tuple(
        repo.strip()
        for repo in configured.split(",")
        if repo.strip()
    )


def _get_repo(session: requests.Session, api_url: str, full_name: str, headers: dict):
    owner, repo_name = full_name.split("/", 1)
    response = session.get(
        f"{api_url}/repos/by-name/{owner}/{repo_name}",
        headers=headers,
        timeout=30,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


def _wait_for_api(session: requests.Session, api_url: str, headers: dict) -> None:
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while True:
        try:
            response = session.get(
                f"{api_url}/health",
                headers=headers,
                timeout=5,
            )
            response.raise_for_status()
            return
        except requests.RequestException:
            if time.monotonic() >= deadline:
                raise
            time.sleep(POLL_INTERVAL_SECONDS)


def _is_ready_and_fresh(repo: dict) -> bool:
    updated_at_value = repo.get("updated_at")
    if repo.get("status") != "ready" or not isinstance(updated_at_value, str):
        return False
    try:
        updated_at = datetime.fromisoformat(
            updated_at_value.replace("Z", "+00:00")
        )
    except (TypeError, ValueError):
        return False
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    age_seconds = (datetime.now(timezone.utc) - updated_at).total_seconds()
    return age_seconds < settings.REPO_CACHE_TTL_SECONDS


def _wait_for_ready(
    session: requests.Session, api_url: str, full_name: str, repo_id: int, headers: dict
) -> None:
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while True:
        status_response = session.get(
            f"{api_url}/repos/{repo_id}/status",
            headers=headers,
            timeout=30,
        )
        status_response.raise_for_status()
        status = status_response.json()
        if status["status"] == "ready":
            return
        if status["status"] == "failed":
            raise RuntimeError(
                f"Analysis failed for {full_name}: {status.get('error') or 'Unknown error'}"
            )
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting for {full_name} to finish.")
        time.sleep(POLL_INTERVAL_SECONDS)


def main() -> None:
    api_url = os.environ.get("API_URL", "").strip().rstrip("/")
    if not api_url:
        raise SystemExit("Set API_URL to the backend base URL.")

    headers = {}
    api_key = os.environ.get("API_KEY", "").strip()
    if api_key:
        headers["X-API-Key"] = api_key

    with requests.Session() as session:
        _wait_for_api(session, api_url, headers)
        for full_name in _configured_examples():
            existing_repo = _get_repo(session, api_url, full_name, headers)
            if existing_repo and _is_ready_and_fresh(existing_repo):
                print(f"{full_name}: ready and fresh; skipping")
                continue

            response = session.post(
                f"{api_url}/repos/analyze",
                json={
                    "github_url": f"https://github.com/{full_name}",
                    "is_featured": bool(api_key),
                },
                headers=headers,
                timeout=30,
            )
            if response.status_code == 409:
                existing_repo = _get_repo(session, api_url, full_name, headers)
                if existing_repo is None:
                    response.raise_for_status()
                    raise RuntimeError(
                        f"Analysis for {full_name} is already running but could not be loaded."
                    )
                repo = existing_repo
            else:
                response.raise_for_status()
                repo = response.json()
            repo_id = repo["id"]
            if repo.get("status") != "ready":
                _wait_for_ready(session, api_url, full_name, repo_id, headers)
            print(f"{full_name}: ready (repo id {repo_id})")


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as exc:
        print(f"Seed request failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
