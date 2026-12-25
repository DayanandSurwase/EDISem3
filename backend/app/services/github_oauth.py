"""GitHub OAuth 2.0 flow and direct GitHub repository analysis using trained ML models."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status

from app.core.config import settings
from app.core.security import create_access_token
from app.db.database import get_connection
from app.services.local_git import _changed_files, _test_candidates

_ML_ROOT = Path(__file__).resolve().parents[3] / "ml"
if str(_ML_ROOT) not in sys.path:
    sys.path.insert(0, str(_ML_ROOT))

from codesentra_ml.defect_risk import predict_defect_risk  # noqa: E402
from codesentra_ml.predict import predict as ml_predict  # noqa: E402


GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API_URL = "https://api.github.com"
_OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_STATE_TTL_SECONDS = 600


def _sign_state(subject: str) -> str:
    ts = str(int(time.time()))
    payload = f"{subject}|{ts}"
    sig = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}|{sig}"


def _verify_state(state: str) -> str:
    parts = state.split("|", 2)
    if len(parts) != 3:
        raise HTTPException(status_code=400, detail="Invalid OAuth state parameter.")
    subject, ts_str, sig = parts
    expected = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        f"{subject}|{ts_str}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=400, detail="OAuth state signature mismatch.")
    try:
        age = int(time.time()) - int(ts_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid OAuth state timestamp.") from exc
    if age < 0 or age > _STATE_TTL_SECONDS:
        raise HTTPException(status_code=400, detail="OAuth session expired. Please try connecting again.")
    return subject


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    form_data: dict[str, str] | None = None,
) -> Any:
    headers = {
        "Accept": "application/json",
        "User-Agent": "CodeSentra-AI",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if form_data is not None:
        data = urllib.parse.urlencode(form_data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        try:
            detail = json.loads(body).get("message") or body
        except json.JSONDecodeError:
            detail = body or str(exc)
        raise HTTPException(status_code=exc.code, detail=f"GitHub API error: {detail}") from exc
    except urllib.error.URLError as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach GitHub: {exc.reason}") from exc


def build_authorize_url(user_id: str | None = None) -> str:
    if not settings.github_client_id or not settings.github_client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured on the server (missing GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET).",
        )
    subject = f"connect:{user_id}" if user_id else "auth"
    params = urllib.parse.urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": settings.github_redirect_uri,
            "scope": settings.github_scopes,
            "state": _sign_state(subject),
        }
    )
    return f"{GITHUB_AUTHORIZE_URL}?{params}"


def _resolve_github_email(access_token: str, gh_user: dict[str, Any], login: str) -> str:
    email = gh_user.get("email")
    if isinstance(email, str) and "@" in email:
        return email.strip().lower()
    try:
        emails = _http_json(f"{GITHUB_API_URL}/user/emails", token=access_token)
        if isinstance(emails, list):
            for item in emails:
                if item.get("primary") and item.get("verified") and item.get("email"):
                    return str(item["email"]).strip().lower()
            for item in emails:
                if item.get("verified") and item.get("email"):
                    return str(item["email"]).strip().lower()
    except HTTPException:
        pass
    return f"{login.lower()}@users.noreply.github.com"


def handle_oauth_callback(code: str, state: str) -> tuple[str, str]:
    """Exchange OAuth code for token, create/link user if auth mode, return (github_login, redirect_url)."""
    subject = _verify_state(state)
    token_resp = _http_json(
        GITHUB_TOKEN_URL,
        method="POST",
        form_data={
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret,
            "code": code,
            "redirect_uri": settings.github_redirect_uri,
        },
    )
    access_token = token_resp.get("access_token")
    if not access_token:
        err = token_resp.get("error_description") or token_resp.get("error") or "No access token returned."
        raise HTTPException(status_code=400, detail=f"GitHub OAuth failed: {err}")

    scope = token_resp.get("scope", settings.github_scopes)
    gh_user = _http_json(f"{GITHUB_API_URL}/user", token=access_token)
    login = str(gh_user.get("login", "github-user"))
    avatar_url = str(gh_user.get("avatar_url", ""))

    auth_jwt: str | None = None
    if subject == "auth":
        email = _resolve_github_email(access_token, gh_user, login)
        display_name = str(gh_user.get("name") or login)
        org = str(gh_user.get("company") or "GitHub")
        with get_connection() as connection:
            existing = connection.execute(
                "SELECT id FROM users WHERE email = ?", (email,)
            ).fetchone()
            if existing:
                user_id = str(existing["id"])
            else:
                user_id = str(uuid.uuid4())
                connection.execute(
                    "INSERT INTO users (id, name, email, organization, password_hash) VALUES (?, ?, ?, ?, ?)",
                    (user_id, display_name, email, org, f"github-oauth:{secrets.token_hex(16)}"),
                )
        auth_jwt = create_access_token(user_id)
    elif subject.startswith("connect:"):
        user_id = subject.split(":", 1)[1]
    else:
        user_id = subject

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO github_tokens (user_id, github_login, github_avatar_url, access_token, scope)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
              github_login = excluded.github_login,
              github_avatar_url = excluded.github_avatar_url,
              access_token = excluded.access_token,
              scope = excluded.scope,
              updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
            """,
            (user_id, login, avatar_url, access_token, scope),
        )

    base = f"{settings.frontend_url.rstrip('/')}/?github_connected=1&github_login={urllib.parse.quote(login)}"
    if auth_jwt:
        redirect = f"{base}#github_auth={urllib.parse.quote(auth_jwt)}"
    else:
        redirect = base
    return login, redirect


