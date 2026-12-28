"""CLI entry point for the SCADA connector package."""

from __future__ import annotations

import argparse
import os
from collections import Counter
import csv
from pathlib import Path
import sys

from connector.client import ZdScadaClient
from connector.clocks import write_clock_offsets
from connector.config import ApiSettings, redact_text
from connector.oracle_loader import OracleConfig, connect_oracle, load_store_to_oracle
from connector.pull import pull
from connector.quality import write_quality_report
from connector.store import load_frames


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="connector", description="SCADA historical puller CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pull = sub.add_parser("pull", help="Pull SCADA history into parquet store")
    p_pull.add_argument("--channel", required=True, choices=["sv", "hourly", "daily"])
    p_pull.add_argument("--start", required=True)
    p_pull.add_argument("--end", required=True)
    p_pull.add_argument("--force", action="store_true")
    p_pull.add_argument("--chunk-days", type=int, default=7)
    p_pull.add_argument("--store-dir", default="store")

    p_qual = sub.add_parser("quality", help="Write data quality report for a channel")
    p_qual.add_argument("--channel", required=True, choices=["sv", "hourly", "daily"])
    p_qual.add_argument("--store-dir", default="store")

    p_clocks = sub.add_parser("clocks", help="Estimate device clock offsets")
    p_clocks.add_argument("--store-dir", default="store")

    p_status = sub.add_parser("status", help="Show summary of stored data")
    p_status.add_argument("--store-dir", default="store")

    p_oracle = sub.add_parser("load-oracle", help="Load stored channel into Oracle")
    p_oracle.add_argument("--channel", required=True, choices=["sv", "hourly", "daily"])
    p_oracle.add_argument("--batch-size", type=int, default=5000)
    p_oracle.add_argument("--store-dir", default="store")

    return parser


def _status_summary(store_dir: Path) -> str:
    channels = []
    devices_set: set[int] = set()
    total_rows = 0
    min_time = None
    max_time = None

    for ch in ("sv", "hourly", "daily"):
        frames = load_frames(ch, None, None, None, store_dir)
        if not frames:
            continue
        channels.append(ch)
        for dev_id, df in frames.items():
            devices_set.add(dev_id)
            total_rows += len(df)
            if not df.empty and "time" in df.columns:
                t_min = df["time"].min()
                t_max = df["time"].max()
                if min_time is None or t_min < min_time:
                    min_time = t_min
                if max_time is None or t_max > max_time:
                    max_time = t_max

    ch_text = ",".join(channels) if channels else "none"
    span_text = f"{min_time}..{max_time}" if min_time is not None and max_time is not None else "none"
    return (
        f"status: channels={ch_text} devices={len(devices_set)} "
        f"rows={total_rows} span={span_text}"
    )


def _need_stored(store_dir: Path, *channels: str) -> None:
    for channel in channels:
        if not any((store_dir / channel).glob("*.parquet")):
            raise ValueError(f"Nothing stored for channel {channel} in {store_dir}. Run pull first.")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    store_dir = Path(args.store_dir)
    secrets: list[str] = []

    try:
        if args.command == "pull":
            settings = ApiSettings.from_env()
            secrets.append(settings.password)
            client = ZdScadaClient(settings)
            summary = pull(
                client=client,
                channel=args.channel,
                start=args.start,
                end=args.end,
                store_dir=store_dir,
                force=args.force,
                chunk_days=args.chunk_days,
            )
            if client._token:
                secrets.append(client._token)
            print(
                f"pull: channel={args.channel} chunks_done={summary['chunks_done']} "
                f"chunks_skipped={summary['chunks_skipped']} rows_received={summary['rows_received']} "
                f"rows_added={summary['rows_added']} unparsed={len(summary['unparsed'])} "
                f"warnings={len(summary['warnings'])}"
            )
            repeats = Counter(str(w) for w in summary["warnings"])
            for warning, times in repeats.most_common(10):
                print(f"warning ({times}x): {redact_text(warning, secrets)}")
            if len(repeats) > 10:
                print(f"and {len(repeats) - 10} other warnings")
            return 0

        if args.command == "quality":
            _need_stored(store_dir, args.channel)
            out_path = write_quality_report(args.channel, store_dir)
            print(f"quality: wrote {out_path}")
            return 0

        if args.command == "clocks":
            _need_stored(store_dir, "sv", "hourly")
            out_path = write_clock_offsets(store_dir)
            with out_path.open(encoding="utf-8", newline="") as fh:
                found = Counter(row["status"] for row in csv.DictReader(fh))
            print(f"clocks: estimated={found['estimated']} undetermined={found['undetermined']} wrote {out_path}")
            return 0

        if args.command == "status":
            print(_status_summary(store_dir))
            return 0

        if args.command == "load-oracle":
            cfg = OracleConfig.from_env()
            secrets.append(cfg.password)
            conn = connect_oracle(cfg)
            try:
                sent = load_store_to_oracle(args.channel, store_dir, conn, batch_size=args.batch_size)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            print(f"load-oracle: channel={args.channel} readings_sent={sent}")
            return 0

    except Exception as exc:
        secrets += [os.environ.get("API_PASS", ""), os.environ.get("ORACLE_PASSWORD", "")]
        msg = redact_text(str(exc), secrets)
        print(f"error: {msg}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
