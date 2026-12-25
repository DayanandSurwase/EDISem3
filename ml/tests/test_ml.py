"""Tests for the CodeSentra ML package.

Tests are designed to run with only the standard library — no sklearn,
no pandas, no numpy required.
"""

from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SAMPLE_CSV_HEADER = (
    "repo_id,change_id,change_timestamp,test_id,"
    "changed_files_count,lines_added,lines_deleted,"
    "base_coverage_overlap_pct,dependency_distance,"
    "prior_test_runs,prior_test_failures,prior_test_duration_ms,"
    "static_import_overlap_pct,label,label_source,label_notes"
)


def _make_csv(rows: list[dict], path: Path) -> Path:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=SAMPLE_CSV_HEADER.split(","),
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)
    return path


def _row(
    change_id: str = "cid1",
    test_id: str = "tests/test_foo.py::test_x",
    label: str = "relevant",
    static_overlap: float = 50.0,
    lines_added: int = 5,
    lines_deleted: int = 2,
    changed_files_count: int = 1,
) -> dict:
    return {
        "repo_id": "repo1",
        "change_id": change_id,
        "change_timestamp": "2024-01-01T00:00:00Z",
        "test_id": test_id,
        "changed_files_count": str(changed_files_count),
        "lines_added": str(lines_added),
        "lines_deleted": str(lines_deleted),
        "base_coverage_overlap_pct": "",
        "dependency_distance": "",
        "prior_test_runs": "",
        "prior_test_failures": "",
        "prior_test_duration_ms": "",
        "static_import_overlap_pct": str(static_overlap),
        "label": label,
        "label_source": "coverage",
        "label_notes": "test",
    }


# ---------------------------------------------------------------------------
# Data validation tests
# ---------------------------------------------------------------------------


