from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, HttpUrl, field_serializer


def _serialize_utc_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat().replace("+00:00", "Z")


class AnalyzeRequest(BaseModel):
    github_url: HttpUrl
    force: bool = False
    is_featured: bool = False



class FileEdge(BaseModel):
    source: str
    target: str
    model_config = ConfigDict(from_attributes=True)


class FileNodeOut(BaseModel):
    id: int
    path: str
    language: str | None
    line_count: int
    import_count: int
    ai_summary: str | None
    ai_summary_detail: str | None
    ai_complexity: str | None
    ai_role: str | None
    complexity: str
    role: str

    model_config = ConfigDict(from_attributes=True)


class MetricNode(BaseModel):
    path: str
    count: int


class GraphMetrics(BaseModel):
    partial: bool = False
    cycle_count: int
    cycles: list[list[str]]
    top_fan_in: list[MetricNode]
    top_fan_out: list[MetricNode]
    orphan_count: int
    orphans: list[str]


class AnalyzeResponse(BaseModel):
    id: int
    repo_name: str
    owner: str
    default_branch: str
    ref: str | None = None
    path: str | None = None
    commit_sha: str | None = None
    updated_at: datetime | None = None
    status: str
    refresh_status: str | None = None
    refresh_error: str | None = None
    summary: str | None
    total_files: int
    nodes: list[FileNodeOut]
    edges: list[FileEdge]
    metrics: GraphMetrics | None = None
    discovered_files: int | None = None
    skipped_files: int | None = None
    truncated: bool = False

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("updated_at", when_used="json")
    def serialize_updated_at(self, value: datetime | None) -> str | None:
        return _serialize_utc_datetime(value) if value is not None else None


class RepoListItem(BaseModel):
    id: int
    repo_name: str
    owner: str
    github_url: str
    status: str
    total_files: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("created_at", when_used="json")
    def serialize_created_at(self, value: datetime) -> str:
        return _serialize_utc_datetime(value)
