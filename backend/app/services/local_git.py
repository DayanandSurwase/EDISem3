"""Read-only local Git inspection and test-file impact analysis."""

from __future__ import annotations

import ast
import os
import posixpath
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status

from app.core.config import settings
from app.repositories.projects import ProjectRepository
from app.schemas.projects import LocalGitProjectCreate, ProjectCreate


WORKTREE_REF = "WORKTREE"
MAX_DISCOVERED_FILES = 30_000
MAX_TEST_FILE_BYTES = 512 * 1024
SKIP_DIRS = {".git", ".venv", "venv", "env", "node_modules", "dist", "build", "target", "__pycache__", ".tox"}
TEST_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".java", ".kt", ".rs"}
SOURCE_SUFFIXES = TEST_SUFFIXES | {".rb", ".php", ".cs", ".cpp", ".cc", ".c", ".h", ".hpp"}
LANGUAGE_BY_SUFFIX = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go",
    ".java": "Java", ".kt": "Kotlin", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP",
    ".cs": "C#", ".cpp": "C++", ".cc": "C++", ".c": "C", ".h": "C/C++", ".hpp": "C++",
}


def _git(repo: Path, *args: str, timeout: int = 15) -> str:
    env = os.environ.copy()
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HTTPException(status_code=400, detail="Could not inspect this local Git repository.") from error
    if result.returncode:
        detail = result.stderr.strip().splitlines()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=detail[-1] if detail else "Git could not resolve the requested repository information.",
        )
    return result.stdout


def _resolve_repo(repository_path: str, allowed_roots: tuple[Path, ...]) -> Path:
    supplied = Path(repository_path).expanduser()
    try:
        resolved = supplied.resolve(strict=True)
    except OSError as error:
        raise HTTPException(status_code=422, detail="The repository path does not exist or is not accessible.") from error
    if not resolved.is_dir():
        raise HTTPException(status_code=422, detail="The repository path must be a directory.")

    if not allowed_roots or not any(_is_within(resolved, root) for root in allowed_roots):
        raise HTTPException(
            status_code=403,
            detail="This repository is outside the configured LOCAL_REPOSITORY_ROOTS folders.",
        )
    root_text = _git(resolved, "rev-parse", "--show-toplevel").strip()
    root = Path(root_text).resolve(strict=True)
    if not any(_is_within(root, allowed) for allowed in allowed_roots):
        raise HTTPException(status_code=403, detail="The Git repository root is outside the allowed folders.")
    return root


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _verify_ref(repo: Path, ref: str, *, allow_worktree: bool = False) -> str:
    if allow_worktree and ref == WORKTREE_REF:
        return WORKTREE_REF
    if not ref or ref.startswith("-") or any(ord(char) < 32 for char in ref):
        raise HTTPException(status_code=422, detail="The Git reference is invalid.")
    resolved = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()
    return resolved


