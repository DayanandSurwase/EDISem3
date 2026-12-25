"""ML prediction and defect risk endpoints for the CodeSentra backend.

POST /api/ml/predict
  Accept a list of change/test candidate dicts and target ('coverage' or 'regression'),
  return ranked test predictions with confidence and limitations.

POST /api/ml/risk
  Accept commit/diff metrics and return JIT defect-risk score trained on
  git-jit-defects (360,463 commits across 48 repositories).

Authentication: bearer token (same as other protected routes).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.dependencies import CurrentUser

_ML_ROOT = Path(__file__).resolve().parents[4] / "ml"
if str(_ML_ROOT) not in sys.path:
    sys.path.insert(0, str(_ML_ROOT))

try:
    from codesentra_ml.defect_risk import predict_defect_risk as ml_predict_risk
    from codesentra_ml.predict import predict as ml_predict

    _ML_AVAILABLE = True
except ImportError as _err:
    _ML_AVAILABLE = False
    _ML_IMPORT_ERROR = str(_err)


router = APIRouter()


class CandidateIn(BaseModel):
    """One change/test candidate pair for prediction."""

    test_id: str = Field(..., min_length=1, max_length=500, description="Stable test identifier.")
    changed_files_count: int = Field(..., ge=0)
    lines_added: int = Field(..., ge=0)
    lines_deleted: int = Field(..., ge=0)
    static_import_overlap_pct: float = Field(0.0, ge=0.0, le=100.0)
    base_coverage_overlap_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    dependency_distance: float | None = Field(default=None, ge=-1.0)
    prior_test_runs: int | None = Field(default=None, ge=0)
    prior_test_failures: int | None = Field(default=None, ge=0)
    prior_test_duration_ms: float | None = Field(default=None, ge=0.0)
    changed_module_paths: list[str] = Field(
        default_factory=list,
        description="Relative paths of changed source files, for name-overlap computation.",
    )


class PredictRequest(BaseModel):
    candidates: list[CandidateIn] = Field(..., min_length=1, max_length=500)
    threshold: float = Field(0.5, ge=0.0, le=1.0, description="Score threshold for binary selection.")
    target: Literal["coverage", "regression"] = Field(
        "coverage",
        description="Prediction target: 'coverage' (direct line coverage) or 'regression' (CI failure / bug-revealing).",
    )


class PredictionOut(BaseModel):
    test_id: str
    score: float
    selected: bool
    confidence: str


class PredictResponse(BaseModel):
    model_used: str
    label_meaning: str
    predictions: list[PredictionOut]
    warnings: list[str]
    data_limitations: list[str]


class CommitRiskIn(BaseModel):
    commit_id: str = Field(default="pending", max_length=100)
    nfiles: int = Field(..., ge=0)
    la: int = Field(..., ge=0, description="Lines added")
    ld: int = Field(..., ge=0, description="Lines deleted")
    hunks: int = Field(default=1, ge=0)
    ndirs: int = Field(default=1, ge=0)
    nexts: int = Field(default=1, ge=0)
    test_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    a_prior_n: int | None = Field(default=None, ge=0)
    a_prior_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    a_days: float | None = Field(default=None, ge=0.0)
    msg_len: int | None = Field(default=None, ge=0)
    msg_ref: int | None = Field(default=None, ge=0, le=1)


class RiskRequest(BaseModel):
    commits: list[CommitRiskIn] = Field(..., min_length=1, max_length=100)


class RiskOut(BaseModel):
    commit_id: str
    risk_score: float
    risk_level: str


class RiskResponse(BaseModel):
    model_used: str
    predictions: list[RiskOut]
    data_limitations: list[str]


def _ensure_ml() -> None:
    if not _ML_AVAILABLE:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The ML package could not be loaded. "
                "Ensure the ml/ directory is on PYTHONPATH and all dependencies are installed."
            ),
        )


@router.post("/predict", response_model=PredictResponse)
def predict_tests(
    payload: PredictRequest,
    _user: CurrentUser,
) -> dict[str, Any]:
    """Rank candidate tests by predicted relevance for a code change."""
    _ensure_ml()
    candidate_dicts = [c.model_dump() for c in payload.candidates]
    result = ml_predict(candidate_dicts, threshold=payload.threshold, target=payload.target)
    return result.to_dict()


@router.post("/risk", response_model=RiskResponse)
def predict_commit_risk(
    payload: RiskRequest,
    _user: CurrentUser,
) -> dict[str, Any]:
    """Predict JIT defect risk for one or more code changes/commits."""
    _ensure_ml()
    return ml_predict_risk([c.model_dump() for c in payload.commits])
