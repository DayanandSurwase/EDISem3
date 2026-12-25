# CodeSentra ML — Phase 2 (Expanded Multi-Dataset)

This folder contains the CodeSentra ML package for **test selection** (both regression-failure prediction and direct line-coverage prediction) and **commit defect risk** prediction.

## Datasets

| Dataset | Task / Target | Rows / Commits | Groups / Repos | Label Source |
|---|---|---|---|---|
| `westermo_records.csv` (from Westermo Test Results Dataset) | Regression / CI failure | 34,878 (600 sessions) | 600 sessions across 6 test systems | `regression_test` |
| `defects4j_records.csv` (from Defects4J metadata) | Real bug-revealing tests | 59,788 | 854 bugs across 17 Java projects | `regression_test` |
| `itsdangerous_pilot_records.csv` | Direct Python line coverage | 3,267 (2,079 supervised) | 7 supervised changes (Python) | `runtime_coverage` |
| `pluggy_records.csv` | Direct Python line coverage | 2,973 | 14 changes (Python) | `runtime_coverage` |
| `dotenv_records.csv` | Direct Python line coverage | 4,747 (4,251 supervised) | 17 supervised changes (Python) | `runtime_coverage` |
| `external/git_jit_defects/commits.parquet` | Commit JIT defect risk | 360,463 commits | 48 open-source repos (C/C++, Rust, Go, Python, TS/JS) | SZZ `y` (11.7% bug-inducing) |

> **Label meanings are kept strictly separate.** `regression_test` (Westermo + Defects4J), `runtime_coverage` (Python repos), and commit-level `git-jit-defects` are never mixed into a single target.
>
> **Note on RTPTorrent v1.1:** The Zenodo archive (`rtp-torrent-v11.zip`) is a single 4.78 GB download and was not downloaded; Westermo + Defects4J + multi-repo Python + git-jit-defects already provide multi-domain coverage and real regression-failure labels.

## Trained models & measured grouped-CV results

### 1. Regression Test Selection (`ml/models/rf_regression_model.json`)
- **Data:** 94,240 supervised rows across 1,450 independent changes and 23 repositories/systems (`Westermo` + `Defects4J`).
- **Evaluation:** 5-fold grouped CV (by `change_id`):
  - **Random Forest:** Precision = `0.0817`, Recall = `0.6550`, F1 = `0.1452`, PR-AUC = `0.2593` (~11.7× above 2.2% positive base rate)
  - **Heuristic baseline** (`static_import_overlap_pct > 0`): Precision = `0.0444`, Recall = `0.5034`, F1 = `0.0817`
  - **Top features:** `static_import_overlap_pct` (`0.250`), `prior_test_failure_rate` (`0.231`), `prior_test_failures` (`0.197`), `prior_test_runs` (`0.130`), `prior_test_duration_ms` (`0.095`).

### 2. Direct Python Line Coverage (`ml/models/rf_coverage_model.json`, also `rf_model.json`)
- **Data:** 9,303 supervised rows across 38 changes and 3 Python repositories (`itsdangerous`, `pluggy`, `python-dotenv`).
- **Evaluation:** 5-fold grouped CV (by `change_id`):
  - **Random Forest:** Precision = `0.5491`, Recall = `0.4535`, F1 = `0.4968`, PR-AUC = `0.5681`
  - **Heuristic baseline:** Precision = `0.4664`, Recall = `0.5133`, F1 = `0.4888`

### 3. Commit JIT Defect Risk (`ml/models/defect_risk_model.json`)
- **Data:** 360,463 commits across 48 repositories (`git-jit-defects`).
- **Evaluation:** 5-fold **unseen-repository** `GroupKFold`:
  - **Random Forest:** PR-AUC = `0.4183`, ROC-AUC = `0.8336`, F1 = `0.4239`
  - **Lines-Added Baseline:** PR-AUC = `0.3076`, ROC-AUC = `0.7784`

## Commands

```bash
cd ml

# Train both test-selection models (regression + coverage)
PYTHONPATH=$(pwd) ../backend/.venv/bin/python -m codesentra_ml train-all --overwrite

# Train the JIT commit defect risk model
PYTHONPATH=$(pwd) ../backend/.venv/bin/python -m codesentra_ml train-risk --overwrite

# Predict test relevance (target: regression or coverage)
PYTHONPATH=$(pwd) ../backend/.venv/bin/python -m codesentra_ml predict \
  --target regression \
  --test-ids "tests/test_signer.py::test_sign" \
  --changed-files-count 2 --lines-added 14 --lines-deleted 15 --static-overlap 80.0

# Predict commit defect risk
PYTHONPATH=$(pwd) ../backend/.venv/bin/python -m codesentra_ml predict-risk \
  --nfiles 5 --la 180 --ld 45 --hunks 12 --ndirs 3 --nexts 2

# Run unit tests
PYTHONPATH=$(pwd) ../backend/.venv/bin/pytest tests/ -v
```

## Backend API endpoints

- `POST /api/ml/predict` — supports `"target": "regression" | "coverage"`, plus optional `prior_test_runs`, `prior_test_failures`, `prior_test_duration_ms`, `base_coverage_overlap_pct`, `dependency_distance`.
- `POST /api/ml/risk` — predicts commit defect risk (`risk_score`, `risk_level`) from diff metrics.
