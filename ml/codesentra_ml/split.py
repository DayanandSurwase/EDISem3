"""Grouped train/test splitting and K-fold grouped CV.

Every row belonging to the same group (e.g. `change_id` or `repo_id`)
stays in the same split so related rows never leak across train and test.
"""

from __future__ import annotations

import random


def grouped_split(
    X: list[list[float]],
    y: list[int],
    change_ids: list[str],
    test_fraction: float = 0.3,
    seed: int = 42,
) -> tuple[
    list[list[float]],
    list[int],
    list[list[float]],
    list[int],
    list[str],
    list[str],
]:
    """Split by group so no group spans both train and test sets."""
    unique_groups = list(dict.fromkeys(change_ids))
    if len(unique_groups) < 3:
        raise ValueError(
            f"Cannot create a meaningful grouped split: only {len(unique_groups)} unique change_id(s). "
            "Collect data from more independent changes before evaluating."
        )

    rng = random.Random(seed)
    shuffled = unique_groups[:]
    rng.shuffle(shuffled)

    n_test = max(1, round(len(shuffled) * test_fraction))
    test_groups = set(shuffled[:n_test])

    X_train, y_train, train_cids = [], [], []
    X_test, y_test, test_cids = [], [], []

    for xi, yi, cid in zip(X, y, change_ids):
        if cid in test_groups:
            X_test.append(xi)
            y_test.append(yi)
            test_cids.append(cid)
        else:
            X_train.append(xi)
            y_train.append(yi)
            train_cids.append(cid)

    return X_train, y_train, X_test, y_test, test_cids, train_cids


def leave_one_group_out(
    X: list[list[float]],
    y: list[int],
    change_ids: list[str],
) -> list[tuple[list[list[float]], list[int], list[list[float]], list[int], str]]:
    """Generate leave-one-group-out folds."""
    unique_groups = list(dict.fromkeys(change_ids))
    folds = []
    for held_out in unique_groups:
        X_tr, y_tr, X_te, y_te = [], [], [], []
        for xi, yi, cid in zip(X, y, change_ids):
            if cid == held_out:
                X_te.append(xi)
                y_te.append(yi)
            else:
                X_tr.append(xi)
                y_tr.append(yi)
        folds.append((X_tr, y_tr, X_te, y_te, held_out))
    return folds


def grouped_k_fold(
    X: list[list[float]],
    y: list[int],
    groups: list[str],
    k: int = 5,
    seed: int = 42,
) -> list[tuple[list[list[float]], list[int], list[list[float]], list[int], list[str]]]:
    """Generate K grouped folds so each group appears in exactly one validation fold."""
    unique_groups = list(dict.fromkeys(groups))
    if len(unique_groups) < k:
        k = len(unique_groups)
    rng = random.Random(seed)
    shuffled = unique_groups[:]
    rng.shuffle(shuffled)

    buckets: list[set[str]] = [set() for _ in range(k)]
    for idx, grp in enumerate(shuffled):
        buckets[idx % k].add(grp)

    folds = []
    for val_groups in buckets:
        X_tr, y_tr, X_te, y_te = [], [], [], []
        for xi, yi, grp in zip(X, y, groups):
            if grp in val_groups:
                X_te.append(xi)
                y_te.append(yi)
            else:
                X_tr.append(xi)
                y_tr.append(yi)
        folds.append((X_tr, y_tr, X_te, y_te, sorted(val_groups)))
    return folds
