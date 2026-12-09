from __future__ import annotations


class RepoNotFoundError(Exception):
    def __init__(self, repo_url: str) -> None:
        self.repo_url = repo_url

    def __str__(self) -> str:
        return f"Repository not found: {self.repo_url}"


class RepoPrivateError(Exception):
    def __init__(self, repo_url: str) -> None:
        self.repo_url = repo_url

    def __str__(self) -> str:
        return f"Repository is private or access is denied: {self.repo_url}"


class RepoParseError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message

    def __str__(self) -> str:
        return f"Invalid GitHub repository URL: {self.message}"


class GithubRateLimitError(Exception):
    def __init__(self, message: str | None = None) -> None:
        self.message = message or "GitHub rate limit reached. Please provide a GITHUB_TOKEN or wait before retrying."

    def __str__(self) -> str:
        return self.message


class GithubAccessError(Exception):
    def __str__(self) -> str:
        return "GitHub denied access to this repository"


class AIServiceError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message

    def __str__(self) -> str:
        return f"AI service failure: {self.message}"


class AIBudgetExceededError(AIServiceError):
    """Raised when a shared or per-client AI request budget is exhausted."""


class AIMalformedResponseError(AIServiceError):
    """Raised when the AI returns malformed or incomplete JSON that cannot be parsed
    or is missing required keys.
    This remains an AIServiceError for compatibility but can be type-checked
    to distinguish malformed responses from other errors.
    """
