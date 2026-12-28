"""Score logging, JSON/MD report generation, and reveal output writer."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def append_score_log(
    log_path: Path,
    run: str,
    events_path: Path,
    key_path: Path,
    revealed: bool,
) -> dict[str, Any]:
    """Append a scoring entry to results/score_log.csv and return key-reuse info."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    ev_hash = sha256_file(events_path)
    key_hash = sha256_file(key_path)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    prior_key_uses = 0
    columns = ["timestamp_utc", "run", "events_sha256", "key_sha256", "revealed"]
    if log_path.exists():
        with log_path.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("key_sha256") == key_hash:
                    prior_key_uses += 1

    with log_path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        if not log_path.exists() or log_path.stat().st_size == 0:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp_utc": now_iso,
                "run": run,
                "events_sha256": ev_hash,
                "key_sha256": key_hash,
                "revealed": "true" if revealed else "false",
            }
        )

    uses_now = prior_key_uses + 1
    return {
        "key_sha256": key_hash,
        "events_sha256": ev_hash,
        "key_uses_count": uses_now,
        "suggest_fresh_data": uses_now > 10,
    }


def write_score_outputs(
    run: str,
    report: dict[str, Any],
    results_dir: Path,
    reveal: bool = False,
) -> tuple[Path, Path, Path | None]:
    """Write results/score_<run>.json, results/score_<run>.md, and optional reveal folder."""
    results_dir.mkdir(parents=True, exist_ok=True)
    json_path = results_dir / f"score_{run}.json"
    md_path = results_dir / f"score_{run}.md"

    # The lists that say where faults are stay out of the normal files. Only --reveal writes them.
    public = {k: v for k, v in report.items() if k != "details"}
    json_path.write_text(json.dumps(public, indent=2), encoding="utf-8")

    f = report["faults"]
    dp = report["data_problems"]
    rnd = report["baselines"]["random"]
    on = report["baselines"]["always_on"]
    lift = report["baselines"]["lift_over_random_f1"]

    good = rnd["share_of_repeats_as_good"]
    if not f["predicted"] and not f["tp"]:
        luck = "It raised no fault alerts, so there is nothing to compare with chance."
    elif good:
        luck = f"Random alerts did as well in {good * 100:.0f}% of {rnd['repeats']} tries, so this may be luck."
    else:
        luck = f"No random placement did as well in {rnd['repeats']} tries (average F1 {rnd['mean_fault_f1']:.2f}, this run {f['f1']:.2f})."
    verdict_lines = [
        f"1. It found {f['tp']} of {f['support']} faults and named {report['naming']['faults_named_correctly']} of them correctly.",
        f"2. {f['fp']} of the {f['predicted']} fault alerts that count were false alarms, {report['counts']['fooled_by_decoy']} alerts fell for a decoy.",
        f"3. {luck}",
    ]

    lines: list[str] = [
        f"# Score Report: {run}",
        "",
        *verdict_lines,
        "",
        "## Headline Metrics",
        f"- Faults: Recall {f['recall']*100:.1f}% ({f['tp']}/{f['support']}), {f['ci_method']} {f['recall_ci95']}; Precision {f['precision']*100:.1f}% ({f['tp']}/{f['predicted']}), {f['ci_method']} {f['precision_ci95']}; F1 {f['f1']:.3f}",
        f"- Data problems: Recall {dp['recall']*100:.1f}% ({dp['tp']}/{dp['support']}), {dp['ci_method']} {dp['recall_ci95']}; Precision {dp['precision']*100:.1f}% ({dp['tp']}/{dp['predicted']}), {dp['ci_method']} {dp['precision_ci95']}; F1 {dp['f1']:.3f}",
        f"- Naming accuracy: {report['naming']['naming_accuracy']*100:.1f}% ({report['naming']['named_correctly']}/{report['naming']['matched_total']})",
        f"- Clipped key events at test start: {report['window']['clipped_key_events']}",
        f"- Knock-on alerts: {report['counts']['knockon_alerts']}, Fooled by decoy: {report['counts']['fooled_by_decoy']}, Kind mix-ups: {report['counts']['kind_mixups']}, Duplicates: {report['counts']['duplicates']}",
        "",
        "## Delay & Rates",
        f"- Delay (median / p90 / share): {report['delay']['median_minutes']} min / {report['delay']['p90_minutes']} min / {report['delay']['median_share_of_length']}",
        f"- False alarms per device per week: {report['rates']['false_alarms_per_device_per_week']:.3f}",
        f"- Device-time in alarm: {report['rates']['pct_device_time_in_alarm']:.2f}%",
        "",
        "## Baselines & Gaming Notes",
        "- Reports nothing: recall 0%, F1 0.000",
        f"- Always on: recall {on['recall'] * 100:.1f}%, precision {on['precision'] * 100:.1f}%, F1 {on['f1']:.3f}",
        f"- Random ({rnd['repeats']} repeats, seed {rnd['seed']}): average F1 {rnd['mean_fault_f1']:.3f}, best {rnd['best_fault_f1']:.3f}; this run is {lift:+.3f} above average",
        f"- Gaming check: recall={report['baselines']['gaming_notes']['recall']} precision={report['baselines']['gaming_notes']['precision']} f1={report['baselines']['gaming_notes']['f1']}",
        "",
        "## Breakdowns",
        "### By Fault Type",
    ]
    for k, v in sorted(report["breakdowns"]["by_fault_type"].items()):
        flag = " [TOO SMALL TO JUDGE]" if v["too_small_to_judge"] else ""
        lines.append(f"- {k}: {v['found']}/{v['count']} ({v['recall']*100:.1f}%){flag}")

    lines.append("### By Severity")
    for k, v in sorted(report["breakdowns"]["by_severity"].items()):
        flag = " [TOO SMALL TO JUDGE]" if v["too_small_to_judge"] else ""
        lines.append(f"- sev {k}: {v['found']}/{v['count']} ({v['recall']*100:.1f}%){flag}")

    lines.append("### By Device Type")
    for k, v in sorted(report["breakdowns"]["by_device_type"].items()):
        flag = " [TOO SMALL TO JUDGE]" if v["too_small_to_judge"] else ""
        lines.append(f"- {k}: {v['found']}/{v['count']} ({v['recall']*100:.1f}%){flag}")

    lines.extend(["", "## Confusion Table (true -> named)"])
    for t_true, row in sorted(report["naming"]["confusion_table"].items()):
        pairs = ", ".join(f"{t_pred}:{cnt}" for t_pred, cnt in sorted(row.items()))
        lines.append(f"- {t_true}: {pairs}")

    lines.extend(["", "## Cutoff Sweep"])
    for row in report["cutoff_sweep"]:
        lines.append(
            f"- cutoff>={row['cutoff']:.2f}: P={row['precision']*100:.1f}% ({row['tp']}/{row['tp']+row['fp']}), R={row['recall']*100:.1f}% ({row['tp']}/{row['tp']+row['fn']})"
        )
    check = report["score_check"]
    answer = {True: "yes", False: "no", None: "too few alerts to judge"}[check["higher_scores_right_more_often"]]
    (h, hn), (w, wn) = check["higher_scored"], check["lower_scored"]
    lines.append(f"- Are higher scores right more often? {answer} (higher half {h}/{hn}, lower half {w}/{wn})")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    reveal_dir: Path | None = None
    if reveal:
        reveal_dir = results_dir / f"reveal_{run}"
        reveal_dir.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(report["details"]["missed_faults"]).to_csv(reveal_dir / "missed_faults.csv", index=False)
        pd.DataFrame(report["details"]["false_alarms"]).to_csv(reveal_dir / "false_alarms.csv", index=False)
        pd.DataFrame(report["details"]["wrong_names"]).to_csv(reveal_dir / "wrong_names.csv", index=False)

    return json_path, md_path, reveal_dir


def format_compare_output(comp: dict[str, Any]) -> str:
    r0, r1 = comp["runs"]
    return (
        f"Compare {r0} vs {r1} on {comp['key_fault_count']} test faults: "
        f"both={comp['both']}, only_{r0}={comp['only_first']}, "
        f"only_{r1}={comp['only_second']}, neither={comp['neither']} | "
        f"{comp['paired_test']} p={comp['p_value']:.4f} -> {comp['verdict']}\n"
    )
