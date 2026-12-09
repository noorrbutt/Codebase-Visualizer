from unittest.mock import patch

import pytest
import requests

from app.exceptions import RepoNotFoundError, RepoParseError
from app.services.github import GithubService


def test_get_file_content_encodes_path_and_fetches():
    svc = GithubService()
    owner = "owner"
    repo = "repo"
    branch = "main"
    # path contains a space and a '#', both must be percent-encoded
    path = "dir/file name#section.py"

    called_urls = []

    def fake_get(url, headers=None, timeout=None):
        called_urls.append(url)
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b"file-content"
        return resp

    with patch("app.services.github.requests.get", new=fake_get):
        content = svc.get_file_content(owner, repo, branch, path)

    assert content == "file-content"
    assert called_urls, "requests.get was not called"
    # ensure path is percent-encoded in the called URL
    assert "%20" in called_urls[0]
    assert "%23" in called_urls[0]


def test_rejects_dotdot_segment():
    svc = GithubService()

    with pytest.raises(RepoParseError, match=r"path.*\.\."):
        svc.get_file_content("owner", "repo", "main", "src/../lib/util.py")


def test_rejects_leading_slash():
    svc = GithubService()

    with pytest.raises(RepoParseError, match=r"path.*start with '/'|path.*leading slash"):
        svc.get_file_content("owner", "repo", "main", "/absolute/path.py")


def test_rejects_empty_path():
    svc = GithubService()

    with pytest.raises(RepoParseError, match=r"path.*empty"):
        svc.get_file_content("owner", "repo", "main", "")


def test_accepts_normal_nested_path():
    svc = GithubService()
    owner = "owner"
    repo = "repo"
    branch = "main"
    path = "src/app/views/user_profile.py"

    called_urls = []

    def fake_get(url, headers=None, timeout=None):
        called_urls.append(url)
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b"nested-content"
        return resp

    with patch("app.services.github.requests.get", new=fake_get):
        content = svc.get_file_content(owner, repo, branch, path)

    assert content == "nested-content"
    assert called_urls
    assert "src/app/views/user_profile.py" in called_urls[0]


def test_commit_sha_is_accepted_for_tree_and_raw_file_urls():
    svc = GithubService()
    sha = "0123456789abcdef0123456789abcdef01234567"
    called_urls = []

    def fake_get(url, headers=None, timeout=None):
        called_urls.append(url)
        resp = requests.Response()
        resp.status_code = 200
        if "/git/trees/" in url:
            resp._content = b'{"tree":[]}'
        else:
            resp._content = b"file-content"
        return resp

    with patch("app.services.github.requests.get", new=fake_get):
        assert svc.get_file_tree("owner", "repo", sha) == []
        assert svc.get_file_content("owner", "repo", sha, "src/app.py") == "file-content"

    assert called_urls[0] == (
        f"https://api.github.com/repos/owner/repo/git/trees/{sha}?recursive=1"
    )
    assert called_urls[1] == (
        f"https://raw.githubusercontent.com/owner/repo/{sha}/src/app.py"
    )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/Owner/Repo", ("Owner", "Repo", None, None)),
        ("https://github.com/Owner/Repo.git", ("Owner", "Repo", None, None)),
        ("https://github.com/Owner/Repo/tree/main", ("Owner", "Repo", "main", None)),
        (
            "https://github.com/Owner/Repo/tree/main/src/components",
            ("Owner", "Repo", "main", "src/components"),
        ),
        (
            "https://github.com/Owner/Repo/tree/release%2F1.0/src%20files",
            ("Owner", "Repo", "release/1.0", "src files"),
        ),
        ("https://www.github.com/Owner/Repo", ("Owner", "Repo", None, None)),
        (
            "https://github.com/Owner/Repo/?tab=readme",
            ("Owner", "Repo", None, None),
        ),
    ],
)
def test_parse_repo_url_accepts_repository_url_variants(url, expected):
    svc = GithubService()

    assert svc.parse_repo_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/../user",
        "https://github.com/./user",
        "https://github.com/%2e%2e/user",
        "https://github.com/.hidden/repo",
        "https://github.com/a/..",
        "https://github.com/owner/repo/tree",
        "",
    ],
)
def test_parse_repo_url_rejects_dot_segments_and_empty_url(url):
    with pytest.raises(RepoParseError):
        GithubService().parse_repo_url(url)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/pallets/flask", ("pallets", "flask", None, None)),
        (
            "https://github.com/octocat/Hello-World.git",
            ("octocat", "Hello-World", None, None),
        ),
    ],
)
def test_parse_repo_url_accepts_valid_github_names(url, expected):
    assert GithubService().parse_repo_url(url) == expected