def get_github_status(user_id: str) -> dict[str, Any]:
    with get_connection() as connection:
        row = connection.execute(
            "SELECT github_login, github_avatar_url, scope, updated_at FROM github_tokens WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return {"connected": False}
    return {
        "connected": True,
        "login": row["github_login"],
        "avatarUrl": row["github_avatar_url"],
        "scope": row["scope"],
        "updatedAt": row["updated_at"],
    }


def disconnect_github(user_id: str) -> None:
    with get_connection() as connection:
        connection.execute("DELETE FROM github_tokens WHERE user_id = ?", (user_id,))


def _get_user_token(user_id: str) -> str | None:
    with get_connection() as connection:
        row = connection.execute(
            "SELECT access_token FROM github_tokens WHERE user_id = ?", (user_id,)
        ).fetchone()
    return str(row["access_token"]) if row else None


def list_user_repos(user_id: str) -> list[dict[str, Any]]:
    token = _get_user_token(user_id)
    if not token:
        raise HTTPException(status_code=401, detail="Connect your GitHub account first.")
    repos = _http_json(
        f"{GITHUB_API_URL}/user/repos?sort=updated&per_page=100&affiliation=owner,collaborator,organization_member",
        token=token,
    )
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "fullName": r["full_name"],
            "owner": {
                "login": r["owner"]["login"],
                "avatarUrl": r["owner"].get("avatar_url"),
                "htmlUrl": r["owner"].get("html_url", ""),
            },
            "description": r.get("description"),
            "private": bool(r.get("private")),
            "htmlUrl": r["html_url"],
            "defaultBranch": r.get("default_branch") or "main",
            "language": r.get("language"),
            "stargazersCount": r.get("stargazers_count", 0),
            "forksCount": r.get("forks_count", 0),
            "updatedAt": r.get("updated_at"),
            "sizeKb": r.get("size", 0),
            "openIssuesCount": r.get("open_issues_count", 0),
        }
        for r in repos
    ]


def list_repo_branches(user_id: str, owner: str, repo: str) -> list[dict[str, Any]]:
    if not _OWNER_REPO_RE.match(owner) or not _OWNER_REPO_RE.match(repo):
        raise HTTPException(status_code=422, detail="Invalid repository owner or name.")
    token = _get_user_token(user_id)
    branches = _http_json(
        f"{GITHUB_API_URL}/repos/{owner}/{repo}/branches?per_page=100",
        token=token,
    )
    return [
        {
            "name": b["name"],
            "commitSha": b["commit"]["sha"],
            "protected": bool(b.get("protected", False)),
        }
        for b in branches
    ]


def _run_git(args: list[str], cwd: Path | None = None, token: str | None = None, timeout: int = 120) -> str:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    cmd = ["git"]
    if token:
        # Pass token via Authorization header in git config without writing it to disk
        import base64

        basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
        cmd.extend(["-c", f"http.extraheader=AUTHORIZATION: basic {basic}"])
    cmd.extend(args)
    try:
        res = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(status_code=504, detail=f"Git operation timed out or failed: {exc}") from exc
    if res.returncode:
        detail = res.stderr.strip().splitlines()
        raise HTTPException(
            status_code=422,
            detail=detail[-1] if detail else "Git operation failed on the repository.",
        )
    return res.stdout


