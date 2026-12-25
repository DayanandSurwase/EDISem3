import subprocess
import sqlite3
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.schemas.auth import SignUpRequest
from app.schemas.projects import LocalGitProjectCreate
from app.services.auth import AuthService
from app.services.local_git import LocalGitService
from app.core.config import settings
from app.db.database import get_connection, initialize_database


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def make_repository(root: Path) -> Path:
    repo = root / "sample-repository"
    (repo / "src" / "sample_package").mkdir(parents=True)
    (repo / "tests").mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "CodeSentra Test")
    git(repo, "config", "user.email", "codesentra-test@example.invalid")
    (repo / "src" / "sample_package" / "core.py").write_text("def calculate():\n    return 1\n", encoding="utf-8")
    (repo / "tests" / "test_core.py").write_text(
        "from sample_package.core import calculate\n\n\ndef test_calculate():\n    assert calculate() == 1\n",
        encoding="utf-8",
    )
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "baseline")
    (repo / "src" / "sample_package" / "core.py").write_text(
        "def calculate():\n    return 2\n", encoding="utf-8"
    )
    (repo / "tests" / "test_core.py").write_text(
        "from sample_package.core import calculate\n\n\ndef test_calculate():\n    assert calculate() == 2\n",
        encoding="utf-8",
    )
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "change calculation")
    return repo


def test_local_git_registration_and_static_analysis(test_storage: None, tmp_path: Path) -> None:
    user = AuthService().sign_up(SignUpRequest(name="Developer", email="git@example.com", password="safe-password-123"))
    repo = make_repository(tmp_path)
    service = LocalGitService(allowed_roots=(tmp_path,))

    project = service.register(user.user.id, LocalGitProjectCreate(repositoryPath=str(repo)))
    result = service.analyze(project["id"], user.user.id)

    assert project["sourceType"] == "local_git"
    assert project["targetRef"] == "WORKTREE"
    assert result["summary"]["changedSourceFiles"] == 1
    assert result["summary"]["linesAdded"] == 2
    assert result["summary"]["linesDeleted"] == 2
    assert result["testCandidates"][0]["testId"] == "tests/test_core.py"
    assert result["testCandidates"][0]["impactType"] == "direct_import"

    status_result = service.status(project["id"], user.user.id)
    assert status_result["branch"] != "detached"
    assert status_result["headSha"] == result["headSha"]


def test_local_git_includes_untracked_files_for_worktree(test_storage: None, tmp_path: Path) -> None:
    user = AuthService().sign_up(SignUpRequest(name="Developer", email="untracked@example.com", password="safe-password-123"))
    repo = make_repository(tmp_path)
    (repo / "src" / "sample_package" / "extra.py").write_text("def extra():\n    return True\n", encoding="utf-8")
    service = LocalGitService(allowed_roots=(tmp_path,))
    project = service.register(user.user.id, LocalGitProjectCreate(repositoryPath=str(repo)))

    result = service.analyze(project["id"], user.user.id)

    extra = next(change for change in result["changedFiles"] if change["path"].endswith("extra.py"))
    assert extra["status"] == "untracked"
    assert extra["additions"] == 2


def test_local_git_rejects_paths_outside_configured_roots(test_storage: None, tmp_path: Path) -> None:
    user = AuthService().sign_up(SignUpRequest(name="Developer", email="blocked@example.com", password="safe-password-123"))
    repo = make_repository(tmp_path)
    service = LocalGitService(allowed_roots=(tmp_path / "elsewhere",))

    with pytest.raises(HTTPException) as error:
        service.register(user.user.id, LocalGitProjectCreate(repositoryPath=str(repo)))

    assert error.value.status_code == 403


def test_local_git_project_is_private_to_owner(test_storage: None, tmp_path: Path) -> None:
    auth = AuthService()
    owner = auth.sign_up(SignUpRequest(name="Owner", email="owner-git@example.com", password="safe-password-123"))
    other = auth.sign_up(SignUpRequest(name="Other", email="other-git@example.com", password="safe-password-123"))
    repo = make_repository(tmp_path)
    service = LocalGitService(allowed_roots=(tmp_path,))
    project = service.register(owner.user.id, LocalGitProjectCreate(repositoryPath=str(repo)))

    with pytest.raises(HTTPException) as error:
        service.analyze(project["id"], other.user.id)

    assert error.value.status_code == 404


def test_local_git_runs_selected_pytest_file(test_storage: None, tmp_path: Path) -> None:
    user = AuthService().sign_up(SignUpRequest(name="Developer", email="pytest-run@example.com", password="safe-password-123"))
    repo = make_repository(tmp_path)
    service = LocalGitService(allowed_roots=(tmp_path,))
    project = service.register(user.user.id, LocalGitProjectCreate(repositoryPath=str(repo)))

    result = service.run_tests(project["id"], user.user.id, ["tests/test_core.py"])

    assert result["status"] == "passed"
    assert result["returnCode"] == 0
    assert "1 passed" in result["summary"]


def test_local_git_test_runner_rejects_paths_outside_repository(test_storage: None, tmp_path: Path) -> None:
    user = AuthService().sign_up(SignUpRequest(name="Developer", email="pytest-path@example.com", password="safe-password-123"))
    repo = make_repository(tmp_path)
    service = LocalGitService(allowed_roots=(tmp_path,))
    project = service.register(user.user.id, LocalGitProjectCreate(repositoryPath=str(repo)))

    with pytest.raises(HTTPException) as error:
        service.run_tests(project["id"], user.user.id, ["../../outside/test_evil.py"])

    assert error.value.status_code == 422


def test_existing_project_database_migrates_without_losing_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database_path = tmp_path / "existing.sqlite3"
    monkeypatch.setattr(settings, "database_path", database_path)
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE users (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
              organization TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL,
              created_at TEXT NOT NULL DEFAULT '2025-01-01T00:00:00Z'
            );
            CREATE TABLE projects (
              id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), name TEXT NOT NULL,
              description TEXT, source_type TEXT NOT NULL CHECK(source_type IN ('github_oauth','github_url','local_upload')),
              repo_url TEXT, default_branch TEXT, base_ref TEXT NOT NULL, target_ref TEXT NOT NULL,
              language TEXT NOT NULL DEFAULT 'TypeScript', status TEXT NOT NULL DEFAULT 'ready',
              files_count INTEGER NOT NULL DEFAULT 0, storage_path TEXT, metadata_json TEXT NOT NULL DEFAULT '{}',
              created_at TEXT NOT NULL DEFAULT '2025-01-01T00:00:00Z', updated_at TEXT NOT NULL DEFAULT '2025-01-01T00:00:00Z'
            );
            INSERT INTO users (id,name,email,password_hash) VALUES ('user-1','Developer','migration@example.com','hash');
            INSERT INTO projects (id,user_id,name,source_type,base_ref,target_ref)
              VALUES ('project-1','user-1','existing','local_upload','base','target');
            """
        )

    initialize_database()
    with get_connection() as connection:
        existing = connection.execute("SELECT name FROM projects WHERE id='project-1'").fetchone()
        connection.execute(
            """INSERT INTO projects (id,user_id,name,source_type,base_ref,target_ref,storage_path)
               VALUES ('project-2','user-1','local repository','local_git','HEAD~1','WORKTREE','/tmp/repo')"""
        )
        local_git = connection.execute("SELECT source_type FROM projects WHERE id='project-2'").fetchone()

    assert existing["name"] == "existing"
    assert local_git["source_type"] == "local_git"
