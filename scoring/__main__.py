"""CLI for scoring: score, compare, and log."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import pandas as pd

from scoring.matcher import MatchConfig
from scoring.metrics import compare_runs, score_run
from scoring.report import append_score_log, format_compare_output, write_score_outputs


def _load_events(results_dir: Path, run: str) -> tuple[Path, pd.DataFrame]:
    path = results_dir / f"events_{run}.csv"
    if not path.exists():
        raise FileNotFoundError(f"Missing events file: {path}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return path, df


def _load_key(key_path: Path) -> pd.DataFrame:
    if not key_path.exists():
        raise FileNotFoundError(f"Missing answer key: {key_path}")
    return pd.read_csv(key_path, dtype=str, keep_default_na=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scoring")
    sub = parser.add_subparsers(dest="command", required=True)

    score_p = sub.add_parser("score", help="Score a detector run against answer_key/key.csv.")
    score_p.add_argument("--run", required=True)
    score_p.add_argument("--reveal", action="store_true", help="Write detail lists and record reveal.")
    score_p.add_argument("--results-dir", type=Path, default=Path("results"))
    score_p.add_argument("--key-path", type=Path, default=Path("answer_key/key.csv"))
    score_p.add_argument("--grace-hours", type=float, default=24.0)
    score_p.add_argument("--random-repeats", type=int, default=200)
    score_p.add_argument("--random-seed", type=int, default=20261227)

    cmp_p = sub.add_parser("compare", help="Compare two runs on the same test key.")
    cmp_p.add_argument("--runs", required=True, help="Comma-separated pair: runA,runB")
    cmp_p.add_argument("--results-dir", type=Path, default=Path("results"))
    cmp_p.add_argument("--key-path", type=Path, default=Path("answer_key/key.csv"))
    cmp_p.add_argument("--grace-hours", type=float, default=24.0)

    log_p = sub.add_parser("log", help="Show score log summary.")
    log_p.add_argument("--results-dir", type=Path, default=Path("results"))

    args = parser.parse_args(argv)

    if args.command == "score":
        events_path, events_df = _load_events(args.results_dir, args.run)
        key_df = _load_key(args.key_path)
        cfg = MatchConfig(grace_hours=float(args.grace_hours))
        report = score_run(
            events_df=events_df,
            key_df=key_df,
            config=cfg,
            random_repeats=int(args.random_repeats),
            random_seed=int(args.random_seed),
        )
        json_path, md_path, reveal_dir = write_score_outputs(
            run=args.run,
            report=report,
            results_dir=args.results_dir,
            reveal=bool(args.reveal),
        )
        log_info = append_score_log(
            log_path=args.results_dir / "score_log.csv",
            run=args.run,
            events_path=events_path,
            key_path=args.key_path,
            revealed=bool(args.reveal),
        )
        f = report["faults"]
        dp = report["data_problems"]
        sys.stdout.write(
            f"Run {args.run}: faults R={f['recall']*100:.1f}% ({f['tp']}/{f['support']}) "
            f"P={f['precision']*100:.1f}% ({f['tp']}/{f['predicted']}) F1={f['f1']:.3f} | "
            f"data_problems F1={dp['f1']:.3f} ({dp['tp']}/{dp['support']})\n"
        )
        sys.stdout.write(
            f"Key usage count: {log_info['key_uses_count']}"
            + (" (suggest fresh data after 10 uses)\n" if log_info["suggest_fresh_data"] else "\n")
        )
        sys.stdout.write(f"Wrote {json_path} and {md_path}")
        if reveal_dir is not None:
            sys.stdout.write(f" and reveal files in {reveal_dir}")
        sys.stdout.write("\n")
        return 0

    if args.command == "compare":
        parts = [p.strip() for p in args.runs.split(",") if p.strip()]
        if len(parts) != 2:
            raise ValueError("--runs must contain exactly two run names separated by a comma.")
        run_a, run_b = parts
        path_a, ev_a = _load_events(args.results_dir, run_a)
        path_b, ev_b = _load_events(args.results_dir, run_b)
        key_df = _load_key(args.key_path)
        cfg = MatchConfig(grace_hours=float(args.grace_hours))
        comp = compare_runs(run_a, ev_a, run_b, ev_b, key_df, config=cfg)
        sys.stdout.write(format_compare_output(comp))
        for name, path in ((run_a, path_a), (run_b, path_b)):  # a comparison uses the key too
            append_score_log(args.results_dir / "score_log.csv", name, path, args.key_path, revealed=False)
        return 0

    if args.command == "log":
        log_path = args.results_dir / "score_log.csv"
        if not log_path.exists():
            sys.stdout.write("No score_log.csv entries yet.\n")
            return 0
        with log_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        sys.stdout.write(f"Score log entries: {len(rows)}\n")
        for r in rows[-10:]:
            sys.stdout.write(
                f"  {r['timestamp_utc']} run={r['run']} key={r['key_sha256'][:12]} revealed={r['revealed']}\n"
            )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
