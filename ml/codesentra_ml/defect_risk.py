"""Commit-level JIT Defect Risk model trained on git-jit-defects.

Dataset: 360,463 commits across 48 open-source repositories (SZZ-labelled).
All features are strictly derivable from `git diff` and local `git log`
prior to the commit — zero future leakage.

Evaluated with 5-fold repository-grouped cross-validation (holding out
entire unseen repositories) and compared against a lines-added baseline.
"""

from __future__ import annotations

import base64
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any

DEFECT_RISK_FEATURES = [
    "nfiles",
    "la",
    "ld",
    "hunks",
    "ndirs",
    "nexts",
    "test_ratio",
    "a_prior_n",
    "a_prior_rate",
    "a_days",
    "msg_len",
    "msg_ref",
]

_DEFAULT_PARQUET_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "external"
    / "git_jit_defects"
    / "commits.parquet"
)
_DEFAULT_RISK_MODEL_PATH = (
    Path(__file__).resolve().parents[1] / "models" / "defect_risk_model.json"
)


def train_defect_risk(
    parquet_path: Path | None = None,
    model_path: Path | None = None,
    n_estimators: int = 120,
    max_depth: int = 14,
    random_seed: int = 42,
    overwrite: bool = False,
    verbose: bool = True,
) -> dict[str, Any]:
    """Train and repo-group-evaluate the Commit Defect Risk Random Forest."""
    import joblib
    import numpy as np
    import pandas as pd
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.metrics import (
        average_precision_score,
        confusion_matrix,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
    )
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import Pipeline

    parquet_path = Path(parquet_path) if parquet_path else _DEFAULT_PARQUET_PATH
    model_path = Path(model_path) if model_path else _DEFAULT_RISK_MODEL_PATH

    if model_path.exists() and not overwrite:
        raise FileExistsError(f"Model already exists: {model_path}. Pass overwrite=True.")
    if not parquet_path.is_file():
        raise FileNotFoundError(f"Parquet dataset not found: {parquet_path}")

    df = pd.read_parquet(parquet_path)
    X = df[DEFECT_RISK_FEATURES].to_numpy(dtype=np.float32)
    y = df["y"].to_numpy(dtype=np.int32)
    groups = df["repo"].to_numpy()
    n_repos = int(df["repo"].nunique())

    if verbose:
        print(f"Loaded git-jit-defects: {len(df)} commits across {n_repos} repositories.")
        print(f"Label balance: bug-inducing={int(y.sum())} ({y.mean():.1%}), clean={int((1-y).sum())}")

    def _make_pipeline() -> Pipeline:
        return Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "rf",
                    RandomForestClassifier(
                        n_estimators=n_estimators,
                        max_depth=max_depth,
                        min_samples_leaf=10,
                        class_weight="balanced",
                        n_jobs=-1,
                        random_state=random_seed,
                    ),
                ),
            ]
        )

    gkf = GroupKFold(n_splits=5)
    oof_probs = np.zeros(len(y), dtype=np.float64)
    fold_metrics: list[dict[str, Any]] = []

    for fold_idx, (tr_idx, te_idx) in enumerate(gkf.split(X, y, groups), start=1):
        pipe = _make_pipeline()
        pipe.fit(X[tr_idx], y[tr_idx])
        probs = pipe.predict_proba(X[te_idx])[:, 1]
        oof_probs[te_idx] = probs
        preds = (probs >= 0.5).astype(int)
        fold_metrics.append(
            {
                "fold": fold_idx,
                "n_test_commits": int(len(te_idx)),
                "n_test_repos": int(len(set(groups[te_idx]))),
                "pr_auc": round(float(average_precision_score(y[te_idx], probs)), 4),
                "roc_auc": round(float(roc_auc_score(y[te_idx], probs)), 4),
                "f1": round(float(f1_score(y[te_idx], preds, zero_division=0)), 4),
            }
        )

    oof_preds = (oof_probs >= 0.5).astype(int)
    cm = confusion_matrix(y, oof_preds)
    pooled_rf = {
        "precision": round(float(precision_score(y, oof_preds, zero_division=0)), 4),
        "recall": round(float(recall_score(y, oof_preds, zero_division=0)), 4),
        "f1": round(float(f1_score(y, oof_preds, zero_division=0)), 4),
        "pr_auc": round(float(average_precision_score(y, oof_probs)), 4),
        "roc_auc": round(float(roc_auc_score(y, oof_probs)), 4),
        "confusion_matrix": {
            "tn": int(cm[0, 0]),
            "fp": int(cm[0, 1]),
            "fn": int(cm[1, 0]),
            "tp": int(cm[1, 1]),
        },
    }

    # Baseline: lines added (`la`) rank score
    la_scores = np.log1p(np.maximum(0.0, df["la"].to_numpy(dtype=np.float64)))
    la_norm = la_scores / (la_scores.max() or 1.0)
    baseline = {
        "name": "lines_added_heuristic",
        "pr_auc": round(float(average_precision_score(y, la_norm)), 4),
        "roc_auc": round(float(roc_auc_score(y, la_norm)), 4),
    }

    if verbose:
        print(f"5-fold Repo-Grouped CV -> RF PR-AUC={pooled_rf['pr_auc']}, ROC-AUC={pooled_rf['roc_auc']}, F1={pooled_rf['f1']}")
        print(f"Lines-Added Baseline   -> PR-AUC={baseline['pr_auc']}, ROC-AUC={baseline['roc_auc']}")

    # Fit final pipeline on all commits
    final_pipe = _make_pipeline()
    final_pipe.fit(X, y)
    importances = {
        name: round(float(val), 4)
        for name, val in zip(DEFECT_RISK_FEATURES, final_pipe.named_steps["rf"].feature_importances_)
    }

    buf = io.BytesIO()
    joblib.dump(final_pipe, buf, compress=3)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")

    metadata = {
        "task": "commit_defect_risk",
        "data_file": str(parquet_path),
        "total_commits": int(len(df)),
        "unique_repos": n_repos,
        "positive_rate": round(float(y.mean()), 4),
        "feature_names": DEFECT_RISK_FEATURES,
        "split_strategy": "5-fold GroupKFold by repository (unseen repos in test folds)",
        "evaluation": {
            "pooled_rf": pooled_rf,
            "baseline": baseline,
            "folds": fold_metrics,
        },
        "feature_importances": importances,
        "limitations": [
            "Labels are SZZ-derived (bug-inducing commits traced from bug-fix commits), which is noisy.",
            "Predicts commit-level defect introduction risk, not which specific test will fail.",
            "Author history features (a_prior_n, a_prior_rate, a_days) default to median when git history is unavailable.",
        ],
    }

    artifact = {
        "artifact_version": 1,
        "backend": "sklearn_joblib_b64",
        "feature_names": DEFECT_RISK_FEATURES,
        "metadata": metadata,
        "model_b64": encoded,
    }

    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=model_path.parent, prefix=f".{model_path.name}.", delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
            json.dump(artifact, tmp)
        os.replace(tmp_path, model_path)
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    return {"artifact": str(model_path), "metadata": metadata}


