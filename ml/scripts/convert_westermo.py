#!/usr/bin/env python3
"""Convert the Westermo Test Results Dataset into CodeSentra's change/test CSV schema.

Produces rows with `label_source="regression_test"`:
  - `relevant`     when result == 1 (test failed in that CI session)
  - `not_relevant` when result == 0 (test passed)
  - `unknown`      when result in (2, 3) (invalid / unmappable)

All historical features (`prior_test_runs`, `prior_test_failures`,
`prior_test_duration_ms`) are computed strictly from sessions *before*
the current session's start timestamp (`sstarted`), preventing any
future-to-past leakage.
"""

from __future__ import annotations

import argparse
import csv
import statistics
from collections import defaultdict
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


def _load_word_changes(folder: Path) -> dict[str, dict[str, int]]:
    """Map YYYY-MM-DD -> {word_token: count}."""
    by_date: dict[str, dict[str, int]] = {}
    if not folder.is_dir():
        return by_date
    for txt in folder.glob("*.txt"):
        date_key = txt.stem
        tokens: dict[str, int] = {}
        for line in txt.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[1].isdigit():
                tokens[parts[0]] = int(parts[1])
        by_date[date_key] = tokens
    return by_date


def convert(westermo_dir: Path, output_path: Path, max_sessions: int | None = None) -> dict[str, int]:
    data_dir = westermo_dir / "data"
    csv_path = data_dir / "test-results.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"Missing {csv_path}. Unzip test-results.zip first.")

    weos_changes = _load_word_changes(data_dir / "weos")
    fawlty_changes = _load_word_changes(data_dir / "fawlty")

    # Read and sort chronologically by (sstarted, jid, oid) so history is strictly causal
    with csv_path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        raw_rows = list(reader)

    raw_rows.sort(key=lambda r: (r["sstarted"], int(r["jid"]), int(r["oid"])))

    # Track per-test history strictly prior to the current session
    # Update history only *after* finishing each session (jid, system)
    prior_runs: dict[str, int] = defaultdict(int)
    prior_fails: dict[str, int] = defaultdict(int)
    prior_durations: dict[str, list[float]] = defaultdict(list)

    counts = {"relevant": 0, "not_relevant": 0, "unknown": 0}
    seen_sessions: set[tuple[str, str]] = set()
    seen_pairs: set[tuple[str, str]] = set()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as out_fh:
        writer = csv.DictWriter(out_fh, fieldnames=FIELDS)
        writer.writeheader()

        current_session: tuple[str, str] | None = None
        session_updates: list[tuple[str, int, float | None]] = []

        def _flush_session() -> None:
            for tid_key, res_int, dur_ms in session_updates:
                prior_runs[tid_key] += 1
                if res_int == 1:
                    prior_fails[tid_key] += 1
                if dur_ms is not None:
                    prior_durations[tid_key].append(dur_ms)
            session_updates.clear()

        for row in raw_rows:
            sess_key = (row["jid"], row["system"])
            if sess_key != current_session:
                _flush_session()
                current_session = sess_key
                seen_sessions.add(sess_key)
                if max_sessions is not None and len(seen_sessions) > max_sessions:
                    break

            tid = row["tid"]
            params = row.get("parameters", "").strip()
            test_id = f"westermo::tid_{tid}::{params}" if params else f"westermo::tid_{tid}"
            change_id = f"westermo_{row['rel']}_{row['fgstate']}_{row['jid']}_{row['system']}"

            # Deduplicate (change_id, test_id) within the same session
            pair = (change_id, test_id)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)

            date_key = row["sstarted"][:10]
            day_tokens = dict(weos_changes.get(date_key, {}))
            for k, v in fawlty_changes.get(date_key, {}).items():
                day_tokens[k] = day_tokens.get(k, 0) + v

            path_tokens = [t for t in row.get("path", "").split() if t]
            if path_tokens and day_tokens:
                matched = sum(1 for t in path_tokens if t in day_tokens)
                overlap_pct = round(matched / len(path_tokens) * 100.0, 1)
            else:
                overlap_pct = 0.0

            changed_token_count = len(day_tokens)
            change_magnitude = sum(day_tokens.values())

            runs = prior_runs[tid]
            fails = prior_fails[tid]
            durs = prior_durations[tid]
            med_dur = round(statistics.median(durs), 1) if durs else ""

            res = int(row["result"])
            if res == 1:
                label = "relevant"
                note = "Westermo CI test failed (result=1) in this session."
            elif res == 0:
                label = "not_relevant"
                note = "Westermo CI test passed (result=0) in this session."
            else:
                label = "unknown"
                note = f"Westermo CI test outcome invalid/unmappable (result={res})."
            counts[label] += 1

            try:
                dur_ms: float | None = float(row["oduration"]) * 1000.0
            except (TypeError, ValueError):
                dur_ms = None
            session_updates.append((tid, res, dur_ms))

            writer.writerow(
                {
                    "repo_id": f"westermo_{row['system']}",
                    "change_id": change_id,
                    "change_timestamp": row["sstarted"].replace(" ", "T") + "Z",
                    "test_id": test_id,
                    "changed_files_count": changed_token_count,
                    "lines_added": change_magnitude,
                    "lines_deleted": "",
                    "base_coverage_overlap_pct": "",
                    "dependency_distance": "",
                    "prior_test_runs": runs,
                    "prior_test_failures": fails,
                    "prior_test_duration_ms": med_dur,
                    "static_import_overlap_pct": overlap_pct,
                    "label": label,
                    "label_source": "regression_test",
                    "label_notes": note,
                }
            )

        _flush_session()

    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert Westermo dataset to CodeSentra CSV.")
    default_in = Path(__file__).resolve().parents[1] / "data" / "external" / "westermo_repo"
    default_out = Path(__file__).resolve().parents[1] / "data" / "westermo_records.csv"
    parser.add_argument("--input", type=Path, default=default_in)
    parser.add_argument("--output", type=Path, default=default_out)
    parser.add_argument("--max-sessions", type=int, default=600, help="Limit sessions to keep dataset balanced")
    args = parser.parse_args()
    counts = convert(args.input, args.output, max_sessions=args.max_sessions)
    print(f"Wrote Westermo records to {args.output}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
