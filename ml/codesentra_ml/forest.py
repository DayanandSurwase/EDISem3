"""Pure-Python Random Forest classifier.

Implements a standard CART decision tree and bagged Random Forest that is
compatible with the project's stdlib-only constraint (no scikit-learn).

This implementation is correct and reproducible but is not optimised for
large datasets.  For production use with tens of thousands of rows it
should be replaced with scikit-learn once available.
"""

from __future__ import annotations

import math
import random
from typing import Any


# ---------------------------------------------------------------------------
# Decision tree
# ---------------------------------------------------------------------------


class _Node:
    """A single node in a decision tree."""

    __slots__ = (
        "feature_index",
        "threshold",
        "left",
        "right",
        "is_leaf",
        "prediction",
        "class_counts",
    )

    def __init__(self) -> None:
        self.feature_index: int = -1
        self.threshold: float = 0.0
        self.left: "_Node | None" = None
        self.right: "_Node | None" = None
        self.is_leaf: bool = False
        self.prediction: int = 0
        self.class_counts: dict[int, int] = {}


def _gini(labels: list[int]) -> float:
    """Gini impurity of a list of binary labels."""
    n = len(labels)
    if n == 0:
        return 0.0
    pos = sum(labels)
    neg = n - pos
    return 1.0 - (pos / n) ** 2 - (neg / n) ** 2


def _best_split(
    X: list[list[float]],
    y: list[int],
    feature_indices: list[int],
) -> tuple[int, float, float]:
    """Return (best_feature_index, best_threshold, best_gini) for a set of features."""
    best_gini = math.inf
    best_fi = -1
    best_threshold = 0.0
    n = len(y)

    for fi in feature_indices:
        values = sorted({row[fi] for row in X})
        thresholds = [(values[i] + values[i + 1]) / 2 for i in range(len(values) - 1)]
        if not thresholds:
            thresholds = values  # single unique value → no informative split, but try

        for threshold in thresholds:
            left_y = [y[i] for i in range(n) if X[i][fi] <= threshold]
            right_y = [y[i] for i in range(n) if X[i][fi] > threshold]
            if not left_y or not right_y:
                continue
            weighted_gini = (len(left_y) * _gini(left_y) + len(right_y) * _gini(right_y)) / n
            if weighted_gini < best_gini:
                best_gini = weighted_gini
                best_fi = fi
                best_threshold = threshold

    return best_fi, best_threshold, best_gini


def _majority(y: list[int]) -> int:
    """Majority class; ties go to 1 (relevant)."""
    pos = sum(y)
    return 1 if pos >= len(y) - pos else 0


def _build_tree(
    X: list[list[float]],
    y: list[int],
    max_depth: int,
    min_samples_split: int,
    max_features: int,
    rng: random.Random,
    depth: int = 0,
) -> _Node:
    node = _Node()
    counts = {0: y.count(0), 1: y.count(1)}
    node.class_counts = counts
    node.prediction = _majority(y)

    if (
        depth >= max_depth
        or len(y) < min_samples_split
        or len(set(y)) == 1
    ):
        node.is_leaf = True
        return node

    n_features = len(X[0])
    feature_indices = rng.sample(range(n_features), min(max_features, n_features))

    fi, threshold, gini = _best_split(X, y, feature_indices)

    if fi == -1 or gini >= _gini(y) - 1e-10:
        node.is_leaf = True
        return node

    left_mask = [X[i][fi] <= threshold for i in range(len(y))]
    X_left = [X[i] for i in range(len(y)) if left_mask[i]]
    y_left = [y[i] for i in range(len(y)) if left_mask[i]]
    X_right = [X[i] for i in range(len(y)) if not left_mask[i]]
    y_right = [y[i] for i in range(len(y)) if not left_mask[i]]

    if not X_left or not X_right:
        node.is_leaf = True
        return node

    node.feature_index = fi
    node.threshold = threshold
    node.left = _build_tree(X_left, y_left, max_depth, min_samples_split, max_features, rng, depth + 1)
    node.right = _build_tree(X_right, y_right, max_depth, min_samples_split, max_features, rng, depth + 1)
    return node


def _predict_tree(node: _Node, row: list[float]) -> tuple[int, float]:
    """Return (class, probability_of_1) from a single tree."""
    if node.is_leaf:
        total = sum(node.class_counts.values())
        prob = node.class_counts.get(1, 0) / total if total > 0 else 0.5
        return node.prediction, prob
    if row[node.feature_index] <= node.threshold:
        return _predict_tree(node.left, row)  # type: ignore[arg-type]
    return _predict_tree(node.right, row)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Random Forest
# ---------------------------------------------------------------------------


