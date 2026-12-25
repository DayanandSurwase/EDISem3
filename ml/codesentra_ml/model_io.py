"""Save and load model artifacts with metadata.

Supports both scikit-learn Pipelines (stored as base64 joblib inside the
JSON artifact) and the built-in pure-Python RandomForest (stored as a
JSON tree dict) so the package works in any Python environment.
"""

from __future__ import annotations

import base64
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .forest import RandomForest
from .validate import FEATURE_COLUMNS

ARTIFACT_VERSION = 1

_MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
_DEFAULT_MODEL_PATH = _MODELS_DIR / "rf_model.json"
_DEFAULT_REGRESSION_MODEL_PATH = _MODELS_DIR / "rf_regression_model.json"
_DEFAULT_COVERAGE_MODEL_PATH = _MODELS_DIR / "rf_coverage_model.json"


class SklearnForestWrapper:
    """Uniform wrapper around a scikit-learn Pipeline matching RandomForest's API."""

    def __init__(self, pipeline: Any, feature_names: list[str] | None = None) -> None:
        self.pipeline = pipeline
        self.feature_names = feature_names or FEATURE_COLUMNS

    def predict_proba(self, X: list[list[float]]) -> list[float]:
        import numpy as np

        arr = np.asarray(X, dtype=np.float64)
        probs = self.pipeline.predict_proba(arr)
        # Handle single-class edge case safely
        if probs.shape[1] == 1:
            cls = int(self.pipeline.classes_[0])
            return [float(cls)] * len(X)
        idx = list(self.pipeline.classes_).index(1)
        return [float(p) for p in probs[:, idx]]

    def predict(self, X: list[list[float]], threshold: float = 0.5) -> list[int]:
        return [1 if p >= threshold else 0 for p in self.predict_proba(X)]

    def feature_importances(self) -> list[float]:
        rf = self.pipeline.named_steps["rf"]
        return [float(v) for v in rf.feature_importances_]


def save_model(
    model: RandomForest | SklearnForestWrapper,
    metadata: dict[str, Any],
    path: Path,
    overwrite: bool = False,
) -> None:
    """Save model + metadata atomically. Raises FileExistsError unless overwrite=True."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError(
            f"Model artifact already exists: {path}. Pass overwrite=True to replace it."
        )

    artifact: dict[str, Any] = {
        "artifact_version": ARTIFACT_VERSION,
        "feature_names": metadata.get("feature_names", FEATURE_COLUMNS),
        "metadata": metadata,
    }
    if isinstance(model, SklearnForestWrapper):
        import joblib

        buf = io.BytesIO()
        joblib.dump(model.pipeline, buf, compress=3)
        artifact["backend"] = "sklearn_joblib_b64"
        artifact["model_b64"] = base64.b64encode(buf.getvalue()).decode("ascii")
    else:
        artifact["backend"] = "pure_python"
        artifact["model"] = model.to_dict()

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            json.dump(artifact, tmp, indent=2)
        os.replace(tmp_path, path)
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def load_model(path: Path) -> tuple[RandomForest | SklearnForestWrapper, dict[str, Any]]:
    """Load a model artifact. Returns (model, metadata)."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Model artifact not found: {path}")
    with path.open(encoding="utf-8") as fh:
        artifact = json.load(fh)
    version = artifact.get("artifact_version", 0)
    if version != ARTIFACT_VERSION:
        raise ValueError(
            f"Unsupported artifact version {version} (expected {ARTIFACT_VERSION})."
        )
    backend = artifact.get("backend", "pure_python")
    if backend == "sklearn_joblib_b64":
        import joblib

        raw = base64.b64decode(artifact["model_b64"])
        pipe = joblib.load(io.BytesIO(raw))
        return SklearnForestWrapper(pipe, artifact.get("feature_names")), artifact.get("metadata", {})

    model = RandomForest.from_dict(artifact["model"])
    return model, artifact.get("metadata", {})


def artifact_exists(path: Path) -> bool:
    return Path(path).is_file()
