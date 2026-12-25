"""Data validation and feature preparation for CodeSentra ML.

Reads one or more change/test CSVs, checks structural integrity, keeps
label meanings (`runtime_coverage` vs `regression_test`) separate, and
returns feature matrices with NaN preserved for missing measurements so
an imputer pipeline can handle them without fabricating zeros.
"""

from __future__ import annotations

import csv
import math
from collections import Counter
from pathlib import Path
from typing import Any

# Columns that must never be used as predictive features.
LEAKAGE_COLUMNS = {
    "label",
    "label_source",
    "label_notes",
    "repo_id",
    "change_id",
    "test_id",
    "change_timestamp",
}

# Numeric feature columns that the model uses.
FEATURE_COLUMNS = [
    "changed_files_count",
    "lines_added",
    "lines_deleted",
    "base_coverage_overlap_pct",
    "dependency_distance",
    "prior_test_runs",
    "prior_test_failures",
    "prior_test_failure_rate",
    "prior_test_duration_ms",
    "static_import_overlap_pct",
    "test_name_match_score",
    "test_path_depth",
    "changed_file_is_init",
]

# Columns required to be present in a data file.
REQUIRED_COLUMNS = {
    "repo_id",
    "change_id",
    "test_id",
    "changed_files_count",
    "lines_added",
    "lines_deleted",
    "static_import_overlap_pct",
    "label",
}

VALID_LABELS = {"relevant", "not_relevant", "unknown"}
SUPERVISED_LABELS = {"relevant", "not_relevant"}


def _parse_float(value: str | None, column: str, row_index: int, errors: list[str]) -> float:
    """Parse a numeric cell; return NaN on missing/invalid and log non-numeric errors."""
    if value is None or value.strip() == "":
        return math.nan
    try:
        return float(value)
    except ValueError:
        errors.append(f"Row {row_index}: column '{column}' has non-numeric value {value!r}")
        return math.nan


def _test_name_match_score(test_id: str, changed_files: list[str]) -> float:
    """Return a [0,1] heuristic: fraction of changed files whose stem appears in the test id."""
    if not changed_files:
        return 0.0
    test_lower = test_id.lower()
    matched = sum(
        1
        for f in changed_files
        if Path(f).stem.lower() in test_lower
        or Path(f).stem.lower() in test_lower.replace("_", "").replace("-", "")
    )
    return matched / len(changed_files)


def _test_path_depth(test_id: str) -> float:
    """Return the directory depth of the test file."""
    parts = test_id.split("::")[0].split("/")
    return float(max(0, len(parts) - 1))


def _changed_file_is_init(test_id: str, changed_files: list[str]) -> float:
    """1.0 if any changed file is __init__.py."""
    _ = test_id
    return float(any(Path(f).name == "__init__.py" for f in changed_files))