def analyze_github_repo(
    user_id: str,
    owner: str,
    repo: str,
    base_ref: str,
    target_ref: str,
) -> dict[str, Any]:
    """Clone/fetch the GitHub repo, diff refs, discover tests, and score with trained ML models."""
    if not _OWNER_REPO_RE.match(owner) or not _OWNER_REPO_RE.match(repo):
        raise HTTPException(status_code=422, detail="Invalid repository owner or name.")

    token = _get_user_token(user_id)
    clone_url = f"https://github.com/{owner}/{repo}.git"
    dest_dir = settings.github_repos_dir / user_id / f"{owner}__{repo}"
    dest_dir.parent.mkdir(parents=True, exist_ok=True)

    # Fresh shallow clone (depth 30) so branch comparisons & HEAD~1 work cleanly
    if dest_dir.exists():
        shutil.rmtree(dest_dir, ignore_errors=True)
    _run_git(["clone", "--depth", "30", "--no-single-branch", clone_url, str(dest_dir)], token=token)

    def _resolve_ref(ref: str) -> str:
        for candidate in (f"origin/{ref}", ref):
            chk = subprocess.run(
                ["git", "-C", str(dest_dir), "rev-parse", "--verify", f"{candidate}^{{commit}}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if chk.returncode == 0:
                return chk.stdout.strip()
        raise HTTPException(status_code=422, detail=f"Could not resolve Git ref '{ref}' in {owner}/{repo}.")

    resolved_target = _resolve_ref(target_ref)
    if base_ref == target_ref:
        # Compare target against its parent commit when same branch is selected
        parent_chk = subprocess.run(
            ["git", "-C", str(dest_dir), "rev-parse", "--verify", f"{resolved_target}~1"],
            capture_output=True,
            text=True,
            check=False,
        )
        resolved_base = parent_chk.stdout.strip() if parent_chk.returncode == 0 else resolved_target
    else:
        resolved_base = _resolve_ref(base_ref)

    # Checkout target commit so AST & test discovery inspect the target state
    _run_git(["checkout", "--quiet", "--detach", resolved_target], cwd=dest_dir)

    changes = _changed_files(dest_dir, resolved_base, resolved_target)
    candidates, total_tests_discovered = _test_candidates(dest_dir, changes)

    additions = sum(c.get("additions", 0) for c in changes)
    deletions = sum(c.get("deletions", 0) for c in changes)
    changed_paths = [c["path"] for c in changes]

    # Compute JIT commit defect risk using git-jit-defects model
    dirs = {str(Path(p).parent) for p in changed_paths}
    exts = {Path(p).suffix for p in changed_paths if Path(p).suffix}
    test_files_changed = sum(1 for p in changed_paths if "test" in p.lower())
    test_ratio = test_files_changed / len(changed_paths) if changed_paths else 0.0

    risk_resp = predict_defect_risk(
        [
            {
                "commit_id": resolved_target[:10],
                "nfiles": len(changed_paths),
                "la": additions,
                "ld": deletions,
                "hunks": max(1, len(changed_paths)),
                "ndirs": len(dirs),
                "nexts": len(exts),
                "test_ratio": round(test_ratio, 3),
            }
        ]
    )
    risk_pred = risk_resp["predictions"][0]

    # Score every discovered test candidate with our trained Random Forest
    ml_candidates = [
        {
            "test_id": cand["path"],
            "changed_files_count": len(changed_paths),
            "lines_added": additions,
            "lines_deleted": deletions,
            "static_import_overlap_pct": float(cand.get("confidence", 0)),
            "changed_module_paths": changed_paths[:50],
        }
        for cand in candidates
    ]

    ml_scores_by_id: dict[str, dict[str, Any]] = {}
    ml_meta: dict[str, Any] = {"model_used": "heuristic", "data_limitations": []}
    if ml_candidates:
        pred_res = ml_predict(ml_candidates, target="regression").to_dict()
        ml_meta = {
            "model_used": pred_res["model_used"],
            "label_meaning": pred_res["label_meaning"],
            "data_limitations": pred_res["data_limitations"],
        }
        ml_scores_by_id = {p["test_id"]: p for p in pred_res["predictions"]}

    enriched_tests = []
    for cand in candidates:
        ml_info = ml_scores_by_id.get(cand["path"], {})
        enriched_tests.append(
            {
                **cand,
                "mlScore": ml_info.get("score"),
                "mlSelected": ml_info.get("selected"),
                "mlConfidence": ml_info.get("confidence"),
            }
        )

    return {
        "repository": f"{owner}/{repo}",
        "baseRef": base_ref,
        "targetRef": target_ref,
        "resolvedBase": resolved_base,
        "resolvedTarget": resolved_target,
        "changedFiles": changes,
        "changedFilesCount": len(changes),
        "linesAdded": additions,
        "linesDeleted": deletions,
        "totalTestsDiscovered": total_tests_discovered,
        "selectedTestsCount": len(enriched_tests),
        "candidateTests": enriched_tests,
        "defectRisk": {
            "modelUsed": risk_resp["model_used"],
            "riskScore": risk_pred["risk_score"],
            "riskLevel": risk_pred["risk_level"],
            "dataLimitations": risk_resp["data_limitations"],
        },
        "mlSummary": ml_meta,
    }
