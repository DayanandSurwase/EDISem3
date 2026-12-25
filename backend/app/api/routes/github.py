"""GitHub OAuth 2.0 and repository analysis API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.dependencies import CurrentUser
from app.services import github_oauth

auth_github_router = APIRouter()
github_router = APIRouter()


class GitHubAnalyzeRequest(BaseModel):
    owner: str = Field(..., min_length=1, max_length=100)
    repo: str = Field(..., min_length=1, max_length=100)
    baseRef: str = Field(..., min_length=1, max_length=200)
    targetRef: str = Field(..., min_length=1, max_length=200)


@auth_github_router.get("/signup")
def github_signup_or_login() -> dict[str, str]:
    """Public endpoint: return GitHub OAuth URL to sign up or sign in with GitHub."""
    return {"authorizeUrl": github_oauth.build_authorize_url(user_id=None)}


@auth_github_router.get("/login")
def github_login(user: CurrentUser) -> dict[str, str]:
    """Return the GitHub OAuth authorization URL for the signed-in user."""
    return {"authorizeUrl": github_oauth.build_authorize_url(user["id"])}


@auth_github_router.get("/callback")
def github_callback(
    code: str = Query(..., min_length=1),
    state: str = Query(..., min_length=1),
) -> RedirectResponse:
    """Handle GitHub OAuth redirect, store token, and redirect back to frontend."""
    _, redirect_url = github_oauth.handle_oauth_callback(code, state)
    return RedirectResponse(url=redirect_url, status_code=302)


@github_router.get("/status")
def github_status(user: CurrentUser) -> dict[str, Any]:
    return github_oauth.get_github_status(user["id"])


@github_router.delete("/disconnect")
def github_disconnect(user: CurrentUser) -> dict[str, bool]:
    github_oauth.disconnect_github(user["id"])
    return {"disconnected": True}


@github_router.get("/repos")
def list_github_repos(user: CurrentUser) -> list[dict[str, Any]]:
    return github_oauth.list_user_repos(user["id"])


@github_router.get("/repos/{owner}/{repo}/branches")
def list_github_branches(owner: str, repo: str, user: CurrentUser) -> list[dict[str, Any]]:
    return github_oauth.list_repo_branches(user["id"], owner, repo)


@github_router.post("/analyze")
def analyze_github_repository(
    payload: GitHubAnalyzeRequest,
    user: CurrentUser,
) -> dict[str, Any]:
    return github_oauth.analyze_github_repo(
        user_id=user["id"],
        owner=payload.owner,
        repo=payload.repo,
        base_ref=payload.baseRef,
        target_ref=payload.targetRef,
    )