class RandomForest:
    """Binary Random Forest classifier (pure Python).

    Parameters
    ----------
    n_estimators : number of trees.
    max_depth : maximum tree depth.
    min_samples_split : minimum samples to attempt a split.
    max_features : features to sample at each split (None → sqrt of total).
    class_weight : None, 'balanced', or {0: w0, 1: w1}.
    random_seed : reproducibility seed.
    """

    def __init__(
        self,
        n_estimators: int = 100,
        max_depth: int = 8,
        min_samples_split: int = 4,
        max_features: int | None = None,
        class_weight: str | dict[int, float] | None = "balanced",
        random_seed: int = 42,
    ) -> None:
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.min_samples_split = min_samples_split
        self.max_features = max_features
        self.class_weight = class_weight
        self.random_seed = random_seed
        self._trees: list[_Node] = []
        self._n_features: int = 0

    # ------------------------------------------------------------------
    # Fit
    # ------------------------------------------------------------------

    def fit(self, X: list[list[float]], y: list[int]) -> "RandomForest":
        """Train the forest.  Modifies self in place and returns self."""
        if not X:
            raise ValueError("X must not be empty.")
        self._n_features = len(X[0])
        mf = self.max_features or max(1, int(math.sqrt(self._n_features)))

        # Class weights for sampling
        weights = self._compute_weights(y)

        rng = random.Random(self.random_seed)
        self._trees = []
        n = len(y)

        for _ in range(self.n_estimators):
            # Weighted bootstrap sample
            indices = rng.choices(range(n), weights=weights, k=n)
            X_boot = [X[i] for i in indices]
            y_boot = [y[i] for i in indices]
            tree = _build_tree(X_boot, y_boot, self.max_depth, self.min_samples_split, mf, rng)
            self._trees.append(tree)
        return self

    def _compute_weights(self, y: list[int]) -> list[float]:
        n = len(y)
        pos = sum(y)
        neg = n - pos
        if self.class_weight == "balanced" and pos > 0 and neg > 0:
            w1 = n / (2 * pos)
            w0 = n / (2 * neg)
            return [w1 if yi == 1 else w0 for yi in y]
        if isinstance(self.class_weight, dict):
            return [float(self.class_weight.get(yi, 1.0)) for yi in y]
        return [1.0] * n

    # ------------------------------------------------------------------
    # Predict
    # ------------------------------------------------------------------

    def predict_proba(self, X: list[list[float]]) -> list[float]:
        """Return probability of class 1 (relevant) for each row."""
        if not self._trees:
            raise RuntimeError("Model has not been fitted yet.")
        result = []
        for row in X:
            probs = [_predict_tree(tree, row)[1] for tree in self._trees]
            result.append(sum(probs) / len(probs))
        return result

    def predict(self, X: list[list[float]], threshold: float = 0.5) -> list[int]:
        """Return binary predictions at the given probability threshold."""
        return [1 if p >= threshold else 0 for p in self.predict_proba(X)]

    # ------------------------------------------------------------------
    # Feature importance (mean decrease impurity approximation)
    # ------------------------------------------------------------------

    def feature_importances(self) -> list[float]:
        """Return normalised impurity-based feature importances."""
        totals = [0.0] * self._n_features

        def _walk(node: _Node) -> None:
            if node.is_leaf:
                return
            fi = node.feature_index
            left_n = sum(node.left.class_counts.values()) if node.left else 0
            right_n = sum(node.right.class_counts.values()) if node.right else 0
            parent_n = left_n + right_n
            if parent_n == 0:
                return
            parent_gini = _gini(
                [1] * node.class_counts.get(1, 0) + [0] * node.class_counts.get(0, 0)
            )
            left_gini = _gini(
                [1] * (node.left.class_counts.get(1, 0) if node.left else 0)
                + [0] * (node.left.class_counts.get(0, 0) if node.left else 0)
            )
            right_gini = _gini(
                [1] * (node.right.class_counts.get(1, 0) if node.right else 0)
                + [0] * (node.right.class_counts.get(0, 0) if node.right else 0)
            )
            gain = parent_gini - (left_n / parent_n) * left_gini - (right_n / parent_n) * right_gini
            totals[fi] += gain * parent_n
            if node.left:
                _walk(node.left)
            if node.right:
                _walk(node.right)

        for tree in self._trees:
            _walk(tree)

        total = sum(totals)
        if total == 0:
            return [0.0] * self._n_features
        return [t / total for t in totals]

    # ------------------------------------------------------------------
    # Serialisation helpers (used by model_io.py)
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialise the forest to a plain-Python dict."""
        return {
            "n_estimators": self.n_estimators,
            "max_depth": self.max_depth,
            "min_samples_split": self.min_samples_split,
            "max_features": self.max_features,
            "class_weight": self.class_weight,
            "random_seed": self.random_seed,
            "n_features": self._n_features,
            "trees": [_node_to_dict(t) for t in self._trees],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RandomForest":
        """Reconstruct a forest from a serialised dict."""
        rf = cls(
            n_estimators=data["n_estimators"],
            max_depth=data["max_depth"],
            min_samples_split=data["min_samples_split"],
            max_features=data["max_features"],
            class_weight=data["class_weight"],
            random_seed=data["random_seed"],
        )
        rf._n_features = data["n_features"]
        rf._trees = [_node_from_dict(t) for t in data["trees"]]
        return rf


def _node_to_dict(node: _Node) -> dict[str, Any]:
    return {
        "fi": node.feature_index,
        "th": node.threshold,
        "leaf": node.is_leaf,
        "pred": node.prediction,
        "counts": node.class_counts,
        "left": _node_to_dict(node.left) if node.left else None,
        "right": _node_to_dict(node.right) if node.right else None,
    }


def _node_from_dict(d: dict[str, Any]) -> _Node:
    node = _Node()
    node.feature_index = d["fi"]
    node.threshold = d["th"]
    node.is_leaf = d["leaf"]
    node.prediction = d["pred"]
    node.class_counts = {int(k): v for k, v in d["counts"].items()}
    node.left = _node_from_dict(d["left"]) if d["left"] else None
    node.right = _node_from_dict(d["right"]) if d["right"] else None
    return node
