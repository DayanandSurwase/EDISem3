"""Training and grouped evaluation for CodeSentra Random Forest models.

Supports:
  - scikit-learn Pipeline (SimpleImputer + RandomForestClassifier) when available,
    falling back to the pure-Python RandomForest otherwise.
  - Grouped K-fold CV (for large multi-repo datasets) or Leave-One-Group-Out CV
    (for smaller datasets), always keeping every row for a `change_id` together.
  - Separate training for `runtime_coverage` vs `regression_test` label sources
    so distinct target meanings are never mixed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .forest import RandomForest
from .metrics import evaluate, heuristic_baseline_predict
from .model_io import (
    SklearnForestWrapper,
    _DEFAULT_COVERAGE_MODEL_PATH,
    _DEFAULT_MODEL_PATH,
    _DEFAULT_REGRESSION_MODEL_PATH,
    save_model,
)
from .split import grouped_k_fold, leave_one_group_out
from .validate import (
    FEATURE_COLUMNS,
    audit,
    filter_by_label_source,
    load_csv,
    load_multiple_csvs,
    prepare_features,
    validate,
)

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
_DEFAULT_DATA_PATH = _DATA_DIR / "itsdangerous_pilot_records.csv"


def _has_sklearn() -> bool:
    try:
        import sklearn  # noqa: F401
        return True
    except ImportError:
        return False


def _fit_estimator(
    X: list[list[float]],
    y: list[int],
    n_estimators: int,
    max_depth: int,
    min_samples_split: int,
    random_seed: int,
) -> RandomForest | SklearnForestWrapper:
    if _has_sklearn():
        import numpy as np
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.impute import SimpleImputer
        from sklearn.pipeline import Pipeline

        pipe = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
                (
                    "rf",
                    RandomForestClassifier(
                        n_estimators=n_estimators,
                        max_depth=max_depth,
                        min_samples_split=min_samples_split,
                        class_weight="balanced_subsample",
                        n_jobs=-1,
                        random_state=random_seed,
                    ),
                ),
            ]
        )
        pipe.fit(np.asarray(X, dtype=np.float64), np.asarray(y, dtype=np.int32))
        return SklearnForestWrapper(pipe, FEATURE_COLUMNS)

    rf = RandomForest(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_samples_split=min_samples_split,
        random_seed=random_seed,
    )
    rf.fit(X, y)
    return rf


def _grouped_cv(
    X: list[list[float]],
    y: list[int],
    change_ids: list[str],
    hyperparams: dict[str, Any],
) -> dict[str, Any]:
    """Run 5-fold grouped CV when >=15 change groups exist, else LOSO."""
    unique_groups = list(dict.fromkeys(change_ids))
    use_kfold = len(unique_groups) >= 15

    if use_kfold:
        folds_raw = grouped_k_fold(X, y, change_ids, k=5, seed=hyperparams["random_seed"])
        folds = [(tr_x, tr_y, te_x, te_y, f"fold_{idx}({len(g)} changes)") for idx, (tr_x, tr_y, te_x, te_y, g) in enumerate(folds_raw, 1)]
        strategy = "5-fold grouped CV (by change_id)"
    else:
        folds = leave_one_group_out(X, y, change_ids)
        strategy = "leave_one_group_out (by change_id)"

    fold_results = []
    all_true: list[int] = []
    all_pred: list[int] = []
    all_scores: list[float] = []
    all_base_pred: list[int] = []

    for X_tr, y_tr, X_te, y_te, label_desc in folds:
        if not X_tr or not X_te:
            continue
        if len(set(y_tr)) < 2:
            fold_results.append({"fold": label_desc, "skipped": "Training fold had only one class."})
            continue

        est = _fit_estimator(X_tr, y_tr, **hyperparams)
        y_scores = est.predict_proba(X_te)
        y_pred = [1 if s >= 0.5 else 0 for s in y_scores]
        y_base = heuristic_baseline_predict(X_te)

        metrics = evaluate(y_te, y_pred, y_scores)
        base_metrics = evaluate(y_te, y_base, [float(p) for p in y_base])
        fold_results.append(
            {
                "fold": label_desc,
                "n_test": len(y_te),
                "rf": {k: v for k, v in metrics.items() if k not in ("confusion_matrix", "warnings")},
                "heuristic": {k: v for k, v in base_metrics.items() if k not in ("confusion_matrix", "warnings")},
            }
        )
        all_true.extend(y_te)
        all_pred.extend(y_pred)
        all_scores.extend(y_scores)
        all_base_pred.extend(y_base)

    pooled_rf = evaluate(all_true, all_pred, all_scores) if all_true else {}
    pooled_heuristic = (
        evaluate(all_true, all_base_pred, [float(p) for p in all_base_pred]) if all_true else {}
    )
    return {
        "strategy": strategy,
        "n_folds": len(folds),
        "fold_results": fold_results,
        "pooled_rf": pooled_rf,
        "pooled_heuristic": pooled_heuristic,
    }


def train(
    data_path: Path | list[Path] | None = None,
    model_path: Path | None = None,
    label_source_filter: str | None = None,
    n_estimators: int = 100,
    max_depth: int = 10,
    min_samples_split: int = 4,
    random_seed: int = 42,
    overwrite: bool = False,
    verbose: bool = True,
) -> dict[str, Any]:
    """Full training pipeline."""
    if data_path is None:
        paths = [_DEFAULT_DATA_PATH]
    elif isinstance(data_path, list):
        paths = [Path(p) for p in data_path]
    else:
        paths = [Path(data_path)]

    model_path = Path(model_path) if model_path else _DEFAULT_MODEL_PATH

    def log(msg: str) -> None:
        if verbose:
            print(msg)

    log(f"Loading data from {[str(p) for p in paths]} ...")
    rows, load_errors = load_multiple_csvs(paths)
    if load_errors:
        raise ValueError("Data loading failed:\n" + "\n".join(load_errors))

    if label_source_filter:
        rows = filter_by_label_source(rows, label_source_filter)
        log(f"Filtered to label_source={label_source_filter!r}: {len(rows)} rows")

    report = audit(rows)
    log("\n--- Data Audit ---")
    log(f"  Total rows        : {report['total_rows']}")
    log(f"  Labels            : {report['label_counts']}")
    log(f"  Label sources     : {report['label_sources']}")
    log(f"  Supervised rows   : {report['supervised_rows']}")
    log(f"  Unique changes    : {report['unique_change_ids']} ({report['supervised_change_ids']} supervised)")
    log(f"  Unique repos      : {report['unique_repo_ids']}")
    log(f"  Duplicate pairs   : {report['duplicate_pairs']}")
    for w in report["warnings"]:
        log(f"  WARNING: {w}")

    errors = validate(rows)
    if errors:
        raise ValueError("Validation failed:\n" + "\n".join(errors))

    preserve_nan = _has_sklearn()
    X, y, change_ids = prepare_features(rows, supervised_only=True, preserve_nan=preserve_nan)
    n_supervised = len(y)
    if n_supervised < 20:
        raise ValueError(
            f"Only {n_supervised} supervised rows — not enough to train meaningfully."
        )

    n_changes = len(dict.fromkeys(change_ids))
    hyperparams = dict(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_samples_split=min_samples_split,
        random_seed=random_seed,
    )

    log(f"\n--- Grouped Cross-Validation ({n_changes} change groups) ---")
    if n_changes < 3:
        cv_report: dict[str, Any] = {
            "strategy": "skipped",
            "reason": f"Only {n_changes} unique change group(s); at least 3 required.",
        }
    else:
        cv_report = _grouped_cv(X, y, change_ids, hyperparams)
        pooled = cv_report.get("pooled_rf", {})
        base = cv_report.get("pooled_heuristic", {})
        log(f"  Strategy: {cv_report['strategy']}")
        if pooled:
            log(
                f"  Pooled RF       : precision={pooled.get('precision')}, recall={pooled.get('recall')}, "
                f"f1={pooled.get('f1')}, pr_auc={pooled.get('pr_auc')}"
            )
        if base:
            log(
                f"  Pooled Heuristic: precision={base.get('precision')}, recall={base.get('recall')}, "
                f"f1={base.get('f1')}"
            )

    log("\n--- Training final model ---")
    estimator = _fit_estimator(X, y, **hyperparams)
    importances = estimator.feature_importances()
    for name, imp in sorted(zip(FEATURE_COLUMNS, importances), key=lambda t: -t[1]):
        if imp > 0:
            log(f"    {name:32s}: {imp:.4f}")

    limitations = _build_limitations(report, label_source_filter)
    metadata = {
        "data_files": [str(p) for p in paths],
        "label_source": label_source_filter or "mixed",
        "data_rows_total": report["total_rows"],
        "data_label_counts": report["label_counts"],
        "supervised_rows": n_supervised,
        "unique_change_ids": report["unique_change_ids"],
        "supervised_change_ids": report["supervised_change_ids"],
        "unique_repo_ids": report["unique_repo_ids"],
        "feature_names": FEATURE_COLUMNS,
        "hyperparameters": hyperparams,
        "backend": "sklearn" if _has_sklearn() else "pure_python",
        "evaluation": cv_report,
        "feature_importances": {n: round(float(v), 4) for n, v in zip(FEATURE_COLUMNS, importances)},
        "limitations": limitations,
    }

    save_model(estimator, metadata, model_path, overwrite=overwrite)
    log(f"\nModel saved to {model_path}")

    return {
        "audit": report,
        "evaluation": cv_report,
        "artifact": str(model_path),
        "feature_importances": metadata["feature_importances"],
    }


def _build_limitations(report: dict[str, Any], label_source_filter: str | None) -> list[str]:
    lims = [
        f"Trained on {report['supervised_change_ids']} supervised changes across {report['unique_repo_ids']} repository/system identifier(s).",
    ]
    if label_source_filter == "runtime_coverage":
        lims.append("Labels measure direct line execution coverage, not guaranteed regression detection.")
    elif label_source_filter == "regression_test":
        lims.append(
            "Labels measure real test failures / bug-revealing tests (Westermo CI + Defects4J). "
            "Missing fields (e.g. lines_deleted in Westermo/Defects4J) are median-imputed."
        )
    if report["unique_repo_ids"] < 3:
        lims.append("Limited repository diversity; verify on target repository before relying on scores.")
    return lims


def train_all_models(overwrite: bool = True, verbose: bool = True) -> dict[str, Any]:
    """Train both dedicated models (regression + coverage) from all available datasets."""
    results: dict[str, Any] = {}

    # 1. Regression / CI Failure model (Westermo + Defects4J)
    reg_files = [
        p for p in (_DATA_DIR / "westermo_records.csv", _DATA_DIR / "defects4j_records.csv") if p.is_file()
    ]
    if reg_files:
        results["regression"] = train(
            data_path=reg_files,
            model_path=_DEFAULT_REGRESSION_MODEL_PATH,
            label_source_filter="regression_test",
            n_estimators=120,
            max_depth=12,
            overwrite=overwrite,
            verbose=verbose,
        )

    # 2. Direct Python Coverage model (itsdangerous + click + pluggy + dotenv)
    cov_files = [
        p
        for p in (
            _DATA_DIR / "itsdangerous_pilot_records.csv",
            _DATA_DIR / "itsdangerous_expanded_records.csv",
            _DATA_DIR / "pluggy_records.csv",
            _DATA_DIR / "click_records.csv",
            _DATA_DIR / "dotenv_records.csv",
        )
        if p.is_file()
    ]
    if cov_files:
        results["coverage"] = train(
            data_path=cov_files,
            model_path=_DEFAULT_COVERAGE_MODEL_PATH,
            label_source_filter="runtime_coverage",
            n_estimators=120,
            max_depth=12,
            overwrite=overwrite,
            verbose=verbose,
        )
        # Also update default rf_model.json to the multi-repo coverage model for backward compatibility
        train(
            data_path=cov_files,
            model_path=_DEFAULT_MODEL_PATH,
            label_source_filter="runtime_coverage",
            n_estimators=120,
            max_depth=12,
            overwrite=overwrite,
            verbose=verbose,
        )

    return results
