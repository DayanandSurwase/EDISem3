from typing import Any

from app.db.database import get_connection


class UserRepository:
    def create(self, user: dict[str, str]) -> None:
        with get_connection() as connection:
            connection.execute(
                "INSERT INTO users (id,name,email,organization,password_hash) VALUES (:id,:name,:email,:organization,:password_hash)",
                user,
            )

    def get_by_email(self, email: str) -> dict[str, Any] | None:
        with get_connection() as connection:
            row = connection.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone()
        return dict(row) if row else None
