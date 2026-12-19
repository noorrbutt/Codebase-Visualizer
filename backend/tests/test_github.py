from __future__ import annotations

import threading

import pytest
import requests

from app.exceptions import (
    GithubAccessError,
    GithubRateLimitError,
    RepoNotFoundError,
    RepoParseError,
)
from app.services.github import GithubService


class DummyResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: dict | None = None,
        text: str = "",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def test_get_repo_metadata_uses_github_api(monkeypatch):
    service = GithubService()
    calls: list[tuple[str, dict]] = []

    def fake_get(url, headers=None, timeout=None):
        calls.append((url, headers or {}))
        return DummyResponse(200, {"default_branch": "main"})

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    metadata = service.get_repo_metadata("octocat", "hello-world")

    assert metadata["default_branch"] == "main"
    assert calls[0][0].endswith("/repos/octocat/hello-world")
    assert calls[0][1]["Accept"] == "application/vnd.github+json"


def test_get_commit_sha_uses_branch_commit_endpoint(monkeypatch):
    service = GithubService()
    calls = []
    sha = "0123456789abcdef0123456789abcdef01234567"

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        return DummyResponse(200, {"sha": sha})

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    assert service.get_commit_sha("octocat", "hello-world", "release/1.0") == sha
    assert calls == [
        "https://api.github.com/repos/octocat/hello-world/commits/release%2F1.0"
    ]


def test_get_file_tree_filters_and_caps_results(monkeypatch):
    service = GithubService()
    payload = {
        "tree": [
            {"type": "blob", "path": "src/app.py", "size": 10},
            {"type": "blob", "path": "src/__init__.py", "size": 10},
            {"type": "blob", "path": "src/empty/__init__.py", "size": 0},
            {"type": "blob", "path": "src/manage.py", "size": 10},
            {"type": "blob", "path": "docs/readme.md", "size": 10},
            {"type": "blob", "path": "src/large.py", "size": 200_000},
            {"type": "blob", "path": "src/Legacy.java", "size": 10},
            {"type": "blob", "path": "config/settings.xml", "size": 10},
        ]
        + [{"type": "blob", "path": f"src/file_{index}.py", "size": 10} for index in range(350)]
    }

    monkeypatch.setattr("app.services.github.requests.get", lambda *args, **kwargs: DummyResponse(200, payload))

    files = service.get_file_tree("octocat", "hello-world", "main")

    assert files[0]["path"] == "src/__init__.py"
    assert any(item["path"] == "src/app.py" for item in files)
    assert any(item["path"] == "src/__init__.py" for item in files)
    assert all(item["path"] != "src/empty/__init__.py" for item in files)
    assert all(item["path"] != "src/manage.py" for item in files)
    assert len(files) == 300
    assert service.dropped_file_extension_counts[".java"] == 1
    assert service.dropped_file_extension_counts[".xml"] == 1


def test_get_file_tree_excludes_top_level_directories_and_ranks_before_cap(monkeypatch):
    service = GithubService()
    payload = {
        "truncated": True,
        "tree": [
            {"type": "blob", "path": "docs/doc.py", "size": 10},
            {"type": "blob", "path": "static/app.js", "size": 10},
            {"type": "blob", "path": "migrations/old.py", "size": 10},
            {"type": "blob", "path": "src/app.min.js", "size": 10},
            {"type": "blob", "path": "src/types.d.ts", "size": 10},
            {"type": "blob", "path": "src/a.py", "size": 10},
        ]
        + [
            {"type": "blob", "path": f"src/file_{index:03d}.py", "size": 10}
            for index in range(249)
        ]
        + [
            {"type": "blob", "path": f"tests/test_{index:03d}.py", "size": 10}
            for index in range(150)
        ],
    }

    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: DummyResponse(200, payload),
    )

    files = service.get_file_tree("octocat", "hello-world", "main")
    paths = [item["path"] for item in files]

    assert len(files) == 300
    assert files.discovered_files == 400
    assert files.truncated is True
    assert "src/a.py" in paths
    assert not any(path.startswith(("docs/", "static/", "migrations/")) for path in paths)
    assert not any(path.endswith((".min.js", ".d.ts")) for path in paths)
    assert paths.index("src/a.py") < paths.index("tests/test_000.py")
    assert all(path.startswith("src/") for path in paths[:250])
    assert paths[250].startswith("tests/")


