"""Type-code alias resolution for answer keys and event files."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable


def load_aliases(path: Path | None = None) -> dict[str, dict[str, str]]:
    """Load the visible alias mapping table from scoring/aliases.json."""
    target = path or (Path(__file__).resolve().parent / "aliases.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    out: dict[str, dict[str, str]] = {}
    for kind in ("FAULT", "DATA_PROBLEM", "DECOY"):
        mapping = raw.get(kind, {})
        out[kind] = {
            _canonical_key(k): str(v).strip().upper()
            for k, v in mapping.items()
        }
    return out


def _canonical_key(text: str) -> str:
    cleaned = re.sub(r"[_\-]+", " ", str(text or "").strip().upper())
    return re.sub(r"\s+", " ", cleaned)


def normalize_type_code(
    raw_type: str,
    kind: str,
    aliases: dict[str, dict[str, str]] | None = None,
) -> str | None:
    """Return canonical type code if recognized, otherwise None."""
    table = aliases if aliases is not None else load_aliases()
    key = _canonical_key(raw_type)
    if not key:
        return None
    kind_map = table.get(str(kind or "").strip().upper(), {})
    if key in kind_map:
        return kind_map[key]
    for fallback_kind in ("FAULT", "DATA_PROBLEM", "DECOY"):
        if key in table.get(fallback_kind, {}):
            return table[fallback_kind][key]
    return None


def validate_type_codes(
    pairs: Iterable[tuple[str, str, str]],
    aliases: dict[str, dict[str, str]] | None = None,
) -> list[str]:
    """Check (source_label, kind, raw_type) triples; return list of unmapped descriptions."""
    table = aliases if aliases is not None else load_aliases()
    unmapped: list[str] = []
    for source, kind, raw_type in pairs:
        if normalize_type_code(raw_type, kind, table) is None:
            unmapped.append(f"{source}: kind={kind!r} type={raw_type!r}")
    return unmapped
