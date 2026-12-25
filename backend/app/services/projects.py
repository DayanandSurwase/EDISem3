from typing import Any

from fastapi import HTTPException, status

from app.repositories.projects import ProjectRepository
from app.schemas.projects import ProjectCreate


class ProjectService:
    def __init__(self, projects: ProjectRepository | None = None):
        self.projects = projects or ProjectRepository()

    def list_for_user(self, user_id: str) -> list[dict[str, Any]]:
        return self.projects.list_for_user(user_id)

    def create_for_user(self, user_id: str, payload: ProjectCreate) -> dict[str, Any]:
        if payload.sourceType == "local_git":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Register local Git repositories through the local Git tracking endpoint.",
            )
        return self.projects.create(user_id, payload.model_dump())

    def delete_for_user(self, project_id: str, user_id: str) -> None:
        if not self.projects.delete_for_user(project_id, user_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
