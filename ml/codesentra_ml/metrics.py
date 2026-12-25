"""Evaluation metrics and baselines for CodeSentra ML.

Division-by-zero cases return 0.0 and are flagged under 'warnings'.
"""

from __future__ import annotations

import math


def confusion_matrix(y_true: list[int], y_pred: list[int]) -> dict[str, int]:
    """Return TP, FP, TN, FN."""
    tp = sum(1 for a, p in zip(y_true, y_pred) if a == 1 and p == 1)
    fp = sum(1 for a, p in zip(y_true, y_pred) if a == 0 and p == 1)
    tn = sum(1 for a, p in zip(y_true, y_pred) if a == 0 and p == 0)
    fn = sum(1 for a, p in zip(y_true, y_pred) if a == 1 and p == 0)
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn}


def precision(tp: int, fp: int) -> float:
    return tp / (tp + fp) if (tp + fp) > 0 else 0.0


def recall(tp: int, fn: int) -> float:
    return tp / (tp + fn) if (tp + fn) > 0 else 0.0


def f1(prec: float, rec: float) -> float:
    return 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0


def pr_auc(y_true: list[int], y_scores: list[float]) -> float:
    """Area under the precision-recall curve (trapezoidal / average precision)."""
    if not any(y_true):
        return 0.0
    try:
        from sklearn.metrics import average_precision_score

        return float(average_precision_score(y_true, y_scores))
    except ImportError:
        pass

    pairs = sorted(zip(y_scores, y_true), key=lambda t: -t[0])
    precisions = []
    recalls = []
    tp = 0
    fp = 0
    total_pos = sum(y_true)
    for _score, label in pairs:
        if label == 1:
            tp += 1
        else:
            fp += 1
        precisions.append(tp / (tp + fp))
        recalls.append(tp / total_pos)

    area = 0.0
    for i in range(1, len(recalls)):
        area += (recalls[i] - recalls[i - 1]) * (precisions[i] + precisions[i - 1]) / 2
    return abs(area)


def evaluate(
    y_true: list[int],
    y_pred: list[int],
    y_scores: list[float],
    threshold: float = 0.5,
) -> dict[str, object]:
    """Return a comprehensive evaluation dict."""
    warnings: list[str] = []
    if not y_true:
        return {"error": "No examples to evaluate.", "warnings": warnings}

    cm = confusion_matrix(y_true, y_pred)
    p = precision(cm["tp"], cm["fp"])
    r = recall(cm["tp"], cm["fn"])
    f = f1(p, r)
    auc = pr_auc(y_true, y_scores)

    n_pos = sum(y_true)
    n_neg = len(y_true) - n_pos
    if n_pos == 0:
        warnings.append("No positive (relevant) examples in the evaluation set.")
    if n_neg == 0:
        warnings.append("No negative (not_relevant) examples in the evaluation set.")

    accuracy = (cm["tp"] + cm["tn"]) / len(y_true)

    return {
        "threshold": threshold,
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(f, 4),
        "pr_auc": round(auc, 4),
        "accuracy": round(accuracy, 4),
        "confusion_matrix": cm,
        "n_examples": len(y_true),
        "n_positive": n_pos,
        "n_negative": n_neg,
        "warnings": warnings,
    }


def heuristic_baseline_predict(X: list[list[float]], static_overlap_col: int = 9) -> list[int]:
    """Predict 'relevant' when static_import_overlap_pct > 0."""
    preds = []
    for row in X:
        val = row[static_overlap_col] if static_overlap_col < len(row) else 0.0
        preds.append(1 if (not math.isnan(val) and val > 0) else 0)
    return preds
