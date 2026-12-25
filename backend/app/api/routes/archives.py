import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app.api.dependencies import CurrentUser
from app.core.config import settings


router = APIRouter()
ALLOWED_SUFFIXES = (".zip", ".tar.gz", ".tgz")
CHUNK_SIZE = 1024 * 1024


@router.post("", status_code=201)
async def upload_archive(
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    project_id: Annotated[str, Query(min_length=1, max_length=100)],
    variant: Annotated[Literal["baseline", "target"], Query()] = "baseline",
) -> dict[str, str | int]:
    filename = Path(file.filename or "archive.zip").name
    if not filename.lower().endswith(ALLOWED_SUFFIXES):
        raise HTTPException(status_code=415, detail="Upload a .zip or .tar.gz project archive.")

    user_dir = settings.archive_dir / user["id"]
    user_dir.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(character if character.isalnum() or character in "._-" else "_" for character in filename)
    safe_project_id = "".join(character if character.isalnum() or character in "_-" else "_" for character in project_id)
    archive_name = f"{safe_project_id}_{variant}_{uuid.uuid4().hex[:8]}_{safe_name}"
    destination = user_dir / archive_name
    total_bytes = 0

    try:
        with destination.open("wb") as output:
            while chunk := await file.read(CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > settings.max_archive_bytes:
                    raise HTTPException(status_code=413, detail="Archive exceeds the configured upload limit.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    return {"path": str(Path(user["id"]) / archive_name), "sizeBytes": total_bytes, "filename": filename}