def predict_defect_risk(
    commits: list[dict[str, Any]],
    model_path: Path | None = None,
) -> dict[str, Any]:
    """Predict commit defect risk scores for one or more code changes."""
    import joblib
    import numpy as np

    resolved = Path(model_path) if model_path else _DEFAULT_RISK_MODEL_PATH
    if resolved.is_file():
        artifact = json.loads(resolved.read_text(encoding="utf-8"))
        raw = base64.b64decode(artifact["model_b64"])
        pipe = joblib.load(io.BytesIO(raw))
        meta = artifact.get("metadata", {})
        X = np.array(
            [[float(c.get(col, np.nan)) if c.get(col) is not None else np.nan for col in DEFECT_RISK_FEATURES] for c in commits],
            dtype=np.float32,
        )
        probs = pipe.predict_proba(X)[:, 1]
        model_used = "random_forest_jit"
        limitations = meta.get("limitations", [])
    else:
        # Static heuristic fallback based on lines added/deleted
        probs = [
            min(1.0, (float(c.get("la", 0)) + float(c.get("ld", 0))) / 500.0)
            for c in commits
        ]
        model_used = "heuristic"
        limitations = ["Defect risk model artifact not found; using diff-size heuristic."]

    results = []
    for c, p in zip(commits, probs):
        score = round(float(p), 4)
        level = "high" if score >= 0.65 else ("medium" if score >= 0.4 else "low")
        results.append(
            {
                "commit_id": str(c.get("commit_id", "pending-change")),
                "risk_score": score,
                "risk_level": level,
            }
        )
    return {
        "model_used": model_used,
        "predictions": results,
        "data_limitations": limitations,
    }
