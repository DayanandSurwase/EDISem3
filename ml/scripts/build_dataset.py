#!/usr/bin/env python3
"""Build change/test records from a trusted pytest repository.

Labels describe direct runtime coverage of changed Python lines. They are a
measurable starter target, not proof that a test detects every regression.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


FIELDS = [
    "repo_id",
    "change_id",
    "change_timestamp",
    "test_id",
    "changed_files_count",
    "lines_added",
    "lines_deleted",
    "base_coverage_overlap_pct",
    "dependency_distance",
    "prior_test_runs",
    "prior_test_failures",
    "prior_test_duration_ms",
    "static_import_overlap_pct",
    "label",
    "label_source",
    "label_notes",
]


def run_git(repo_dir: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def is_test_file(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or name.endswith("_test.py") or "/tests/" in f"/{path}/"


def pytest_environment(repo_dir: Path) -> dict[str, str]:
    """Make common flat and src-layout packages importable from the checkout."""
    environment = os.environ.copy()
    import_paths = [str(repo_dir)]
    source_dir = repo_dir / "src"
    if source_dir.is_dir():
        import_paths.insert(0, str(source_dir))
    existing = environment.get("PYTHONPATH")
    if existing:
        import_paths.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(import_paths)
    # coverage.py uses sys.monitoring by default on Python 3.14, but that core
    # does not support pytest-cov's per-test dynamic contexts.
    environment["COVERAGE_CORE"] = "ctrace"
    return environment


def parse_diff(diff_text: str) -> tuple[dict[str, set[int]], dict[str, tuple[int, int]]]:
    """Return changed new-side lines and per-Python-file add/delete counts."""
    changed_lines: dict[str, set[int]] = {}
    stats: dict[str, list[int]] = {}
    current_file: str | None = None

    for line in diff_text.splitlines():
        file_match = re.match(r"^diff --git a/(.*?) b/(.*)$", line)
        if file_match:
            current_file = file_match.group(2)
            if current_file.endswith(".py") and not is_test_file(current_file):
                changed_lines.setdefault(current_file, set())
                stats.setdefault(current_file, [0, 0])
            else:
                current_file = None
            continue

        if current_file is None:
            continue

        hunk_match = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if hunk_match:
            new_start = int(hunk_match.group(3))
            new_count = int(hunk_match.group(4) or 1)
            if new_count > 0:
                changed_lines[current_file].update(range(new_start, new_start + new_count))
            continue

        if line.startswith("+++") or line.startswith("---") or line.startswith("\\"):
            continue
        if line.startswith("+"):
            stats[current_file][0] += 1
        elif line.startswith("-"):
            stats[current_file][1] += 1

    compact_stats = {path: (counts[0], counts[1]) for path, counts in stats.items()}
    return changed_lines, compact_stats


def normalize_source_path(value: str, repo_dir: Path) -> str:
    candidate = Path(value)
    if candidate.is_absolute():
        try:
            return candidate.resolve().relative_to(repo_dir.resolve()).as_posix()
        except ValueError:
            return candidate.as_posix()
    return candidate.as_posix().removeprefix("./")


def parse_coverage_report(
    report_path: Path, repo_dir: Path
) -> tuple[dict[str, set[tuple[str, int]]], set[tuple[str, int]]]:
    """Map pytest node IDs to executed lines and identify executable lines."""
    report = json.loads(report_path.read_text(encoding="utf-8"))
    covered: dict[str, set[tuple[str, int]]] = {}
    executable_lines: set[tuple[str, int]] = set()
    for filename, details in report.get("files", {}).items():
        source_path = normalize_source_path(filename, repo_dir)
        executable = set(details.get("executed_lines", [])) | set(details.get("missing_lines", []))
        executable_lines.update((source_path, int(line_number)) for line_number in executable)
        for line_number, contexts in details.get("contexts", {}).items():
            for context in contexts:
                test_id = context.rsplit("|", 1)[0]
                if "::" in test_id:
                    covered.setdefault(test_id, set()).add((source_path, int(line_number)))
    return covered, executable_lines


def collect_test_ids(repo_dir: Path, timeout: int) -> tuple[list[str], str | None]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=pytest_environment(repo_dir),
    )
    tests = sorted({line.strip() for line in result.stdout.splitlines() if "::" in line and not line.lstrip().startswith("=")})
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return tests, detail[-1] if detail else f"pytest collection exited {result.returncode}"
    if not tests:
        return [], "pytest did not discover any test IDs"
    return tests, None


def install_project(repo_dir: Path, timeout: int) -> str | None:
    """Install the checked-out package so src layouts and metadata tests work."""
    if not (repo_dir / "pyproject.toml").is_file() and not (repo_dir / "setup.py").is_file():
        return None
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", "--editable", str(repo_dir)],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=pytest_environment(repo_dir),
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return detail[-1] if detail else f"package installation exited {result.returncode}"
    return None


def static_import_overlap(repo_dir: Path, test_id: str, source_files: set[str]) -> float:
    """A clearly named static hint; this is not runtime coverage."""
    test_path = test_id.split("::", 1)[0]
    full_path = repo_dir / test_path
    try:
        tree = ast.parse(full_path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, SyntaxError):
        return 0.0

    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)

    normalized_imports = {name.replace(".", "/") for name in imports}
    matched = 0
    for source in source_files:
        module = Path(source).with_suffix("").as_posix()
        candidates = {module, module.removeprefix("src/")}
        if any(
            imported == candidate
            or imported.endswith("/" + candidate)
            or candidate.endswith("/" + imported)
            for imported in normalized_imports
            for candidate in candidates
        ):
            matched += 1
    return round(matched / len(source_files) * 100, 1) if source_files else 0.0


def clone_to_temp(source: str, destination: Path) -> Path:
    source_path = Path(source).expanduser()
    if source_path.exists():
        top_level = Path(
            subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=source_path,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        )
        subprocess.run(
            ["git", "clone", "--quiet", "--shared", "--no-checkout", str(top_level), str(destination)],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        subprocess.run(
            ["git", "clone", "--quiet", "--no-checkout", source, str(destination)],
            check=True,
            capture_output=True,
            text=True,
        )
    return destination


def prepare_checkout(repo_dir: Path, commit: str) -> None:
    run_git(repo_dir, "reset", "--hard", commit)
    run_git(repo_dir, "clean", "-fdx")
    run_git(repo_dir, "checkout", "--quiet", "--detach", commit)


def run_coverage_tests(repo_dir: Path, timeout: int, report_path: Path) -> tuple[bool, str]:
    config_path = repo_dir / ".codesentra-coverage.ini"
    config_path.write_text("[json]\nshow_contexts = True\n", encoding="utf-8")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--cov=.",
                "--cov-context=test",
                "--cov-config",
                str(config_path),
                f"--cov-report=json:{report_path}",
                "-q",
            ],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=pytest_environment(repo_dir),
        )
        summary = (result.stdout or result.stderr).strip().splitlines()
        return report_path.exists(), summary[-1] if summary else f"pytest exited {result.returncode}"
    except subprocess.TimeoutExpired:
        return report_path.exists(), f"pytest exceeded {timeout} seconds"
    finally:
        config_path.unlink(missing_ok=True)


def atomic_write_csv(path: Path, rows: list[dict[str, Any]], overwrite: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite {path}. Choose another --output or pass --overwrite.")
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as csvfile:
            temporary_path = Path(csvfile.name)
            writer = csv.DictWriter(csvfile, fieldnames=FIELDS, quoting=csv.QUOTE_MINIMAL)
            writer.writeheader()
            writer.writerows(rows)
        if path.exists() and not overwrite:
            raise FileExistsError(f"Refusing to overwrite {path}. Choose another --output or pass --overwrite.")
        os.replace(temporary_path, path)
    finally:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)


def build_rows(repo_dir: Path, max_commits: int, timeout: int) -> list[dict[str, Any]]:
    all_commits = run_git(repo_dir, "rev-list", "--first-parent", "--reverse", "HEAD").splitlines()
    selected = all_commits[-max_commits:]
    rows: list[dict[str, Any]] = []
    origin = run_git(repo_dir, "config", "--get", "remote.origin.url").strip()
    repo_id = hashlib.sha256(origin.encode("utf-8")).hexdigest()[:16]

    for index, commit in enumerate(selected, start=1):
        parent_result = subprocess.run(
            ["git", "rev-parse", "--verify", f"{commit}^1"],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if parent_result.returncode:
            print(f"Skipping root commit {commit[:10]} (no parent).")
            continue
        parent = parent_result.stdout.strip()
        prepare_checkout(repo_dir, commit)
        install_error = install_project(repo_dir, timeout)
        timestamp = run_git(repo_dir, "show", "-s", "--format=%aI", commit).strip()
        diff_text = run_git(repo_dir, "diff", "--no-ext-diff", "--unified=0", parent, commit, "--", "*.py")
        changed_lines, file_stats = parse_diff(diff_text)
        changed_lines = {path: lines for path, lines in changed_lines.items() if lines}
        source_files = set(changed_lines)
        if not source_files:
            print(f"[{index}/{len(selected)}] {commit[:10]}: no changed Python source lines; skipped.")
            continue

        test_ids, collection_error = collect_test_ids(repo_dir, timeout)
        if install_error:
            collection_error = f"Project install failed: {install_error}"
        report_path = repo_dir / ".codesentra-coverage.json"
        report_path.unlink(missing_ok=True)
        has_report, test_summary = run_coverage_tests(repo_dir, timeout, report_path)
        coverage_by_test: dict[str, set[tuple[str, int]]] = {}
        executable_lines: set[tuple[str, int]] = set()
        if has_report:
            try:
                coverage_by_test, executable_lines = parse_coverage_report(report_path, repo_dir)
            except (OSError, json.JSONDecodeError, TypeError, ValueError) as error:
                print(f"  Could not read coverage report: {error}")
            report_path.unlink(missing_ok=True)

        changed_line_pairs = {(path, line) for path, lines in changed_lines.items() for line in lines}
        changed_executable_lines = changed_line_pairs & executable_lines
        additions = sum(values[0] for values in file_stats.values())
        deletions = sum(values[1] for values in file_stats.values())

        for test_id in test_ids:
            observed = coverage_by_test.get(test_id)
            if collection_error or not has_report or not observed:
                label = "unknown"
                label_notes = collection_error or test_summary or "No per-test coverage context was recorded."
                label_source = "coverage_unavailable"
            elif not changed_executable_lines:
                label = "unknown"
                label_source = "coverage_unavailable"
                label_notes = "Changed lines could not be matched to executable lines in the coverage report."
            elif observed & changed_executable_lines:
                label = "relevant"
                label_source = "runtime_coverage"
                label_notes = "This test executed at least one changed Python source line in the target revision."
            else:
                label = "not_relevant"
                label_source = "runtime_coverage"
                label_notes = "This test ran but did not execute changed Python source lines in the target revision."

            rows.append(
                {
                    "repo_id": repo_id,
                    "change_id": commit,
                    "change_timestamp": timestamp,
                    "test_id": test_id,
                    "changed_files_count": len(source_files),
                    "lines_added": additions,
                    "lines_deleted": deletions,
                    "base_coverage_overlap_pct": "",
                    "dependency_distance": "",
                    "prior_test_runs": "",
                    "prior_test_failures": "",
                    "prior_test_duration_ms": "",
                    "static_import_overlap_pct": static_import_overlap(repo_dir, test_id, source_files),
                    "label": label,
                    "label_source": label_source,
                    "label_notes": label_notes,
                }
            )

        print(
            f"[{index}/{len(selected)}] {commit[:10]}: {len(test_ids)} tests, "
            f"{len(source_files)} changed source files, coverage={'yes' if has_report else 'no'}"
        )
        if collection_error:
            print(f"  Test collection note: {collection_error}")
        elif test_summary and not has_report:
            print(f"  Coverage note: {test_summary}")

    return rows


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create change/test coverage records from a trusted Python pytest repository."
    )
    parser.add_argument("repo", help="Local Git repository path or repository URL")
    parser.add_argument("--max-commits", type=int, default=10, help="Maximum recent first-parent commits to process")
    parser.add_argument(
        "--timeout-seconds", type=int, default=300, help="Timeout for test collection and each test-suite run"
    )
    default_output = Path(__file__).resolve().parents[1] / "data" / "generated_change_test_records.csv"
    parser.add_argument("--output", type=Path, default=default_output, help="Output CSV path")
    parser.add_argument("--overwrite", action="store_true", help="Replace the output file if it already exists")
    parser.add_argument(
        "--run-tests",
        action="store_true",
        help="Required confirmation that pytest will execute code from the selected repository",
    )
    args = parser.parse_args()

    if args.max_commits < 1 or args.timeout_seconds < 1:
        parser.error("--max-commits and --timeout-seconds must be positive")
    if not args.run_tests:
        parser.error("This collector executes repository tests. Review the repository, then pass --run-tests to continue.")
    if args.output.exists() and not args.overwrite:
        parser.error(f"Output already exists: {args.output}. Choose another --output or pass --overwrite.")

    try:
        with tempfile.TemporaryDirectory(prefix="codesentra_dataset_") as temp_root:
            repo_dir = clone_to_temp(args.repo, Path(temp_root) / "repository")
            print(f"Working in a temporary clone: {repo_dir}")
            rows = build_rows(repo_dir, args.max_commits, args.timeout_seconds)
        atomic_write_csv(args.output, rows, args.overwrite)
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    counts = {label: sum(row["label"] == label for row in rows) for label in ("relevant", "not_relevant", "unknown")}
    print(f"Wrote {len(rows)} rows to {args.output}")
    print(
        "Labels are direct runtime coverage only: "
        f"{counts['relevant']} relevant, {counts['not_relevant']} not_relevant, {counts['unknown']} unknown."
    )
    print("Do not interpret these labels as proof of regression-detection capability.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