class TestDataValidation:
    def test_load_csv_missing_file(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import load_csv

        _, errors = load_csv(tmp_path / "nonexistent.csv")
        assert errors
        assert any("not found" in e.lower() for e in errors)

    def test_load_csv_valid(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import load_csv

        path = _make_csv([_row(), _row("cid2")], tmp_path / "data.csv")
        rows, errors = load_csv(path)
        assert not errors
        assert len(rows) == 2

    def test_validate_bad_label(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import load_csv, validate

        path = _make_csv([_row(label="INVALID")], tmp_path / "data.csv")
        rows, _ = load_csv(path)
        errors = validate(rows)
        assert any("INVALID" in e for e in errors)

    def test_validate_duplicate_pairs(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import load_csv, validate

        path = _make_csv([_row(), _row()], tmp_path / "data.csv")
        rows, _ = load_csv(path)
        errors = validate(rows)
        assert any("duplicate" in e.lower() for e in errors)

    def test_audit_basic(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import load_csv, audit

        rows_data = [
            _row("c1", "t/test_a.py::test_1", "relevant"),
            _row("c1", "t/test_a.py::test_2", "not_relevant"),
            _row("c2", "t/test_b.py::test_3", "unknown"),
        ]
        path = _make_csv(rows_data, tmp_path / "data.csv")
        rows, _ = load_csv(path)
        report = audit(rows)
        assert report["total_rows"] == 3
        assert report["label_counts"]["relevant"] == 1
        assert report["label_counts"]["unknown"] == 1
        assert report["unique_change_ids"] == 2
        assert report["duplicate_pairs"] == 0

    def test_prepare_features_excludes_unknown(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import load_csv, prepare_features

        path = _make_csv(
            [
                _row("c1", "t/test_a.py::test_1", "relevant"),
                _row("c1", "t/test_b.py::test_2", "unknown"),
                _row("c2", "t/test_c.py::test_3", "not_relevant"),
            ],
            tmp_path / "data.csv",
        )
        rows, _ = load_csv(path)
        X, y, cids = prepare_features(rows, supervised_only=True)
        assert len(X) == 2  # unknown excluded
        assert set(y) == {0, 1}

    def test_prepare_features_no_leakage(self, tmp_path: Path) -> None:
        """Feature vector must not include label or ID columns."""
        from codesentra_ml.validate import load_csv, prepare_features, FEATURE_COLUMNS

        leakage = {"label", "label_source", "label_notes", "repo_id", "change_id", "test_id"}
        for col in FEATURE_COLUMNS:
            assert col not in leakage, f"Leakage: {col} in FEATURE_COLUMNS"


# ---------------------------------------------------------------------------
# Grouped split tests
# ---------------------------------------------------------------------------


class TestGroupedSplit:
    def _make_xy(self, n_groups: int = 5, rows_per: int = 10) -> tuple:
        import random

        rng = random.Random(0)
        X, y, cids = [], [], []
        for g in range(n_groups):
            for _ in range(rows_per):
                X.append([float(rng.randint(1, 10)), float(rng.randint(0, 5))])
                y.append(rng.randint(0, 1))
                cids.append(f"change_{g}")
        return X, y, cids

    def test_no_overlap_between_train_and_test(self) -> None:
        from codesentra_ml.split import grouped_split

        X, y, cids = self._make_xy(5, 10)
        X_tr, y_tr, X_te, y_te, te_cids, tr_cids = grouped_split(X, y, cids, test_fraction=0.3, seed=42)
        assert not set(te_cids) & set(tr_cids)

    def test_all_examples_accounted_for(self) -> None:
        from codesentra_ml.split import grouped_split

        X, y, cids = self._make_xy(5, 10)
        X_tr, y_tr, X_te, y_te, te_cids, tr_cids = grouped_split(X, y, cids)
        assert len(X_tr) + len(X_te) == len(X)

    def test_too_few_groups_raises(self) -> None:
        from codesentra_ml.split import grouped_split

        X = [[1.0]] * 10
        y = [0] * 5 + [1] * 5
        cids = ["change_0"] * 5 + ["change_1"] * 5
        with pytest.raises(ValueError, match="meaningful grouped split"):
            grouped_split(X, y, cids)

    def test_loso_folds_count(self) -> None:
        from codesentra_ml.split import leave_one_group_out

        X, y, cids = self._make_xy(4, 5)
        folds = leave_one_group_out(X, y, cids)
        assert len(folds) == 4
        for X_tr, y_tr, X_te, y_te, held_out in folds:
            assert len(X_te) == 5


# ---------------------------------------------------------------------------
# Forest / model tests
# ---------------------------------------------------------------------------


class TestRandomForest:
    def _simple_problem(self) -> tuple:
        """XOR-like problem: relevant when both features > 5."""
        import random

        rng = random.Random(99)
        X, y = [], []
        for _ in range(200):
            a = rng.uniform(0, 10)
            b = rng.uniform(0, 10)
            X.append([a, b])
            y.append(1 if (a > 5 and b > 5) else 0)
        return X, y

    def test_fit_and_predict_shape(self) -> None:
        from codesentra_ml.forest import RandomForest

        X, y = self._simple_problem()
        rf = RandomForest(n_estimators=10, random_seed=1)
        rf.fit(X, y)
        preds = rf.predict(X)
        assert len(preds) == len(y)
        proba = rf.predict_proba(X)
        assert all(0.0 <= p <= 1.0 for p in proba)

    def test_serialise_roundtrip(self) -> None:
        from codesentra_ml.forest import RandomForest

        X, y = self._simple_problem()
        rf = RandomForest(n_estimators=5, random_seed=7)
        rf.fit(X, y)
        d = rf.to_dict()
        rf2 = RandomForest.from_dict(d)
        assert rf.predict(X) == rf2.predict(X)

    def test_feature_importances_sum_to_one(self) -> None:
        from codesentra_ml.forest import RandomForest

        X, y = self._simple_problem()
        rf = RandomForest(n_estimators=10, random_seed=3)
        rf.fit(X, y)
        imps = rf.feature_importances()
        assert len(imps) == 2
        assert abs(sum(imps) - 1.0) < 1e-6 or sum(imps) == 0.0

    def test_unfitted_raises(self) -> None:
        from codesentra_ml.forest import RandomForest

        rf = RandomForest()
        with pytest.raises(RuntimeError):
            rf.predict_proba([[1.0, 2.0]])

    def test_reproducible_with_seed(self) -> None:
        from codesentra_ml.forest import RandomForest

        X, y = self._simple_problem()
        rf1 = RandomForest(n_estimators=5, random_seed=42)
        rf1.fit(X, y)
        rf2 = RandomForest(n_estimators=5, random_seed=42)
        rf2.fit(X, y)
        assert rf1.predict(X) == rf2.predict(X)


# ---------------------------------------------------------------------------
# Metrics tests
# ---------------------------------------------------------------------------


class TestMetrics:
    def test_perfect_predictions(self) -> None:
        from codesentra_ml.metrics import evaluate

        y = [1, 1, 0, 0]
        result = evaluate(y, y, [1.0, 1.0, 0.0, 0.0])
        assert result["precision"] == 1.0
        assert result["recall"] == 1.0
        assert result["f1"] == 1.0

    def test_all_wrong(self) -> None:
        from codesentra_ml.metrics import evaluate

        y_true = [1, 1, 0, 0]
        y_pred = [0, 0, 1, 1]
        result = evaluate(y_true, y_pred, [0.0, 0.0, 1.0, 1.0])
        assert result["recall"] == 0.0

    def test_pr_auc_range(self) -> None:
        from codesentra_ml.metrics import pr_auc

        y_true = [1, 0, 1, 0, 1]
        scores = [0.9, 0.1, 0.8, 0.3, 0.7]
        auc = pr_auc(y_true, scores)
        assert 0.0 <= auc <= 1.0

    def test_heuristic_baseline(self) -> None:
        from codesentra_ml.metrics import heuristic_baseline_predict

        X = [
            [1, 5, 2, 50.0, 0, 1, 0],  # static_overlap=50 → selected
            [1, 5, 2, 0.0, 0, 1, 0],   # static_overlap=0  → not selected
        ]
        preds = heuristic_baseline_predict(X, static_overlap_col=3)
        assert preds == [1, 0]


# ---------------------------------------------------------------------------
# Model I/O tests
# ---------------------------------------------------------------------------


class TestModelIO:
    def test_save_and_load_roundtrip(self, tmp_path: Path) -> None:
        from codesentra_ml.forest import RandomForest
        from codesentra_ml.model_io import save_model, load_model

        X = [[float(i), float(i % 2)] for i in range(50)]
        y = [i % 2 for i in range(50)]
        rf = RandomForest(n_estimators=5, random_seed=1)
        rf.fit(X, y)
        path = tmp_path / "model.json"
        save_model(rf, {"test": True}, path)
        rf2, meta = load_model(path)
        assert meta["test"] is True
        assert rf.predict(X) == rf2.predict(X)

    def test_overwrite_guard(self, tmp_path: Path) -> None:
        from codesentra_ml.forest import RandomForest
        from codesentra_ml.model_io import save_model

        X = [[1.0, 0.0]] * 10
        y = [0] * 5 + [1] * 5
        rf = RandomForest(n_estimators=3, random_seed=1)
        rf.fit(X, y)
        path = tmp_path / "model.json"
        save_model(rf, {}, path)
        with pytest.raises(FileExistsError):
            save_model(rf, {}, path, overwrite=False)

    def test_load_missing_file_raises(self, tmp_path: Path) -> None:
        from codesentra_ml.model_io import load_model

        with pytest.raises(FileNotFoundError):
            load_model(tmp_path / "missing.json")


# ---------------------------------------------------------------------------
# Prediction tests (including fallback behaviour)
# ---------------------------------------------------------------------------


class TestPrediction:
    def _candidates(self) -> list[dict]:
        return [
            {
                "test_id": "tests/test_signer.py::test_sign",
                "changed_files_count": 1,
                "lines_added": 10,
                "lines_deleted": 2,
                "static_import_overlap_pct": 100.0,
                "changed_module_paths": ["src/itsdangerous/signer.py"],
            },
            {
                "test_id": "tests/test_encoding.py::test_encode",
                "changed_files_count": 1,
                "lines_added": 10,
                "lines_deleted": 2,
                "static_import_overlap_pct": 0.0,
            },
        ]

    def test_fallback_heuristic_when_no_model(self, tmp_path: Path) -> None:
        from codesentra_ml.predict import predict

        result = predict(self._candidates(), model_path=tmp_path / "nonexistent.json")
        assert result.model_used == "heuristic"
        assert len(result.predictions) == 2
        # The 100% import-overlap test should score higher
        preds_by_id = {p["test_id"]: p for p in result.predictions}
        assert preds_by_id["tests/test_signer.py::test_sign"]["score"] > 0
        assert preds_by_id["tests/test_encoding.py::test_encode"]["score"] == 0.0

    def test_predictions_sorted_by_score(self, tmp_path: Path) -> None:
        from codesentra_ml.predict import predict

        result = predict(self._candidates(), model_path=tmp_path / "nonexistent.json")
        scores = [p["score"] for p in result.predictions]
        assert scores == sorted(scores, reverse=True)

    def test_confidence_labels_present(self, tmp_path: Path) -> None:
        from codesentra_ml.predict import predict

        result = predict(self._candidates(), model_path=tmp_path / "nonexistent.json")
        for pred in result.predictions:
            assert pred["confidence"] in {"high", "medium", "low", "heuristic"}

    def test_trained_model_predict(self, tmp_path: Path) -> None:
        """Train a tiny model and ensure predictions are returned from it."""
        from codesentra_ml.forest import RandomForest
        from codesentra_ml.model_io import save_model
        from codesentra_ml.predict import predict

        X = [[float(i % 3), float(i % 5)] for i in range(60)]
        y = [i % 2 for i in range(60)]
        rf = RandomForest(n_estimators=5, random_seed=1)
        rf.fit(X, y)
        model_path = tmp_path / "model.json"
        save_model(rf, {"limitations": ["test model"]}, model_path)

        result = predict(self._candidates(), model_path=model_path)
        assert result.model_used.startswith("random_forest")
        assert len(result.predictions) == 2

    def test_to_dict_structure(self, tmp_path: Path) -> None:
        from codesentra_ml.predict import predict

        result = predict(self._candidates(), model_path=tmp_path / "none.json")
        d = result.to_dict()
        assert "model_used" in d
        assert "label_meaning" in d
        assert "predictions" in d
        assert "warnings" in d
        assert "data_limitations" in d

    def test_filter_by_label_source_keeps_targets_separate(self, tmp_path: Path) -> None:
        from codesentra_ml.validate import filter_by_label_source, load_csv

        r1 = _row("c1", "t1", "relevant")
        r1["label_source"] = "runtime_coverage"
        r2 = _row("c2", "t2", "relevant")
        r2["label_source"] = "regression_test"
        path = _make_csv([r1, r2], tmp_path / "mixed.csv")
        rows, _ = load_csv(path)
        cov = filter_by_label_source(rows, "runtime_coverage")
        reg = filter_by_label_source(rows, "regression_test")
        assert len(cov) == 1 and cov[0]["change_id"] == "c1"
        assert len(reg) == 1 and reg[0]["change_id"] == "c2"

    def test_grouped_k_fold_no_group_leakage(self) -> None:
        from codesentra_ml.split import grouped_k_fold

        X = [[float(i)] for i in range(30)]
        y = [i % 2 for i in range(30)]
        groups = [f"g{i // 3}" for i in range(30)]  # 10 groups
        folds = grouped_k_fold(X, y, groups, k=5, seed=42)
        assert len(folds) == 5
        seen_val = set()
        for _xtr, _ytr, _xte, _yte, val_groups in folds:
            assert not (seen_val & set(val_groups))
            seen_val.update(val_groups)
        assert len(seen_val) == 10

    def test_defect_risk_heuristic_fallback(self, tmp_path: Path) -> None:
        from codesentra_ml.defect_risk import predict_defect_risk

        res = predict_defect_risk(
            [{"commit_id": "abc", "nfiles": 2, "la": 100, "ld": 50}],
            model_path=tmp_path / "missing.json",
        )
        assert res["model_used"] == "heuristic"
        assert res["predictions"][0]["commit_id"] == "abc"
        assert 0.0 <= res["predictions"][0]["risk_score"] <= 1.0
