from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import unquote

from scripts import seed_examples


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._body


class FakeSession:
    def __init__(self):
        self.posts = []
        self.repos = {}
        self.next_id = 1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        full_name = kwargs["json"]["github_url"].removeprefix(
            "https://github.com/"
        )
        repo = {
            "id": self.next_id,
            "status": "ready",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self.next_id += 1
        self.repos[full_name.lower()] = repo
        return FakeResponse(repo)

    def get(self, url, **kwargs):
        if "/repos/by-name/" in url:
            full_name = unquote(url.split("/repos/by-name/", 1)[1]).lower()
            repo = self.repos.get(full_name)
            return FakeResponse(repo or {}, status_code=200 if repo else 404)
        if url.endswith("/status"):
            return FakeResponse({"status": "ready"})
        return FakeResponse({})


def test_seed_examples_marks_each_example_featured(monkeypatch):
    session = FakeSession()
    monkeypatch.setenv("API_URL", "https://api.example.test/")
    monkeypatch.setenv("API_KEY", "seed-key")
    monkeypatch.delenv("SEED_REPOS", raising=False)
    monkeypatch.setattr(seed_examples.requests, "Session", lambda: session)

    seed_examples.main()

    assert len(session.posts) == len(seed_examples.EXAMPLES)
    assert all(
        kwargs["json"]["is_featured"] is True
        and kwargs["headers"] == {"X-API-Key": "seed-key"}
        for _, kwargs in session.posts
    )


def test_seed_examples_second_run_skips_ready_fresh_repositories(monkeypatch):
    session = FakeSession()
    monkeypatch.setenv("API_URL", "https://api.example.test")
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("SEED_REPOS", raising=False)
    monkeypatch.setattr(seed_examples.requests, "Session", lambda: session)

    seed_examples.main()
    initial_post_count = len(session.posts)
    seed_examples.main()

    assert initial_post_count == 6
    assert len(session.posts) == initial_post_count


def test_seed_examples_uses_configured_repository_list(monkeypatch):
    monkeypatch.setenv("SEED_REPOS", "owner/first, owner/second")

    assert seed_examples._configured_examples() == (
        "owner/first",
        "owner/second",
    )
