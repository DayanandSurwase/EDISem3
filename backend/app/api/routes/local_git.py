from typing import Any

from fastapi import APIRouter, status

from app.api.dependencies import CurrentUser
from app.schemas.projects import LocalGitAnalysisRequest, LocalGitProjectCreate, LocalGitTestRunRequest, ProjectRead
from app.services.local_git import LocalGitService


router = APIRouter()
service = LocalGitService()


@router.post("/local-git", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def register_local_repository(payload: LocalGitProjectCreate, user: CurrentUser) -> dict[str, Any]:
    return service.register(user["id"], payload)


@router.get("/{project_id}/local-git/status")
def get_local_repository_status(project_id: str, user: CurrentUser) -> dict[str, Any]:
    return service.status(project_id, user["id"])


@router.post("/{project_id}/local-git/analyze")
def analyze_local_repository(
    project_id: str,
    payload: LocalGitAnalysisRequest,
    user: CurrentUser,
) -> dict[str, Any]:
    return service.analyze(project_id, user["id"], payload.baseRef, payload.targetRef)


@router.post("/{project_id}/local-git/tests")
def run_local_repository_tests(
    project_id: str,
    payload: LocalGitTestRunRequest,
    user: CurrentUser,
) -> dict[str, Any]:
    return service.run_tests(project_id, user["id"], payload.testPaths)