def test_resolve_ref_treats_leading_path_segments_as_branch_name(monkeypatch):
    service = GithubService()
    checked_refs = []

    def fake_get_commit_sha(owner, repo, branch):
        checked_refs.append(branch)
        if branch != "feature/login":
            raise RepoNotFoundError(f"https://github.com/{owner}/{repo}")
        return "a" * 40

    monkeypatch.setattr(service, "get_commit_sha", fake_get_commit_sha)

    assert service.resolve_ref("owner", "repo", "feature", "login/src") == (
        "feature/login",
        "src",
    )
    assert checked_refs == ["feature", "feature/login"]


def test_resolve_ref_raises_when_no_candidate_exists(monkeypatch):
    service = GithubService()
    checked_refs = []

    def fake_get_commit_sha(owner, repo, branch):
        checked_refs.append(branch)
        raise RepoNotFoundError(f"https://github.com/{owner}/{repo}")

    monkeypatch.setattr(service, "get_commit_sha", fake_get_commit_sha)

    with pytest.raises(RepoNotFoundError):
        service.resolve_ref("owner", "repo", "feature", "login/src")

    assert checked_refs == ["feature", "feature/login", "feature/login/src"]


def test_resolve_ref_checks_at_most_four_candidates(monkeypatch):
    service = GithubService()
    checked_refs = []

    def fake_get_commit_sha(owner, repo, branch):
        checked_refs.append(branch)
        raise RepoNotFoundError(f"https://github.com/{owner}/{repo}")

    monkeypatch.setattr(service, "get_commit_sha", fake_get_commit_sha)

    with pytest.raises(RepoNotFoundError):
        service.resolve_ref("owner", "repo", "feature", "a/b/c/d/e")

    assert checked_refs == ["feature", "feature/a", "feature/a/b", "feature/a/b/c"]


def test_resolve_ref_continues_after_unprocessable_ref_response(monkeypatch):
    service = GithubService()
    responses = []
    for status_code in (422, 200):
        response = requests.Response()
        response.status_code = status_code
        response._content = b'{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}'
        responses.append(response)
    checked_urls = []

    def fake_request_with_retry(url):
        checked_urls.append(url)
        return responses.pop(0)

    monkeypatch.setattr(service, "_request_with_retry", fake_request_with_retry)

    assert service.resolve_ref("owner", "repo", "feature", "login/src") == (
        "feature/login",
        "src",
    )
    assert len(checked_urls) == 2
    assert checked_urls[0].endswith("/commits/feature")
    assert checked_urls[1].endswith("/commits/feature%2Flogin")


def test_resolve_ref_raises_not_found_after_four_unprocessable_responses(monkeypatch):
    service = GithubService()
    checked_urls = []

    def fake_request_with_retry(url):
        checked_urls.append(url)
        response = requests.Response()
        response.status_code = 422
        response._content = b'{"message":"Invalid ref"}'
        return response

    monkeypatch.setattr(service, "_request_with_retry", fake_request_with_retry)

    with pytest.raises(RepoNotFoundError):
        service.resolve_ref("owner", "repo", "feature", "a/b/c/d/e")

    assert len(checked_urls) == 4


def test_resolve_ref_propagates_server_error(monkeypatch):
    service = GithubService()

    def fake_request_with_retry(url):
        response = requests.Response()
        response.status_code = 500
        response._content = b"Internal Server Error"
        return response

    monkeypatch.setattr(service, "_request_with_retry", fake_request_with_retry)

    with pytest.raises(requests.HTTPError):
        service.resolve_ref("owner", "repo", "feature", "login/src")
