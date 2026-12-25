"""Prediction and result formatting for CodeSentra ML.

Supports two distinct prediction targets:
  - `coverage` (default / rf_coverage_model.json or rf_model.json)
  - `regression` (rf_regression_model.json — trained on Westermo CI failures + Defects4J)

Falls back to a documented static heuristic if no trained artifact is found.
Never executes untrusted code.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from .model_io import (
    _DEFAULT_COVERAGE_MODEL_PATH,
    _DEFAULT_MODEL_PATH,
    _DEFAULT_REGRESSION_MODEL_PATH,
    artifact_exists,
    load_model,
)


class PredictionResult:
    """A ranked list of test selection predictions."""

    def __init__(
        self,
        predictions: list[dict[str, Any]],
        model_used: str,
        warnings: list[str],
        data_limitations: list[str],
        label_meaning: str = "direct_line_coverage",
    ) -> None:
        self.predictions = predictions
        self.model_used = model_used
        self.warnings = warnings
        self.data_limitations = data_limitations
        self.label_meaning = label_meaning

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_used": self.model_used,
            "label_meaning": self.label_meaning,
            "predictions": self.predictions,
            "warnings": self.warnings,
            "data_limitations": self.data_limitations,
        }


def _validate_candidate(candidate: dict[str, Any], index: int) -> list[str]:
    errors = []
    for field in ("test_id", "changed_files_count", "lines_added", "lines_deleted"):
        if field not in candidate:
            errors.append(f"Candidate {index}: missing required field '{field}'.")
    return errors


def _opt_float(candidate: dict[str, Any], key: str, default: float = math.nan) -> float:
    v = candidate.get(key)
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _extract_features(candidate: dict[str, Any], n_expected: int = 13) -> list[float]:
    """Convert a candidate dict to a feature row matching FEATURE_COLUMNS (or legacy 7-col)."""
    test_id = str(candidate.get("test_id", ""))
    parts = test_id.split("::")[0].split("/")
    path_depth = float(max(0, len(parts) - 1))

    changed_modules = candidate.get("changed_module_paths", [])
    if isinstance(changed_modules, str):
        changed_modules = [changed_modules]
    test_lower = test_id.lower()
    name_match = 0.0
    if changed_modules:
        matched = sum(1 for m in changed_modules if Path(m).stem.lower() in test_lower)
        name_match = matched / len(changed_modules)

    is_init = float(any(Path(m).name == "__init__.py" for m in changed_modules))

    if n_expected == 7:
        # Backward compatibility with 7-feature pure-Python artifacts
        return [
            _opt_float(candidate, "changed_files_count", 0.0),
            _opt_float(candidate, "lines_added", 0.0),
            _opt_float(candidate, "lines_deleted", 0.0),
            _opt_float(candidate, "static_import_overlap_pct", 0.0),
            name_match,
            path_depth,
            is_init,
        ]

    prior_runs = _opt_float(candidate, "prior_test_runs")
    prior_fails = _opt_float(candidate, "prior_test_failures")
    prior_fail_rate = (
        prior_fails / prior_runs
        if (not math.isnan(prior_runs) and prior_runs > 0 and not math.isnan(prior_fails))
        else math.nan
    )

    return [
        _opt_float(candidate, "changed_files_count", 0.0),
        _opt_float(candidate, "lines_added", 0.0),
        _opt_float(candidate, "lines_deleted", 0.0),
        _opt_float(candidate, "base_coverage_overlap_pct"),
        _opt_float(candidate, "dependency_distance"),
        prior_runs,
        prior_fails,
        prior_fail_rate,
        _opt_float(candidate, "prior_test_duration_ms"),
        _opt_float(candidate, "static_import_overlap_pct", 0.0),
        name_match,
        path_depth,
        is_init,
    ]


def _heuristic_score(candidate: dict[str, Any]) -> float:
    try:
        v = float(candidate.get("static_import_overlap_pct", 0.0))
        return min(1.0, max(0.0, v / 100.0))
    except (TypeError, ValueError):
        return 0.0


def _confidence_label(score: float, model_used: str) -> str:
    if model_used == "heuristic":
        return "heuristic"
    if score >= 0.75:
        return "high"
    if score >= 0.45:
        return "medium"
    return "low"


def predict(
    candidates: list[dict[str, Any]],
    model_path: Path | None = None,
    threshold: float = 0.5,
    target: str = "coverage",
) -> PredictionResult:
    """Rank candidate tests by predicted relevance for a code change."""
    warnings: list[str] = []
    data_limitations: list[str] = [
        "When no trained model is available, a static import-overlap heuristic is used.",
    ]

    for i, cand in enumerate(candidates):
        warnings.extend(_validate_candidate(cand, i))

    if model_path is not None:
        resolved_path = Path(model_path)
    elif target == "regression" and artifact_exists(_DEFAULT_REGRESSION_MODEL_PATH):
        resolved_path = _DEFAULT_REGRESSION_MODEL_PATH
    elif target == "coverage" and artifact_exists(_DEFAULT_COVERAGE_MODEL_PATH):
        resolved_path = _DEFAULT_COVERAGE_MODEL_PATH
    else:
        resolved_path = _DEFAULT_MODEL_PATH

    model_used = "heuristic"
    label_meaning = "regression_failure" if target == "regression" else "direct_line_coverage"
    model = None
    n_expected = 13

    if artifact_exists(resolved_path):
        try:
            model, meta = load_model(resolved_path)
            model_used = f"random_forest ({meta.get('backend', 'unknown')})"
            n_expected = len(meta.get("feature_names", [])) or 13
            if meta.get("limitations"):
                data_limitations = meta["limitations"]
        except Exception as exc:
            warnings.append(f"Could not load model from {resolved_path}: {exc}. Using heuristic.")

    if model is None:
        warnings.append(
            f"No trained model found at {resolved_path}. Using static heuristic. "
            "Run `python -m codesentra_ml train` to train a model."
        )

    predictions: list[dict[str, Any]] = []
    for cand in candidates:
        test_id = str(cand.get("test_id", ""))
        if model is not None:
            features = _extract_features(cand, n_expected=n_expected)
            score = model.predict_proba([features])[0]
            selected = score >= threshold
        else:
            score = _heuristic_score(cand)
            selected = score > 0.0

        predictions.append(
            {
                "test_id": test_id,
                "score": round(score, 4),
                "selected": selected,
                "confidence": _confidence_label(score, model_used),
            }
        )

    predictions.sort(key=lambda d: -d["score"])

    return PredictionResult(
        predictions=predictions,
        model_used=model_used,
        warnings=warnings,
        data_limitations=data_limitations,
        label_meaning=label_meaning,
    )
