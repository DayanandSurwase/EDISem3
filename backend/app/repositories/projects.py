import json
import sqlite3
import uuid
from typing import Any

from app.db.database import get_connection


def serialize_project(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "userId": row["user_id"],
        "name": row["name"],
        "description": row["description"],
        "sourceType": row["source_type"],
        "repoUrl": row["repo_url"],
        "defaultBranch": row["default_branch"],
        "baseRef": row["base_ref"],
        "targetRef": row["target_ref"],
        "language": row["language"],
        "status": row["status"],
        "filesCount": row["files_count"],
        "storagePath": row["storage_path"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "metadata": json.loads(row["metadata_json"] or "{}"),
    }


class ProjectRepository:
    def list_for_user(self, user_id: str) -> list[dict[str, Any]]:
        with get_connection() as connection:
            rows = connection.execute(
                "SELECT * FROM projects WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
            ).fetchall()
        return [serialize_project(row) for row in rows]

    def create(self, user_id: str, project: dict[str, Any]) -> dict[str, Any]:
        project_id = f"proj_{uuid.uuid4().hex}"
        with get_connection() as connection:
            connection.execute(
                """INSERT INTO projects (id,user_id,name,description,source_type,repo_url,default_branch,base_ref,target_ref,
                     language,status,files_count,storage_path,metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    project_id, user_id, project["name"], project["description"], project["sourceType"],
                    project["repoUrl"], project["defaultBranch"], project["baseRef"], project["targetRef"],
                    project["language"], project["status"], project["filesCount"], project["storagePath"],
                    json.dumps(project["metadata"]),
                ),
            )
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return serialize_project(row)

    def get_for_user(self, project_id: str, user_id: str) -> dict[str, Any] | None:
        with get_connection() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)
            ).fetchone()
        return serialize_project(row) if row else None

    def delete_for_user(self, project_id: str, user_id: str) -> bool:
        with get_connection() as connection:
            cursor = connection.execute(
                "DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)
            )
        return cursor.rowcount > 0