def test_get_file_tree_filters_path_prefix_before_applying_cap(monkeypatch):
    service = GithubService()
    payload = {
        "tree": [
            {"type": "blob", "path": "app.py", "size": 10},
            {"type": "blob", "path": "src/z.py", "size": 10},
            {"type": "blob", "path": "src/a.py", "size": 10},
            {"type": "blob", "path": "src/nested/file.ts", "size": 10},
            {"type": "blob", "path": "src-old/other.py", "size": 10},
        ]
    }
    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: DummyResponse(200, payload),
    )
    monkeypatch.setattr("app.services.github.settings.MAX_REPO_FILES", 2)

    files = service.get_file_tree(
        "octocat", "hello-world", "main", path_prefix="src"
    )

    assert [item["path"] for item in files] == ["src/a.py", "src/z.py"]
    assert files.discovered_files == 3


def test_get_file_tree_includes_new_javascript_and_component_extensions(monkeypatch):
    service = GithubService()
    extensions = [".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"]
    payload = {
        "tree": [
            {"type": "blob", "path": f"src/Component{extension}", "size": 20}
            for extension in extensions
        ]
    }
    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: DummyResponse(200, payload),
    )

    files = service.get_file_tree("octocat", "hello-world", "main")

    assert {item["path"].rsplit(".", 1)[-1] for item in files} == {
        extension[1:] for extension in extensions
    }


def test_get_file_content_returns_raw_text(monkeypatch):
    service = GithubService()

    def fake_get(url, headers=None, timeout=None):
        return DummyResponse(200, text="print('hello')")

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    assert service.get_file_content("octocat", "hello-world", "main", "src/app.py") == "print('hello')"


def test_get_typescript_config_falls_back_to_jsconfig_when_tsconfig_is_missing(monkeypatch):
    service = GithubService()
    calls = []

    def get_file_content(owner, repo, ref, path):
        calls.append(path)
        if path == "tsconfig.json":
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError("missing", response=response)
        return '{"compilerOptions":{"baseUrl":"src"}}'

    monkeypatch.setattr(service, "get_file_content", get_file_content)

    assert service.get_typescript_config("octocat", "hello-world", "main") == (
        '{"compilerOptions":{"baseUrl":"src"}}'
    )
    assert calls == ["tsconfig.json", "jsconfig.json"]


def test_fetch_files_concurrent_returns_contents_for_all_paths(monkeypatch):
    service = GithubService()
    calls: list[tuple[str, str]] = []

    def fake_get_file_content(self, owner, repo, branch, path):
        calls.append((branch, path))
        return f"content for {path}"

    monkeypatch.setattr(GithubService, "get_file_content", fake_get_file_content)

    paths = ["src/app.py", "src/utils.py", "README.md"]
    contents, failed_paths = service.fetch_files_concurrent(
        "octocat", "hello-world", "main", paths
    )

    assert isinstance(contents, dict)
    assert len(contents) == 3
    assert contents == {
        "src/app.py": "content for src/app.py",
        "src/utils.py": "content for src/utils.py",
        "README.md": "content for README.md",
    }
    assert all(path in contents for path in paths)
    assert failed_paths == []


def test_fetch_files_concurrent_returns_failed_paths(monkeypatch):
    service = GithubService()

    def fake_get_file_content(self, owner, repo, branch, path):
        if path == "src/missing.py":
            raise requests.RequestException("connection failed")
        return "content"

    monkeypatch.setattr(GithubService, "get_file_content", fake_get_file_content)

    contents, failed_paths = service.fetch_files_concurrent(
        "octocat", "hello-world", "main", ["src/ok.py", "src/missing.py"]
    )

    assert contents == {"src/ok.py": "content"}
    assert failed_paths == ["src/missing.py"]


