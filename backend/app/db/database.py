import sqlite3

from app.core.config import settings


def get_connection() -> sqlite3.Connection:
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(settings.database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database() -> None:
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              email TEXT NOT NULL UNIQUE COLLATE NOCASE,
              organization TEXT NOT NULL DEFAULT '',
              password_hash TEXT NOT NULL,
              created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            );
            CREATE TABLE IF NOT EXISTS projects (
              id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              name TEXT NOT NULL,
              description TEXT,
              source_type TEXT NOT NULL CHECK(source_type IN ('github_oauth','github_url','local_upload','local_git')),
              repo_url TEXT,
              default_branch TEXT,
              base_ref TEXT NOT NULL,
              target_ref TEXT NOT NULL,
              language TEXT NOT NULL DEFAULT 'TypeScript',
              status TEXT NOT NULL DEFAULT 'ready',
              files_count INTEGER NOT NULL DEFAULT 0,
              storage_path TEXT,
              metadata_json TEXT NOT NULL DEFAULT '{}',
              created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
              updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            );
            CREATE INDEX IF NOT EXISTS projects_user_created ON projects(user_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS github_tokens (
              user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
              github_login TEXT NOT NULL,
              github_avatar_url TEXT NOT NULL DEFAULT '',
              access_token TEXT NOT NULL,
              scope TEXT NOT NULL DEFAULT '',
              updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            );
            """
        )
        _migrate_project_source_types(connection)


def _migrate_project_source_types(connection: sqlite3.Connection) -> None:
    """Rebuild the projects table once to allow locally tracked Git repositories."""
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='projects'"
    ).fetchone()
    if not row or "'local_git'" in (row["sql"] or ""):
        return

    connection.executescript(
        """
        CREATE TABLE projects_migrated (
          id TEXT PRIMARY KEY,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          name TEXT NOT NULL,
          description TEXT,
          source_type TEXT NOT NULL CHECK(source_type IN ('github_oauth','github_url','local_upload','local_git')),
          repo_url TEXT,
          default_branch TEXT,
          base_ref TEXT NOT NULL,
          target_ref TEXT NOT NULL,
          language TEXT NOT NULL DEFAULT 'TypeScript',
          status TEXT NOT NULL DEFAULT 'ready',
          files_count INTEGER NOT NULL DEFAULT 0,
          storage_path TEXT,
          metadata_json TEXT NOT NULL DEFAULT '{}',
          created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
          updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        INSERT INTO projects_migrated
          (id,user_id,name,description,source_type,repo_url,default_branch,base_ref,target_ref,
           language,status,files_count,storage_path,metadata_json,created_at,updated_at)
        SELECT id,user_id,name,description,source_type,repo_url,default_branch,base_ref,target_ref,
               language,status,files_count,storage_path,metadata_json,created_at,updated_at
        FROM projects;
        DROP TABLE projects;
        ALTER TABLE projects_migrated RENAME TO projects;
        CREATE INDEX IF NOT EXISTS projects_user_created ON projects(user_id, created_at DESC);
        """
    )
