"""Idempotent Oracle loader for SCADA store parquet files using staging + MERGE."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
import math
import os
from pathlib import Path
from typing import Any
import uuid

import pandas as pd

from connector.topology import FIELD_SPECS_BY_TYPE, VALID_CHANNELS, infer_type_code


@dataclass(frozen=True)
class OracleConfig:
    user: str
    password: str
    dsn: str

    def __repr__(self) -> str:
        return f"OracleConfig(user={self.user!r}, password='***', dsn={self.dsn!r})"

    @classmethod
    def from_env(cls) -> OracleConfig:
        missing: list[str] = []
        user = os.environ.get("ORACLE_USER", "").strip()
        password = os.environ.get("ORACLE_PASSWORD", "")
        dsn = os.environ.get("ORACLE_DSN", "").strip()
        if not user:
            missing.append("ORACLE_USER")
        if not password:
            missing.append("ORACLE_PASSWORD")
        if not dsn:
            missing.append("ORACLE_DSN")
        if missing:
            raise ValueError(f"Missing required Oracle environment variables: {', '.join(missing)}")
        return cls(user=user, password=password, dsn=dsn)


def connect_oracle(config: OracleConfig) -> Any:
    """Import oracledb lazily and open a connection."""
    import oracledb  # type: ignore[import-not-found]

    return oracledb.connect(user=config.user, password=config.password, dsn=config.dsn)


def normalize_reading_value(value: Any) -> tuple[float | None, str | None]:
    """Normalize a field value into (num_value, text_value)."""
    if value is None:
        return None, None
    try:
        if pd.isna(value):
            return None, None
    except (TypeError, ValueError):
        pass
    if isinstance(value, bool):
        return None, "true" if value else "false"
    if isinstance(value, (int, float)):
        num = float(value)
        if not math.isfinite(num):
            return None, None
        return num, None
    text = str(value)
    return (None, text) if text.strip() else (None, None)


_MERGE_DEVICE_SQL = """
MERGE INTO SCADA_DEVICE tgt
USING (
    SELECT :device_id AS device_id,
           :device_type AS device_type,
           :well_id AS well_id,
           :compressor_id AS compressor_id
    FROM DUAL
) src
ON (tgt.device_id = src.device_id)
WHEN MATCHED THEN UPDATE SET
    tgt.device_type = src.device_type,
    tgt.well_id = src.well_id,
    tgt.compressor_id = src.compressor_id
WHEN NOT MATCHED THEN INSERT (device_id, device_type, well_id, compressor_id)
VALUES (src.device_id, src.device_type, src.well_id, src.compressor_id)
"""

_MERGE_TAG_SQL = """
MERGE INTO SCADA_TAG tgt
USING (
    SELECT :device_id AS device_id,
           :channel AS channel,
           :field_id AS field_id,
           :data_type AS data_type,
           :unit AS unit
    FROM DUAL
) src
ON (tgt.device_id = src.device_id AND tgt.channel = src.channel AND tgt.field_id = src.field_id)
WHEN MATCHED THEN UPDATE SET
    tgt.data_type = src.data_type,
    tgt.unit = src.unit
WHEN NOT MATCHED THEN INSERT (device_id, channel, field_id, data_type, unit)
VALUES (src.device_id, src.channel, src.field_id, src.data_type, src.unit)
"""

_INSERT_STG_SQL = """
INSERT INTO STG_SCADA_READING (
    batch_id, device_id, channel, field_id, reading_time, num_value, text_value
) VALUES (
    :batch_id, :device_id, :channel, :field_id, :reading_time, :num_value, :text_value
)
"""

_MERGE_READING_SQL = """
MERGE INTO SCADA_READING tgt
USING (
    SELECT device_id, channel, field_id, reading_time, num_value, text_value
    FROM STG_SCADA_READING
    WHERE batch_id = :batch_id
) src
ON (
    tgt.device_id = src.device_id
    AND tgt.channel = src.channel
    AND tgt.field_id = src.field_id
    AND tgt.reading_time = src.reading_time
)
WHEN MATCHED THEN UPDATE SET
    tgt.num_value = COALESCE(src.num_value, tgt.num_value),
    tgt.text_value = COALESCE(src.text_value, tgt.text_value)
WHEN NOT MATCHED THEN INSERT (device_id, channel, field_id, reading_time, num_value, text_value)
VALUES (src.device_id, src.channel, src.field_id, src.reading_time, src.num_value, src.text_value)
"""


def _readings(chan_dir: Path, channel: str) -> Iterator[tuple[Any, ...]]:
    """Yield readings one device at a time, so 90 days never sits in memory. Missing values are kept as nulls."""
    for path in sorted(chan_dir.glob("*.parquet")):
        dev_id = int(path.stem)
        df = pd.read_parquet(path)
        times = [t.to_pydatetime() for t in df["time"]]
        for spec in FIELD_SPECS_BY_TYPE[infer_type_code(dev_id)]:
            for time, value in zip(times, df[spec.field_id].tolist()):
                yield (dev_id, channel, spec.field_id, time, *normalize_reading_value(value))


def load_store_to_oracle(
    channel: str,
    store_dir: str | Path,
    connection: Any,
    batch_size: int = 5000,
) -> int:
    """Load parquet readings from store/<channel> into Oracle via staging + MERGE."""
    if channel not in VALID_CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    store_path = Path(store_dir)
    chan_dir = store_path / channel
    devices_path = store_path / "devices.parquet"

    if not devices_path.exists() or not any(chan_dir.glob("*.parquet")):
        raise ValueError(f"Nothing stored for channel {channel} in {store_path}. Run pull first.")

    def whole(value: Any) -> int | None:
        return None if pd.isna(value) else int(value)

    device_rows = [
        {"device_id": int(d.deviceId), "device_type": str(d.typeCode), "well_id": whole(d.well),
         "compressor_id": whole(d.compressorId)}
        for d in pd.read_parquet(devices_path).itertuples()
    ]

    tag_rows: list[dict[str, Any]] = []
    for d in device_rows:
        t_code = d["device_type"]
        for spec in FIELD_SPECS_BY_TYPE.get(t_code, ()):
            tag_rows.append(
                {
                    "device_id": d["device_id"],
                    "channel": channel,
                    "field_id": spec.field_id,
                    "data_type": spec.data_type,
                    "unit": spec.unit or None,
                }
            )

    cursor = connection.cursor()
    try:
        if device_rows:
            cursor.executemany(_MERGE_DEVICE_SQL, device_rows)
        if tag_rows:
            cursor.executemany(_MERGE_TAG_SQL, tag_rows)
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    sent = 0
    readings = _readings(chan_dir, channel)
    while batch := list(islice(readings, batch_size)):
        batch_id = str(uuid.uuid4())
        try:
            cursor.executemany(_INSERT_STG_SQL, [(batch_id, *row) for row in batch])
            cursor.execute(_MERGE_READING_SQL, {"batch_id": batch_id})
            connection.commit()  # also empties the staging table
        except Exception:
            connection.rollback()
            raise
        sent += len(batch)

    return sent