def test_fetch_files_concurrent_reports_progress_every_ten_files(monkeypatch):
    service = GithubService()
    progress = []

    def fake_get_file_content(self, owner, repo, branch, path):
        return "content"

    monkeypatch.setattr(GithubService, "get_file_content", fake_get_file_content)

    paths = [f"src/file_{index}.py" for index in range(23)]
    contents, failed_paths = service.fetch_files_concurrent(
        "octocat",
        "hello-world",
        "main",
        paths,
        progress_callback=lambda done, total: progress.append((done, total)),
    )

    assert len(contents) == len(paths)
    assert failed_paths == []
    assert progress == [(10, 23), (20, 23), (23, 23)]


@pytest.mark.parametrize("status_code", [403, 429])
def test_fetch_files_concurrent_raises_rate_limit_for_forbidden_responses(
    monkeypatch, status_code
):
    service = GithubService()
    response = requests.Response()
    response.status_code = status_code

    def fail_file(*args):
        raise requests.HTTPError(f"HTTP {status_code}", response=response)

    monkeypatch.setattr(service, "get_file_content", fail_file)

    with pytest.raises(GithubRateLimitError, match=f"HTTP {status_code}"):
        service.fetch_files_concurrent(
            "octocat", "hello-world", "main", ["src/app.py"]
        )


def test_fetch_files_concurrent_stops_submitting_after_cancellation(monkeypatch):
    service = GithubService()
    cancel_event = threading.Event()
    calls = []

    def fake_get_file_content(self, owner, repo, branch, path):
        calls.append(path)
        cancel_event.set()
        return "content"

    monkeypatch.setattr(GithubService, "get_file_content", fake_get_file_content)

    contents, failed_paths = service.fetch_files_concurrent(
        "octocat",
        "hello-world",
        "main",
        [f"src/file_{index}.py" for index in range(20)],
        cancel_event=cancel_event,
    )

    assert cancel_event.is_set()
    assert len(calls) <= 10
    assert len(contents) <= len(calls)
    assert failed_paths == []


def test_get_file_tree_includes_go_and_sorts_tests_last_excluding_vendor(monkeypatch):
    service = GithubService()
    payload = {
        "tree": [
            {"type": "blob", "path": "internal/graph/graph_test.go", "size": 20},
            {"type": "blob", "path": "vendor/example/dep.go", "size": 20},
            {"type": "blob", "path": "internal/graph/graph.go", "size": 20},
            {"type": "blob", "path": "cmd/main.go", "size": 20},
        ]
    }
    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: DummyResponse(200, payload),
    )

    files = service.get_file_tree("octocat", "hello-world", "main")
    paths = [item["path"] for item in files]

    assert paths == ["cmd/main.go", "internal/graph/graph.go", "internal/graph/graph_test.go"]
    assert service.dropped_file_extension_counts[".go"] == 1


def test_get_file_tree_includes_rust_and_excludes_target(monkeypatch):
    service = GithubService()
    payload = {
        "tree": [
            {"type": "blob", "path": "src/lib.rs", "size": 20},
            {"type": "blob", "path": "target/debug/build/generated.rs", "size": 20},
        ]
    }
    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: DummyResponse(200, payload),
    )

    files = service.get_file_tree("octocat", "hello-world", "main")

    assert [item["path"] for item in files] == ["src/lib.rs"]
    assert service.dropped_file_extension_counts[".rs"] == 1


def test_get_file_tree_includes_java_kotlin_and_excludes_build_outputs(monkeypatch):
    service = GithubService()
    payload = {
        "tree": [
            {"type": "blob", "path": "src/main/java/com/acme/App.java", "size": 20},
            {"type": "blob", "path": "src/main/kotlin/com/acme/App.kt", "size": 20},
            {"type": "blob", "path": "build/generated/Generated.java", "size": 20},
            {"type": "blob", "path": "out/Generated.kt", "size": 20},
        ]
    }
    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: DummyResponse(200, payload),
    )

    files = service.get_file_tree("octocat", "hello-world", "main")

    assert [item["path"] for item in files] == [
        "src/main/java/com/acme/App.java",
        "src/main/kotlin/com/acme/App.kt",
    ]
    assert service.dropped_file_extension_counts == {".java": 1, ".kt": 1}


