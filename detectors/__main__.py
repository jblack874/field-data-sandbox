"""CLI for detectors: baseline run, external engine run, and output check."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from detectors.base import load_devices, load_store_frames, validate_and_write_events
from detectors.baseline import BaselineDetector
from detectors.engine_adapter import check_job_output, run_external_engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="detectors")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run baseline or external engine.")
    run_p.add_argument("--method", choices=["baseline", "engine"], required=True)
    run_p.add_argument("--run", required=True)
    run_p.add_argument("--store-dir", type=Path, default=Path("store"))
    run_p.add_argument("--results-dir", type=Path, default=Path("results"))
    run_p.add_argument("--channel", default="sv")

    chk_p = sub.add_parser("check", help="Validate an engine job's events.csv and publish.")
    chk_p.add_argument("--run", required=True)
    chk_p.add_argument("--results-dir", type=Path, default=Path("results"))

    args = parser.parse_args(argv)

    if args.command == "check":
        out_path = check_job_output(args.run, args.results_dir)
        sys.stdout.write(f"Checked and wrote {out_path}\n")
        return 0

    if args.method == "baseline":
        devices = load_devices(args.store_dir)
        frames = load_store_frames(args.store_dir, channel=args.channel)
        detector = BaselineDetector()
        detector.fit(frames, devices)
        events = detector.detect(frames, devices)
        out_path = args.results_dir / f"events_{args.run}.csv"
        validate_and_write_events(events, out_path)
        sys.stdout.write(f"Baseline wrote {len(events)} events to {out_path}\n")
        return 0

    if args.method == "engine":
        devices = load_devices(args.store_dir)
        frames = load_store_frames(args.store_dir, channel=args.channel)
        out_path = run_external_engine(args.run, frames, devices, args.results_dir)
        sys.stdout.write(f"Engine wrote events to {out_path}\n")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
