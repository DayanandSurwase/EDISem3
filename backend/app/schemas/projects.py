from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


ProjectSource = Literal["github_oauth", "github_url", "local_upload", "local_git"]
ProjectStatus = Literal["pending", "uploading", "parsing", "ready", "analyzed", "failed"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    sourceType: ProjectSource
    repoUrl: str | None = None
    defaultBranch: str | None = None
    baseRef: str = Field(min_length=1, max_length=255)
    targetRef: str = Field(min_length=1, max_length=255)
    language: str = Field(default="TypeScript", max_length=80)
    status: ProjectStatus = "ready"
    filesCount: int = Field(default=0, ge=0)
    storagePath: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Project name cannot be blank.")
        return normalized


class ProjectRead(BaseModel):
    id: str
    userId: str
    name: str
    description: str | None = None
    sourceType: ProjectSource
    repoUrl: str | None = None
    defaultBranch: str | None = None
    baseRef: str
    targetRef: str
    language: str
    status: ProjectStatus
    filesCount: int
    storagePath: str | None = None
    createdAt: datetime
    updatedAt: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class LocalGitProjectCreate(BaseModel):
    repositoryPath: str = Field(min_length=1, max_length=4096)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    baseRef: str | None = Field(default=None, max_length=255)
    targetRef: str = Field(default="WORKTREE", min_length=1, max_length=255)


class LocalGitAnalysisRequest(BaseModel):
    baseRef: str | None = Field(default=None, min_length=1, max_length=255)
    targetRef: str | None = Field(default=None, min_length=1, max_length=255)


class LocalGitTestRunRequest(BaseModel):
    testPaths: list[str] = Field(min_length=1, max_length=50)