def load_csv(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Load a CSV; return (rows, errors). Rows are raw string dicts."""
    errors: list[str] = []
    if not path.is_file():
        return [], [f"Data file not found: {path}"]
    rows: list[dict[str, str]] = []
    try:
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None:
                return [], [f"File appears empty or missing header: {path}"]
            missing_cols = REQUIRED_COLUMNS - set(reader.fieldnames)
            if missing_cols:
                errors.append(f"Missing required columns: {sorted(missing_cols)}")
                return [], errors
            for row in reader:
                rows.append(dict(row))
    except (OSError, csv.Error) as exc:
        return [], [f"Could not read {path}: {exc}"]
    return rows, errors


def load_multiple_csvs(paths: list[Path]) -> tuple[list[dict[str, str]], list[str]]:
    """Load and concatenate multiple CSVs, deduplicating by (change_id, test_id)."""
    all_rows: list[dict[str, str]] = []
    all_errors: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()
    for p in paths:
        rows, errs = load_csv(p)
        all_errors.extend(errs)
        for r in rows:
            pair = (r.get("change_id", ""), r.get("test_id", ""))
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                all_rows.append(r)
    return all_rows, all_errors


def filter_by_label_source(
    rows: list[dict[str, str]],
    label_source: str,
) -> list[dict[str, str]]:
    """Return only rows matching the requested label_source (e.g. 'runtime_coverage' or 'regression_test')."""
    return [r for r in rows if r.get("label_source", "").strip() == label_source]


def audit(rows: list[dict[str, str]]) -> dict[str, Any]:
    """Return a dictionary of data-quality statistics and warnings."""
    total = len(rows)
    label_counts: Counter[str] = Counter(r.get("label", "") for r in rows)
    source_counts: Counter[str] = Counter(r.get("label_source", "") for r in rows)
    change_ids = {r.get("change_id", "") for r in rows}
    repo_ids = {r.get("repo_id", "") for r in rows}

    pairs = [(r.get("change_id", ""), r.get("test_id", "")) for r in rows]
    duplicate_pairs = total - len(set(pairs))

    base_features = [
        "changed_files_count",
        "lines_added",
        "lines_deleted",
        "base_coverage_overlap_pct",
        "dependency_distance",
        "prior_test_runs",
        "prior_test_failures",
        "prior_test_duration_ms",
        "static_import_overlap_pct",
    ]
    feature_missing = {
        col: sum(1 for r in rows if r.get(col, "").strip() == "")
        for col in base_features
    }
    feature_unique = {
        col: len({r.get(col, "") for r in rows if r.get(col, "").strip() != ""})
        for col in base_features
    }

    supervised_rows = [r for r in rows if r.get("label", "") in SUPERVISED_LABELS]
    supervised_changes = {r.get("change_id", "") for r in supervised_rows}

    return {
        "total_rows": total,
        "label_counts": dict(label_counts),
        "label_sources": dict(source_counts),
        "supervised_rows": len(supervised_rows),
        "supervised_change_ids": len(supervised_changes),
        "unique_change_ids": len(change_ids),
        "unique_repo_ids": len(repo_ids),
        "duplicate_pairs": duplicate_pairs,
        "feature_missing": feature_missing,
        "feature_unique_values": feature_unique,
        "warnings": _build_warnings(rows, label_counts, source_counts, change_ids, duplicate_pairs),
    }


def _build_warnings(
    rows: list[dict[str, str]],
    label_counts: Counter[str],
    source_counts: Counter[str],
    change_ids: set[str],
    duplicate_pairs: int,
) -> list[str]:
    warnings: list[str] = []
    if len(change_ids) < 10:
        warnings.append(
            f"Only {len(change_ids)} independent change(s). A meaningful grouped evaluation "
            "requires at least ~10 independent changes from multiple repositories."
        )
    if len({r.get("repo_id", "") for r in rows}) < 2:
        warnings.append(
            "All rows come from one repository. The model cannot be expected to generalise "
            "to other repositories without multi-repo training data."
        )
    if "runtime_coverage" in source_counts and "regression_test" in source_counts:
        warnings.append(
            "Dataset contains both 'runtime_coverage' and 'regression_test' label sources. "
            "Train/evaluate them separately so target meanings are never mixed."
        )
    if duplicate_pairs:
        warnings.append(f"{duplicate_pairs} duplicate change/test pair(s) found.")
    if label_counts.get("unknown", 0) > 0:
        warnings.append(
            f"{label_counts['unknown']} rows labelled 'unknown' will be excluded from supervised training."
        )
    supervised = sum(label_counts.get(lbl, 0) for lbl in SUPERVISED_LABELS)
    if supervised < 50:
        warnings.append(f"Only {supervised} supervised rows — not enough to train reliably.")
    return warnings


def validate(rows: list[dict[str, str]]) -> list[str]:
    """Return a list of hard validation errors (empty means OK to proceed)."""
    errors: list[str] = []
    if not rows:
        errors.append("No rows to validate.")
        return errors
    for i, row in enumerate(rows, start=2):
        label = row.get("label", "").strip()
        if label not in VALID_LABELS:
            errors.append(f"Row {i}: unknown label {label!r}")
    pairs = [(r.get("change_id", ""), r.get("test_id", "")) for r in rows]
    if len(pairs) != len(set(pairs)):
        errors.append("Duplicate change/test pairs found — dedup before training.")
    return errors


def prepare_features(
    rows: list[dict[str, str]],
    supervised_only: bool = True,
    preserve_nan: bool = False,
) -> tuple[list[list[float]], list[int], list[str]]:
    """Return (X, y, change_ids) for the given rows.

    When preserve_nan=True (used with sklearn SimpleImputer), missing numeric
    cells stay math.nan instead of being replaced with 0.0.
    """
    errors: list[str] = []
    X: list[list[float]] = []
    y: list[int] = []
    change_ids_out: list[str] = []

    def maybe_imp(v: float) -> float:
        if preserve_nan:
            return v
        return 0.0 if math.isnan(v) else v

    for i, row in enumerate(rows, start=2):
        label = row.get("label", "").strip()
        if supervised_only and label not in SUPERVISED_LABELS:
            continue

        changed_files_count = _parse_float(row.get("changed_files_count", ""), "changed_files_count", i, errors)
        lines_added = _parse_float(row.get("lines_added", ""), "lines_added", i, errors)
        lines_deleted = _parse_float(row.get("lines_deleted", ""), "lines_deleted", i, errors)
        base_cov = _parse_float(row.get("base_coverage_overlap_pct", ""), "base_coverage_overlap_pct", i, errors)
        dep_dist = _parse_float(row.get("dependency_distance", ""), "dependency_distance", i, errors)
        prior_runs = _parse_float(row.get("prior_test_runs", ""), "prior_test_runs", i, errors)
        prior_fails = _parse_float(row.get("prior_test_failures", ""), "prior_test_failures", i, errors)
        prior_dur = _parse_float(row.get("prior_test_duration_ms", ""), "prior_test_duration_ms", i, errors)
        static_overlap = _parse_float(row.get("static_import_overlap_pct", ""), "static_import_overlap_pct", i, errors)

        if not math.isnan(prior_runs) and prior_runs > 0 and not math.isnan(prior_fails):
            prior_fail_rate = prior_fails / prior_runs
        else:
            prior_fail_rate = math.nan

        test_id = row.get("test_id", "")
        name_match = _test_name_match_score(test_id, [])
        path_depth = _test_path_depth(test_id)
        is_init = _changed_file_is_init(test_id, [])

        feature_row = [
            maybe_imp(changed_files_count),
            maybe_imp(lines_added),
            maybe_imp(lines_deleted),
            maybe_imp(base_cov),
            maybe_imp(dep_dist),
            maybe_imp(prior_runs),
            maybe_imp(prior_fails),
            maybe_imp(prior_fail_rate),
            maybe_imp(prior_dur),
            maybe_imp(static_overlap),
            name_match,
            path_depth,
            is_init,
        ]
        X.append(feature_row)
        if supervised_only:
            y.append(1 if label == "relevant" else 0)
        change_ids_out.append(row.get("change_id", ""))

    return X, y, change_ids_out
