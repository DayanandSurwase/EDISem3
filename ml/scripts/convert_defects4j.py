#!/usr/bin/env python3
"""Convert Defects4J bug metadata into CodeSentra's change/test CSV schema.

Uses `framework/projects/<Project>/` metadata:
  - `trigger_tests/<bug_id>` -> `relevant` (`label_source="regression_test"`, real bug-revealing test)
  - `relevant_tests/<bug_id>` (excluding trigger tests) -> `not_relevant` (`label_source="regression_test"`)
  - `modified_classes/<bug_id>.src` -> `changed_files_count` & static class/package name overlap
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

FIELDS = [
    "repo_id",
    "change_id",
    "change_timestamp",
    "test_id",
    "changed_files_count",
    "lines_added",
    "lines_deleted",
    "base_coverage_overlap_pct",
    "dependency_distance",
    "prior_test_runs",
    "prior_test_failures",
    "prior_test_duration_ms",
    "static_import_overlap_pct",
    "label",
    "label_source",
    "label_notes",
]


def _parse_trigger_test_classes(path: Path) -> set[str]:
    """Extract triggering test class names from trigger_tests/<bug_id>."""
    classes: set[str] = set()
    if not path.is_file():
        return classes
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("--- "):
            test_spec = line[4:].strip()
            test_cls = test_spec.split("::", 1)[0].strip()
            if test_cls:
                classes.add(test_cls)
    return classes


def _class_overlap_pct(test_cls: str, modified_classes: list[str]) -> float:
    """Static class/package similarity between a Java test class and modified source classes."""
    if not modified_classes:
        return 0.0
    test_short = test_cls.rsplit(".", 1)[-1].lower()
    test_pkg = test_cls.rsplit(".", 1)[0].lower() if "." in test_cls else ""
    matched = 0
    for mod in modified_classes:
        mod_short = mod.rsplit(".", 1)[-1].lower()
        mod_pkg = mod.rsplit(".", 1)[0].lower() if "." in mod else ""
        if mod_short in test_short or (test_pkg and mod_pkg and test_pkg == mod_pkg):
            matched += 1
    return round(matched / len(modified_classes) * 100.0, 1)


def convert(d4j_dir: Path, output_path: Path) -> dict[str, int]:
    projects_dir = d4j_dir / "framework" / "projects"
    if not projects_dir.is_dir():
        raise FileNotFoundError(f"Missing {projects_dir}")

    counts = {"relevant": 0, "not_relevant": 0}
    seen_pairs: set[tuple[str, str]] = set()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", newline="", encoding="utf-8") as out_fh:
        writer = csv.DictWriter(out_fh, fieldnames=FIELDS)
        writer.writeheader()

        for proj_dir in sorted(projects_dir.iterdir()):
            active_bugs = proj_dir / "active-bugs.csv"
            if not proj_dir.is_dir() or not active_bugs.is_file():
                continue
            proj_name = proj_dir.name
            with active_bugs.open(newline="", encoding="utf-8") as fh:
                for bug in csv.DictReader(fh):
                    bug_id = bug["bug.id"]
                    change_id = f"d4j_{proj_name}_{bug_id}_{bug['revision.id.fixed'][:10]}"

                    mod_file = proj_dir / "modified_classes" / f"{bug_id}.src"
                    if not mod_file.is_file():
                        continue
                    modified_classes = [
                        l.strip() for l in mod_file.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()
                    ]
                    if not modified_classes:
                        continue

                    trigger_classes = _parse_trigger_test_classes(proj_dir / "trigger_tests" / bug_id)
                    rel_file = proj_dir / "relevant_tests" / bug_id
                    relevant_classes = (
                        [l.strip() for l in rel_file.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
                        if rel_file.is_file()
                        else []
                    )

                    candidate_classes = list(dict.fromkeys(list(trigger_classes) + relevant_classes))
                    for test_cls in candidate_classes:
                        pair = (change_id, test_cls)
                        if pair in seen_pairs:
                            continue
                        seen_pairs.add(pair)

                        is_trigger = test_cls in trigger_classes
                        label = "relevant" if is_trigger else "not_relevant"
                        counts[label] += 1
                        note = (
                            f"Defects4J {proj_name}-{bug_id} triggering test (fails on buggy, passes on fixed)."
                            if is_trigger
                            else f"Defects4J {proj_name}-{bug_id} relevant class-loading test that did not trigger bug."
                        )

                        writer.writerow(
                            {
                                "repo_id": f"defects4j_{proj_name}",
                                "change_id": change_id,
                                "change_timestamp": "",
                                "test_id": test_cls,
                                "changed_files_count": len(modified_classes),
                                "lines_added": "",
                                "lines_deleted": "",
                                "base_coverage_overlap_pct": "",
                                "dependency_distance": "",
                                "prior_test_runs": "",
                                "prior_test_failures": "",
                                "prior_test_duration_ms": "",
                                "static_import_overlap_pct": _class_overlap_pct(test_cls, modified_classes),
                                "label": label,
                                "label_source": "regression_test",
                                "label_notes": note,
                            }
                        )
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert Defects4J metadata to CodeSentra CSV.")
    default_in = Path(__file__).resolve().parents[1] / "data" / "external" / "defects4j_repo"
    default_out = Path(__file__).resolve().parents[1] / "data" / "defects4j_records.csv"
    parser.add_argument("--input", type=Path, default=default_in)
    parser.add_argument("--output", type=Path, default=default_out)
    args = parser.parse_args()
    counts = convert(args.input, args.output)
    print(f"Wrote Defects4J records to {args.output}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