def _default_base(repo: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD^"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return "HEAD~1"
    return "HEAD"


def _repo_file_inventory(repo: Path) -> tuple[int, str]:
    extensions: dict[str, int] = {}
    count = 0
    for root, dirs, files in os.walk(repo, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for filename in files:
            count += 1
            suffix = Path(filename).suffix.lower()
            if suffix in LANGUAGE_BY_SUFFIX:
                extensions[suffix] = extensions.get(suffix, 0) + 1
            if count >= MAX_DISCOVERED_FILES:
                break
        if count >= MAX_DISCOVERED_FILES:
            break
    if not extensions:
        return count, "Unknown"
    suffix = max(extensions, key=extensions.get)
    return count, LANGUAGE_BY_SUFFIX[suffix]


def _is_test_file(relative_path: str) -> bool:
    path = Path(relative_path)
    name = path.name.lower()
    parts = {part.lower() for part in path.parts}
    return (
        path.suffix.lower() in TEST_SUFFIXES
        and (
            "tests" in parts
            or "test" in parts
            or "__tests__" in parts
            or name.startswith("test_")
            or "_test." in name
            or ".test." in name
            or ".spec." in name
        )
    )


def _is_source_file(relative_path: str) -> bool:
    return Path(relative_path).suffix.lower() in SOURCE_SUFFIXES and not _is_test_file(relative_path)


def _changed_files(repo: Path, base_ref: str, target_ref: str) -> list[dict[str, Any]]:
    if target_ref == WORKTREE_REF:
        name_output = _git(repo, "diff", "--name-status", "-z", "--find-renames", "--no-ext-diff", "--no-textconv", base_ref)
        stat_output = _git(repo, "diff", "--numstat", "-z", "--no-ext-diff", "--no-textconv", base_ref)
    else:
        name_output = _git(repo, "diff", "--name-status", "-z", "--find-renames", "--no-ext-diff", "--no-textconv", base_ref, target_ref)
        stat_output = _git(repo, "diff", "--numstat", "-z", "--no-ext-diff", "--no-textconv", base_ref, target_ref)

    changes: dict[str, dict[str, Any]] = {}
    name_parts = [part for part in name_output.split("\0") if part]
    index = 0
    while index < len(name_parts):
        change_status = name_parts[index]
        index += 1
        if change_status.startswith(("R", "C")) and index + 1 < len(name_parts):
            old_path, new_path = name_parts[index], name_parts[index + 1]
            index += 2
            changes[new_path] = {"path": new_path, "status": "renamed", "oldPath": old_path, "additions": 0, "deletions": 0}
        elif index < len(name_parts):
            path = name_parts[index]
            index += 1
            changes[path] = {
                "path": path,
                "status": {"A": "added", "M": "modified", "D": "deleted", "T": "modified"}.get(change_status[:1], "modified"),
                "additions": 0,
                "deletions": 0,
            }

    stat_parts = [part for part in stat_output.split("\0") if part]
    index = 0
    while index < len(stat_parts):
        fields = stat_parts[index].split("\t", 2)
        index += 1
        if len(fields) != 3:
            continue
        added, deleted, path = fields
        if not path and index < len(stat_parts):  # rename/copy record in -z mode
            path = stat_parts[index]
            index += 1
        if path in changes:
            changes[path]["additions"] = 0 if added == "-" else int(added)
            changes[path]["deletions"] = 0 if deleted == "-" else int(deleted)

    if target_ref == WORKTREE_REF:
        untracked = _git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
        for path in filter(None, untracked):
            if path in changes:
                continue
            absolute = repo / path
            additions = 0
            if absolute.is_file() and not absolute.is_symlink() and absolute.stat().st_size <= 1_000_000:
                try:
                    additions = len(absolute.read_bytes().splitlines())
                except OSError:
                    additions = 0
            changes[path] = {"path": path, "status": "untracked", "additions": additions, "deletions": 0}

    return sorted(changes.values(), key=lambda item: item["path"].lower())[:5000]


def _file_diff_lines(repo: Path, base_ref: str, target_ref: str, change: dict[str, Any]) -> list[dict[str, Any]]:
    """Return bounded unified-diff lines for the selected file, without invoking text converters."""
    path = change["path"]
    if change["status"] == "untracked":
        file_path = repo / path
        if file_path.is_symlink() or not file_path.is_file() or file_path.stat().st_size > MAX_TEST_FILE_BYTES:
            return []
        try:
            content = file_path.read_text(encoding="utf-8", errors="replace").splitlines()[:500]
        except OSError:
            return []
        return [{"type": "added", "content": line} for line in content]

    args = ["diff", "--no-ext-diff", "--no-textconv", "--unified=3", base_ref]
    if target_ref != WORKTREE_REF:
        args.append(target_ref)
    args.extend(["--", path])
    output = _git(repo, *args)
    parsed: list[dict[str, Any]] = []
    old_line = new_line = 0
    hunk_re = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
    for line in output.splitlines():
        match = hunk_re.match(line)
        if match:
            old_line, new_line = int(match.group(1)), int(match.group(2))
            continue
        if line.startswith(("diff ", "index ", "--- ", "+++ ", "\\")) or not line:
            continue
        prefix, content = line[0], line[1:]
        if prefix == " ":
            parsed.append({"type": "context", "oldLine": old_line, "newLine": new_line, "content": content})
            old_line += 1
            new_line += 1
        elif prefix == "+":
            parsed.append({"type": "added", "newLine": new_line, "content": content})
            new_line += 1
        elif prefix == "-":
            parsed.append({"type": "removed", "oldLine": old_line, "content": content})
            old_line += 1
        if len(parsed) >= 500:
            break
    return parsed


def _imports_from_test(path: Path, relative_path: str) -> set[str]:
    try:
        if path.stat().st_size > MAX_TEST_FILE_BYTES:
            return set()
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return set()

    imports: set[str] = set()
    if path.suffix.lower() == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return set()
        package_base = posixpath.dirname(relative_path).replace("/", ".")
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.replace(".", "/") for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.replace(".", "/"))
                if node.level:
                    prefix = package_base.split(".")
                    base = "/".join(prefix[: max(0, len(prefix) - node.level + 1)])
                    imports.add(posixpath.normpath(posixpath.join(base, node.module.replace(".", "/"))))
    else:
        imports.update(re.findall(r"(?:from\s+|import\s*)['\"]([^'\"]+)['\"]", text))
        imports.update(re.findall(r"from\s+['\"]([^'\"]+)['\"]", text))
    return {item.lower().replace("\\", "/").removesuffix(".py") for item in imports}


def _test_candidates(repo: Path, changes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    source_changes = [item for item in changes if _is_source_file(item["path"])]
    changed_modules: list[str] = []
    changed_stems: set[str] = set()
    for item in source_changes:
        path = Path(item["path"])
        module = path.with_suffix("").as_posix().lower()
        if module.startswith("src/"):
            module = module[4:]
        changed_modules.append(module)
        changed_stems.add(path.stem.lower())

    candidates: list[dict[str, Any]] = []
    discovered = 0
    scanned = 0
    for root, dirs, files in os.walk(repo, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for filename in files:
            relative = (Path(root) / filename).relative_to(repo).as_posix()
            if not _is_test_file(relative):
                continue
            discovered += 1
            scanned += 1
            if scanned > 10_000:
                break
            test_path = Path(root) / filename
            if test_path.is_symlink():
                continue
            reasons: list[str] = []
            if any(change["path"] == relative for change in changes):
                reasons.append("The test file itself changed.")
            imports = _imports_from_test(test_path, relative)
            direct = []
            related_paths: set[str] = set()
            for module in changed_modules:
                stem = Path(module).name
                if any(
                    imported == module
                    or imported.endswith("/" + module)
                    or module.endswith("/" + imported)
                    or imported.endswith("/" + stem)
                    for imported in imports
                ):
                    direct.append(module)
                    related_paths.update(
                        change["path"] for change in source_changes
                        if change["path"].lower().removesuffix(Path(change["path"]).suffix).removeprefix("src/") == module
                    )
            if direct:
                reasons.append("Imports changed module(s): " + ", ".join(sorted(set(direct))[:4]))
            path_stems = {part.lower() for part in Path(relative).parts}
            name_matches = sorted(changed_stems & path_stems)
            if name_matches:
                reasons.append("Test path shares a changed module name: " + ", ".join(name_matches[:4]))
                related_paths.update(
                    change["path"] for change in source_changes
                    if Path(change["path"]).stem.lower() in name_matches
                )
            if reasons:
                score = 1.0 if direct or relative in {change["path"] for change in changes} else 0.55
                candidates.append({
                    "testId": relative,
                    "score": score,
                    "evidence": reasons,
                    "impactType": "direct_import" if direct else "path_match",
                    "relatedChangedPaths": sorted(related_paths),
                })
        if scanned > 10_000:
            break
    candidates.sort(key=lambda item: (-item["score"], item["testId"].lower()))
    return candidates[:200], discovered


class LocalGitService:
    def __init__(
        self,
        projects: ProjectRepository | None = None,
        allowed_roots: tuple[Path, ...] | None = None,
    ) -> None:
        self.projects = projects or ProjectRepository()
        self.allowed_roots = allowed_roots if allowed_roots is not None else settings.local_repository_roots

    def register(self, user_id: str, payload: LocalGitProjectCreate) -> dict[str, Any]:
        repo = _resolve_repo(payload.repositoryPath, self.allowed_roots)
        head_sha = _git(repo, "rev-parse", "HEAD").strip()
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        if branch == "HEAD":
            branch = "detached"
        base_ref = payload.baseRef or _default_base(repo)
        _verify_ref(repo, base_ref)
        target_ref = payload.targetRef or WORKTREE_REF
        _verify_ref(repo, target_ref, allow_worktree=True)
        files_count, language = _repo_file_inventory(repo)

        for project in self.projects.list_for_user(user_id):
            if project["sourceType"] == "local_git" and project.get("storagePath"):
                if Path(project["storagePath"]).resolve() == repo:
                    return project

        project = ProjectCreate(
            name=(payload.name or repo.name).strip(),
            description="Locally tracked Git repository. Source files are inspected read-only on this machine.",
            sourceType="local_git",
            repoUrl=None,
            defaultBranch=branch,
            baseRef=base_ref,
            targetRef=target_ref,
            language=language,
            status="ready",
            filesCount=files_count,
            storagePath=str(repo),
            metadata={"headSha": head_sha, "trackingMode": "local_read_only"},
        )
        return self.projects.create(user_id, project.model_dump())

    def _owned_local_project(self, project_id: str, user_id: str) -> tuple[dict[str, Any], Path]:
        project = self.projects.get_for_user(project_id, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        if project["sourceType"] != "local_git" or not project.get("storagePath"):
            raise HTTPException(status_code=422, detail="This project is not a locally tracked Git repository.")
        repo = _resolve_repo(project["storagePath"], self.allowed_roots)
        return project, repo

    def status(self, project_id: str, user_id: str) -> dict[str, Any]:
        project, repo = self._owned_local_project(project_id, user_id)
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        head_sha = _git(repo, "rev-parse", "HEAD").strip()
        status_output = _git(repo, "status", "--short", "--branch", "--untracked-files=normal")
        changes = _changed_files(repo, project["baseRef"], project["targetRef"])
        recent_commits = _git(repo, "log", "--format=%h%x09%s", "-10", f"{project['baseRef']}..HEAD").splitlines()
        return {
            "projectId": project_id,
            "repositoryPath": str(repo),
            "branch": "detached" if branch == "HEAD" else branch,
            "headSha": head_sha,
            "workingTreeStatus": status_output.splitlines(),
            "changedFilesCount": len(changes),
            "recentCommitsSinceBase": [
                {"sha": line.split("\t", 1)[0], "message": line.split("\t", 1)[1] if "\t" in line else ""}
                for line in recent_commits
            ],
        }

    def analyze(
        self,
        project_id: str,
        user_id: str,
        base_ref: str | None = None,
        target_ref: str | None = None,
    ) -> dict[str, Any]:
        project, repo = self._owned_local_project(project_id, user_id)
        base = _verify_ref(repo, base_ref or project["baseRef"])
        target = _verify_ref(repo, target_ref or project["targetRef"], allow_worktree=True)
        changes = _changed_files(repo, base, target)
        for change in changes[:100]:
            change["diffLines"] = _file_diff_lines(repo, base, target, change)
        candidates, test_files_found = _test_candidates(repo, changes)
        source_changes = [item for item in changes if _is_source_file(item["path"])]
        current_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        head_sha = _git(repo, "rev-parse", "HEAD").strip()

        return {
            "projectId": project_id,
            "repository": project["name"],
            "branch": "detached" if current_branch == "HEAD" else current_branch,
            "headSha": head_sha,
            "baseRef": base,
            "targetRef": target,
            "summary": {
                "changedFiles": len(changes),
                "changedSourceFiles": len(source_changes),
                "linesAdded": sum(item["additions"] for item in changes),
                "linesDeleted": sum(item["deletions"] for item in changes),
                "testFilesFound": test_files_found,
                "impactedTestFiles": len(candidates),
            },
            "changedFiles": changes,
            "testCandidates": candidates,
            "analysisMethod": "local_static_import_and_path_analysis",
            "limitations": [
                "Analysis reads local Git metadata and test source files. Selected pytest files run only after an explicit request.",
                "Test candidates are file-level static matches; indirect runtime dependencies are not measured.",
                "Random Forest outputs are estimates from the bundled training data and may not generalize to this repository.",
                "Untracked non-ignored files are included only when comparing against WORKTREE.",
            ],
        }

    def run_tests(self, project_id: str, user_id: str, test_paths: list[str]) -> dict[str, Any]:
        """Run selected pytest files from a trusted local checkout, with a hard timeout."""
        _, repo = self._owned_local_project(project_id, user_id)
        normalized: list[str] = []
        for raw_path in test_paths:
            path = Path(raw_path)
            if path.is_absolute() or ".." in path.parts or raw_path.startswith("-"):
                raise HTTPException(status_code=422, detail="Test paths must be repository-relative files.")
            relative = path.as_posix()
            candidate = repo / path
            resolved = candidate.resolve(strict=False)
            if candidate.is_symlink() or not _is_within(resolved, repo) or not resolved.is_file() or not _is_test_file(relative):
                raise HTTPException(status_code=422, detail=f"Not an eligible test file: {relative}")
            normalized.append(relative)

        env = os.environ.copy()
        env.update({"GIT_TERMINAL_PROMPT": "0", "CI": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        src_dir = repo / "src"
        if src_dir.is_dir():
            env["PYTHONPATH"] = str(src_dir) + os.pathsep + env.get("PYTHONPATH", "")
        started = time.monotonic()
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=short", *normalized],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            output = error.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            return {
                "status": "timeout",
                "returnCode": None,
                "durationSeconds": round(time.monotonic() - started, 2),
                "testPaths": normalized,
                "summary": "Selected test run exceeded the 120 second limit.",
                "counts": {"passed": 0, "failed": 0, "skipped": 0},
                "stdout": output[-12_000:],
                "stderr": "",
            }
        except OSError as error:
            raise HTTPException(status_code=503, detail="Could not start the local Python test runner.") from error

        combined = (result.stdout + "\n" + result.stderr).strip()
        summary = next(
            (line.strip() for line in reversed(combined.splitlines()) if re.search(r"\b(passed|failed|error|skipped|deselected)\b", line)),
            "Pytest finished without a standard summary line.",
        )
        counts = {
            name: int(match.group(1)) if (match := re.search(rf"(\d+) {name}\b", summary)) else 0
            for name in ("passed", "failed", "skipped")
        }
        return {
            "status": "passed" if result.returncode == 0 else "failed",
            "returnCode": result.returncode,
            "durationSeconds": round(time.monotonic() - started, 2),
            "testPaths": normalized,
            "summary": summary,
            "counts": counts,
            "stdout": result.stdout[-12_000:],
            "stderr": result.stderr[-4_000:],
        }
