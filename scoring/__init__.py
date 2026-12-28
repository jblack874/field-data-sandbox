"""Field Data Sandbox Lane 5: alarm and data-problem scorer."""

from scoring.aliases import load_aliases, normalize_type_code
from scoring.matcher import MatchConfig, MatchResult, match_events
from scoring.metrics import score_run, compare_runs
from scoring.report import write_score_outputs, format_compare_output

__all__ = [
    "MatchConfig",
    "MatchResult",
    "compare_runs",
    "format_compare_output",
    "load_aliases",
    "match_events",
    "normalize_type_code",
    "score_run",
    "write_score_outputs",
]