def test_get_file_tree_accepts_branch_names_with_slashes(monkeypatch):
    service = GithubService()
    monkeypatch.setattr("app.services.github.requests.get", lambda *args, **kwargs: DummyResponse(200, {"tree": []}))

    assert service.get_file_tree("octocat", "hello-world", "release/1.0") == []


def test_get_repo_metadata_retries_transient_503_then_succeeds(monkeypatch):
    service = GithubService()
    responses = [DummyResponse(503, {"message": "Service Unavailable"}), DummyResponse(200, {"default_branch": "main"})]
    calls: list[tuple[str, dict]] = []

    def fake_get(url, headers=None, timeout=None):
        calls.append((url, headers or {}))
        return responses.pop(0)

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    metadata = service.get_repo_metadata("octocat", "hello-world")

    assert metadata["default_branch"] == "main"
    assert len(calls) == 2


def test_get_repo_metadata_fails_fast_on_404_without_retry(monkeypatch):
    service = GithubService()
    calls = 0

    def fake_get(url, headers=None, timeout=None):
        nonlocal calls
        calls += 1
        return DummyResponse(404, {"message": "Not Found"})

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    with pytest.raises(RepoNotFoundError):
        service.get_repo_metadata("octocat", "hello-world")

    assert calls == 1


def test_get_repo_metadata_raises_specific_rate_limit_message(monkeypatch):
    service = GithubService()

    def fake_get(url, headers=None, timeout=None):
        return DummyResponse(
            403,
            {"message": "API rate limit exceeded for 1.2.3.4."},
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1760000000"},
        )

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    with pytest.raises(GithubRateLimitError, match="GitHub API rate limit exceeded") as exc_info:
        service.get_repo_metadata("octocat", "hello-world")

    assert "try again after" in str(exc_info.value)


def test_get_repo_metadata_raises_secondary_rate_limit(monkeypatch):
    service = GithubService()

    def fake_get(url, headers=None, timeout=None):
        return DummyResponse(
            403,
            {"message": "You have triggered secondary rate limit"},
            headers={"Retry-After": "60"},
        )

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    with pytest.raises(GithubRateLimitError, match="secondary rate limit or abuse detection"):
        service.get_repo_metadata("octocat", "hello-world")


def test_get_repo_metadata_raises_access_denied_for_generic_403(monkeypatch):
    service = GithubService()

    def fake_get(url, headers=None, timeout=None):
        return DummyResponse(
            403,
            {"message": "Some other permission issue"},
            headers={"X-RateLimit-Remaining": "10"},
        )

    monkeypatch.setattr("app.services.github.requests.get", fake_get)

    with pytest.raises(GithubAccessError, match="GitHub denied access to this repository"):
        service.get_repo_metadata("octocat", "hello-world")


def test_get_repo_metadata_handles_html_body_for_generic_403(monkeypatch):
    service = GithubService()

    class HtmlErrorResponse(DummyResponse):
        def json(self):
            raise ValueError("Invalid JSON")

    monkeypatch.setattr(
        "app.services.github.requests.get",
        lambda *args, **kwargs: HtmlErrorResponse(
            403, headers={"X-RateLimit-Remaining": "10"}
        ),
    )

    with pytest.raises(GithubAccessError, match="GitHub denied access to this repository"):
        service.get_repo_metadata("octocat", "hello-world")


@pytest.mark.parametrize("branch", ["feature..x", "bad branch", "\n", ""])
def test_branch_validation_rejects_invalid_names(branch):
    service = GithubService()

    with pytest.raises(RepoParseError):
        service.get_file_tree("octocat", "hello-world", branch)

    with pytest.raises(RepoParseError):
        service.get_file_content("octocat", "hello-world", branch, "src/app.py")
