from fastapi import APIRouter, Response, status

from app.api.dependencies import CurrentUser
from app.repositories.projects import ProjectRepository
from app.schemas.projects import ProjectCreate, ProjectRead
from app.services.projects import ProjectService


router = APIRouter()
service = ProjectService(ProjectRepository())


@router.get("", response_model=list[ProjectRead])
def list_projects(user: CurrentUser) -> list[dict]:
    return service.list_for_user(user["id"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, user: CurrentUser) -> dict:
    return service.create_for_user(user["id"], payload)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, user: CurrentUser) -> Response:
    service.delete_for_user(project_id, user["id"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
