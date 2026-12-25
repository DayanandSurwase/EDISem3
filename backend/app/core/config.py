import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BACKEND_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_ROOT / ".env")


def _path_from_env(name: str, default: Path) -> Path:
    value = os.getenv(name)
    if not value:
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else (BACKEND_ROOT / path).resolve()


def _paths_from_env(name: str, default: tuple[Path, ...]) -> tuple[Path, ...]:
    value = os.getenv(name)
    if not value:
        return tuple(path.resolve() for path in default)
    paths = []
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        path = Path(item).expanduser()
        paths.append((path if path.is_absolute() else BACKEND_ROOT / path).resolve())
    return tuple(paths)


@dataclass
class Settings:
    app_name: str = "CodeSentra API"
    app_version: str = "1.0.0"
    database_path: Path = _path_from_env("DATABASE_PATH", BACKEND_ROOT / "data" / "codesentra.sqlite3")
    archive_dir: Path = _path_from_env("ARCHIVE_DIR", BACKEND_ROOT / "data" / "archives")
    github_repos_dir: Path = _path_from_env("GITHUB_REPOS_DIR", BACKEND_ROOT / "data" / "github_repos")
    jwt_secret: str = os.getenv("JWT_SECRET", "development-only-change-this-secret")
    token_ttl_seconds: int = int(os.getenv("TOKEN_TTL_SECONDS", str(60 * 60 * 24 * 7)))
    max_archive_bytes: int = int(os.getenv("MAX_ARCHIVE_BYTES", str(100 * 1024 * 1024)))
    local_repository_roots: tuple[Path, ...] = _paths_from_env(
        "LOCAL_REPOSITORY_ROOTS", (BACKEND_ROOT.parent,)
    )
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:8443,http://127.0.0.1:8443").split(",")
        if origin.strip()
    )
    github_client_id: str = os.getenv("GITHUB_CLIENT_ID", "")
    github_client_secret: str = os.getenv("GITHUB_CLIENT_SECRET", "")
    github_redirect_uri: str = os.getenv(
        "GITHUB_REDIRECT_URI", "http://localhost:8443/api/auth/github/callback"
    )
    github_scopes: str = os.getenv("GITHUB_SCOPES", "read:user user:email repo")
    frontend_url: str = os.getenv("FRONTEND_URL", "http://localhost:8443")


settings = Settings()
