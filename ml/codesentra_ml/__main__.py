"""Command-line entry point for the CodeSentra ML package.

Usage:
    python -m codesentra_ml train [--data PATH ...] [--model PATH] [--overwrite]
    python -m codesentra_ml train-all [--overwrite]
    python -m codesentra_ml train-risk [--overwrite]
    python -m codesentra_ml audit [--data PATH ...]
    python -m codesentra_ml predict --test-ids ID... [--target coverage|regression]
    python -m codesentra_ml info [--model PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .defect_risk import predict_defect_risk, train_defect_risk
from .model_io import _DEFAULT_MODEL_PATH, artifact_exists, load_model
from .predict import predict
from .train import _DEFAULT_DATA_PATH, train, train_all_models
from .validate import audit as audit_data
from .validate import load_multiple_csvs


def cmd_train(args: argparse.Namespace) -> int:
    try:
        data_paths = [Path(p) for p in args.data] if args.data else None
        result = train(
            data_path=data_paths,
            model_path=Path(args.model) if args.model else None,
            label_source_filter=args.label_source,
            n_estimators=args.n_estimators,
            max_depth=args.max_depth,
            random_seed=args.seed,
            overwrite=args.overwrite,
            verbose=True,
        )
        print(f"\nTraining complete. Artifact saved to: {result['artifact']}")
    except (ValueError, FileExistsError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_train_all(args: argparse.Namespace) -> int:
    try:
        res = train_all_models(overwrite=args.overwrite, verbose=True)
        print("\nTrained models:", list(res.keys()))
    except (ValueError, FileExistsError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_train_risk(args: argparse.Namespace) -> int:
    try:
        res = train_defect_risk(overwrite=args.overwrite, verbose=True)
        print(f"\nDefect risk model saved to: {res['artifact']}")
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    paths = [Path(p) for p in args.data] if args.data else [_DEFAULT_DATA_PATH]
    rows, errors = load_multiple_csvs(paths)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    report = audit_data(rows)
    print(json.dumps(report, indent=2))
    return 0


def cmd_predict(args: argparse.Namespace) -> int:
    candidates = []
    for test_id in args.test_ids:
        cand: dict = {
            "test_id": test_id,
            "changed_files_count": args.changed_files_count,
            "lines_added": args.lines_added,
            "lines_deleted": args.lines_deleted,
            "static_import_overlap_pct": args.static_overlap,
        }
        if args.changed_modules:
            cand["changed_module_paths"] = args.changed_modules
        candidates.append(cand)

    model_path = Path(args.model) if args.model else None
    result = predict(
        candidates,
        model_path=model_path,
        threshold=args.threshold,
        target=args.target,
    )

    print(json.dumps(result.to_dict(), indent=2))
    if result.warnings:
        for w in result.warnings:
            print(f"WARNING: {w}", file=sys.stderr)
    return 0


def cmd_predict_risk(args: argparse.Namespace) -> int:
    res = predict_defect_risk(
        [
            {
                "commit_id": args.commit_id,
                "nfiles": args.nfiles,
                "la": args.la,
                "ld": args.ld,
                "hunks": args.hunks,
                "ndirs": args.ndirs,
                "nexts": args.nexts,
                "test_ratio": args.test_ratio,
            }
        ]
    )
    print(json.dumps(res, indent=2))
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    path = Path(args.model) if args.model else _DEFAULT_MODEL_PATH
    if not artifact_exists(path):
        print(f"No model artifact at {path}. Run `train` first.", file=sys.stderr)
        return 1
    _, meta = load_model(path)
    print(json.dumps(meta, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="codesentra_ml",
        description="CodeSentra ML — test selection and commit defect risk.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_train = sub.add_parser("train", help="Train a Random Forest test-selection model.")
    p_train.add_argument("--data", nargs="+", metavar="PATH")
    p_train.add_argument("--model", metavar="PATH")
    p_train.add_argument("--label-source", metavar="SOURCE")
    p_train.add_argument("--n-estimators", type=int, default=100)
    p_train.add_argument("--max-depth", type=int, default=10)
    p_train.add_argument("--seed", type=int, default=42)
    p_train.add_argument("--overwrite", action="store_true")

    p_all = sub.add_parser("train-all", help="Train both regression and coverage models.")
    p_all.add_argument("--overwrite", action="store_true")

    p_risk = sub.add_parser("train-risk", help="Train the JIT commit defect risk model.")
    p_risk.add_argument("--overwrite", action="store_true")

    p_audit = sub.add_parser("audit", help="Audit training data quality.")
    p_audit.add_argument("--data", nargs="+", metavar="PATH")

    p_predict = sub.add_parser("predict", help="Predict test relevance for a code change.")
    p_predict.add_argument("--test-ids", nargs="+", required=True, metavar="ID")
    p_predict.add_argument("--model", metavar="PATH")
    p_predict.add_argument("--target", choices=["coverage", "regression"], default="coverage")
    p_predict.add_argument("--threshold", type=float, default=0.5)
    p_predict.add_argument("--changed-files-count", type=int, default=1)
    p_predict.add_argument("--lines-added", type=int, default=10)
    p_predict.add_argument("--lines-deleted", type=int, default=0)
    p_predict.add_argument("--static-overlap", type=float, default=0.0)
    p_predict.add_argument("--changed-modules", nargs="*", metavar="PATH")

    p_prisk = sub.add_parser("predict-risk", help="Predict commit defect risk.")
    p_prisk.add_argument("--commit-id", default="pending")
    p_prisk.add_argument("--nfiles", type=int, default=1)
    p_prisk.add_argument("--la", type=int, default=10)
    p_prisk.add_argument("--ld", type=int, default=0)
    p_prisk.add_argument("--hunks", type=int, default=1)
    p_prisk.add_argument("--ndirs", type=int, default=1)
    p_prisk.add_argument("--nexts", type=int, default=1)
    p_prisk.add_argument("--test-ratio", type=float, default=0.0)

    p_info = sub.add_parser("info", help="Print model artifact metadata.")
    p_info.add_argument("--model", metavar="PATH")

    args = parser.parse_args()
    dispatch = {
        "train": cmd_train,
        "train-all": cmd_train_all,
        "train-risk": cmd_train_risk,
        "audit": cmd_audit,
        "predict": cmd_predict,
        "predict-risk": cmd_predict_risk,
        "info": cmd_info,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
