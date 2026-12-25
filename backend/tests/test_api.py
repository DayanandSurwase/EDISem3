import asyncio
from tempfile import SpooledTemporaryFile

import pytest
from fastapi import HTTPException, UploadFile

from app.api.routes.archives import upload_archive
from app.core.security import get_token_subject
from app.repositories.projects import ProjectRepository
from app.schemas.auth import LoginRequest, SignUpRequest
from app.schemas.projects import ProjectRead
from app.schemas.projects import ProjectCreate
from app.services.auth import AuthService
from app.services.projects import ProjectService


def upload_file(name: str, data: bytes) -> UploadFile:
    file = SpooledTemporaryFile(max_size=1024 * 1024)
    file.write(data)
    file.seek(0)
    return UploadFile(filename=name, file=file)


def test_signup_and_login(test_storage: None) -> None:
    auth = AuthService()
    signed_up = auth.sign_up(
        SignUpRequest(name="Developer", email="dev@example.com", password="safe-password-123", organization="Team")
    )
    assert signed_up.user.email == "dev@example.com"
    assert get_token_subject(signed_up.accessToken) == signed_up.user.id

    signed_in = auth.sign_in(LoginRequest(email="DEV@example.com", password="safe-password-123"))
    assert signed_in.user.id == signed_up.user.id

    with pytest.raises(HTTPException) as error:
        auth.sign_in(LoginRequest(email="dev@example.com", password="wrong-password"))
    assert error.value.status_code == 401


def test_project_records_are_private_to_the_account(test_storage: None) -> None:
    auth = AuthService()
    owner = auth.sign_up(SignUpRequest(name="Owner", email="owner@example.com", password="safe-password-123"))
    other = auth.sign_up(SignUpRequest(name="Other", email="other@example.com", password="safe-password-123"))
    projects = ProjectService(ProjectRepository())
    payload = ProjectCreate(
        name="sample-repo", sourceType="github_url", baseRef="main", targetRef="feature", language="Python", filesCount=4
    )
    created = projects.create_for_user(owner.user.id, payload)
    response_shape = ProjectRead.model_validate(created)

    assert [item["id"] for item in projects.list_for_user(owner.user.id)] == [response_shape.id]
    assert projects.list_for_user(other.user.id) == []
    with pytest.raises(HTTPException) as error:
        projects.delete_for_user(created["id"], other.user.id)
    assert error.value.status_code == 404


def test_archive_upload_checks_type_and_stores_under_user(test_storage: None) -> None:
    auth = AuthService()
    account = auth.sign_up(SignUpRequest(name="Owner", email="owner@example.com", password="safe-password-123"))
    user = {"id": account.user.id}
    uploaded = asyncio.run(
        upload_archive(
            user=user,
            file=upload_file("source.zip", b"zip-data"),
            project_id="project-1",
            variant="baseline",
        )
    )
    assert uploaded["sizeBytes"] == len(b"zip-data")
    assert str(uploaded["path"]).startswith(f"{account.user.id}/")

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            upload_archive(
                user=user,
                file=upload_file("notes.txt", b"not an archive"),
                project_id="project-1",
                variant="baseline",
            )
        )
    assert error.value.status_code == 415


def test_ml_predict_and_risk_endpoints(test_storage: None) -> None:
    from app.api.routes.ml import (
        CandidateIn,
        CommitRiskIn,
        PredictRequest,
        RiskRequest,
        predict_commit_risk,
        predict_tests,
    )

    user = {"id": "user-1"}
    pred_res = predict_tests(
        PredictRequest(
            target="regression",
            candidates=[
                CandidateIn(
                    test_id="tests/test_signer.py::test_sign",
                    changed_files_count=2,
                    lines_added=14,
                    lines_deleted=15,
                    static_import_overlap_pct=80.0,
                )
            ],
        ),
        _user=user,
    )
    assert pred_res["label_meaning"] == "regression_failure"
    assert len(pred_res["predictions"]) == 1

    risk_res = predict_commit_risk(
        RiskRequest(
            commits=[CommitRiskIn(commit_id="c1", nfiles=4, la=120, ld=30, hunks=8, ndirs=2, nexts=2)]
        ),
        _user=user,
    )
    assert len(risk_res["predictions"]) == 1
    assert risk_res["predictions"][0]["risk_level"] in {"low", "medium", "high"}


def test_github_oauth_state_and_status(test_storage: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings
    from app.db.database import get_connection
    from app.services import github_oauth

    monkeypatch.setattr(settings, "github_client_id", "test-client-id")
    monkeypatch.setattr(settings, "github_client_secret", "test-client-secret")

    url = github_oauth.build_authorize_url("user-123")
    assert "client_id=test-client-id" in url
    assert "scope=read%3Auser+user%3Aemail+repo" in url

    auth_url = github_oauth.build_authorize_url(None)
    assert "client_id=test-client-id" in auth_url

    # Extract state from query string and verify roundtrip
    import urllib.parse

    parsed = urllib.parse.urlparse(url)
    state = urllib.parse.parse_qs(parsed.query)["state"][0]
    assert github_oauth._verify_state(state) == "connect:user-123"

    parsed_auth = urllib.parse.urlparse(auth_url)
    auth_state = urllib.parse.parse_qs(parsed_auth.query)["state"][0]
    assert github_oauth._verify_state(auth_state) == "auth"

    # Tampered state should fail
    with pytest.raises(HTTPException):
        github_oauth._verify_state(state + "tamper")

    assert github_oauth.get_github_status("user-123") == {"connected": False}

    # Insert a user + token and verify status/disconnect
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO users (id, name, email, organization, password_hash) VALUES (?, ?, ?, ?, ?)",
            ("user-123", "Tester", "t@example.com", "", "hash"),
        )
        conn.execute(
            "INSERT INTO github_tokens (user_id, github_login, access_token, scope) VALUES (?, ?, ?, ?)",
            ("user-123", "octocat", "gho_secret", "repo"),
        )
    status_res = github_oauth.get_github_status("user-123")
    assert status_res["connected"] is True
    assert status_res["login"] == "octocat"

    github_oauth.disconnect_github("user-123")
    assert github_oauth.get_github_status("user-123") == {"connected": False}
