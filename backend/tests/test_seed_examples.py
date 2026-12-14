from __future__ import annotations

from backend.scripts import seed_examples


class FakeResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self._body


class FakeSession:
    def __init__(self):
        self.posts = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return FakeResponse({"id": len(self.posts)})

    def get(self, url, **kwargs):
        if url.endswith("/status"):
            return FakeResponse({"status": "ready"})
        return FakeResponse({})


def test_seed_examples_marks_each_example_featured(monkeypatch):
    session = FakeSession()
    monkeypatch.setenv("API_URL", "https://api.example.test/")
    monkeypatch.setenv("API_KEY", "seed-key")
    monkeypatch.setattr(seed_examples.requests, "Session", lambda: session)

    seed_examples.main()

    assert len(session.posts) == len(seed_examples.EXAMPLES)
    assert all(
        kwargs["json"]["is_featured"] is True
        and kwargs["headers"] == {"X-API-Key": "seed-key"}
        for _, kwargs in session.posts
    )
