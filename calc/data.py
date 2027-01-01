"""Lines source readings up on one 15-minute grid for a well and its equipment."""
from __future__ import annotations

import re
from typing import Any, Callable

import numpy as np
import pandas as pd

from calc.values import STEP, CalcError, Val

# Short names from the engineering catalog. Readable names such as TubingPressure are added from the tag titles.
ALIASES = {
    "MDP": "MTR.F1", "MP": "MTR.F2", "MT": "MTR.F3", "Q": "MTR.F4", "VY": "MTR.F5", "VB": "MTR.F6",
    "FLOW": "MTR.S1", "LOWBAT": "MTR.B1",
    "SPM": "POC.F1", "RUN": "POC.F2", "PEAK": "POC.F3", "MINLOAD": "POC.F4", "FILL": "POC.F5", "AMPS": "POC.F6",
    "TP": "POC.F7", "CP": "POC.F8", "WELL": "POC.S1", "MODE": "POC.S2", "LOADALM": "POC.B1",
    "SUC": "CMP.F1", "DIS": "CMP.F2", "DT": "CMP.F3", "RPM": "CMP.F4", "OILP": "CMP.F5", "OT": "CMP.F6",
    "CT": "CMP.F7", "VIB": "CMP.F8", "UNIT": "CMP.S1", "CODE": "CMP.S2", "ESD": "CMP.B1",
}
# Built from other names, so their inputs stay visible as dependencies.
DERIVED = {
    "DP": "TP - CP",
    "LOADSPAN": "PEAK - MINLOAD",
    "PATM": 'parameter("Atmospheric pressure", 14.7, unit="psi atm")',
    "RATIO": "safe_div(DIS + PATM, SUC + PATM)",
    "QBASE": 'rolling_avg(Q, "7d")',
}
KINDS = {"NUMBER": "num", "BOOLEAN": "bool", "STRING": "cat"}


def compressor_for(well: int) -> int:
    return 30001 if well <= 8 else 30002 if well <= 17 else 30003


class Field:
    """The whole synthetic field. frame_for returns one device's readings indexed by time."""

    def __init__(self, devices: list[dict], tags: dict, frame_for: Callable[[dict], pd.DataFrame | None]):
        self.devices = {d["id"]: d for d in devices}
        self.tags = tags
        self.frame_for = frame_for
        self.specs = {(t, f["id"]): f for t, v in tags.items() for f in v["fields"]}
        self.names = dict(ALIASES)
        for (type_code, field), spec in self.specs.items():
            self.names.setdefault(re.sub(r"[^A-Za-z0-9]", "", spec["title"]), f"{type_code}.{field}")

    def wells(self) -> list[int]:
        return sorted(d - 20000 for d in self.devices if d // 10000 == 2)

    def device_for(self, type_code: str, well: int) -> int:
        return {"TST": 90001, "MTR": 10000 + well, "POC": 20000 + well, "CMP": compressor_for(well)}[type_code]


class WellData:
    """Streams for one well. Each reading goes in the 15-minute slot it was stamped in; a slot with no valid
    reading stays missing and is never filled from a neighbor."""

    def __init__(self, field: Field, well: int):
        if well not in field.wells():
            raise CalcError(f"There is no well {well}", None, "", "Binding")
        self.field, self.well = field, well
        self.cache: dict[tuple[int, str], np.ndarray] = {}
        self.sources: dict[str, dict[str, Any]] = {}
        spans = [f.index for f in (self._frame(field.device_for(t, well)) for t in ("MTR", "POC", "CMP")) if f is not None and len(f)]
        if not spans:
            raise CalcError(f"No data for well {well}", None, "Run gen_data.py or make_sample.py first.", "Data")
        first, last = min(s[0] for s in spans), max(s[-1] for s in spans)
        self.start = int(first.timestamp()) // STEP * STEP
        self.n = int(last.timestamp()) // STEP - self.start // STEP + 1
        self.times = self.start + STEP * np.arange(self.n)

    def _frame(self, device: int) -> pd.DataFrame | None:
        meta = self.field.devices.get(device)
        return self.field.frame_for(meta) if meta else None

    def stream(self, device: int, field_id: str, node: Any = None) -> Val:
        meta = self.field.devices.get(device)
        if meta is None:
            raise CalcError(f"There is no device {device}", node, "", "Binding")
        spec = self.field.specs.get((meta["typeCode"], field_id))
        if spec is None:
            raise CalcError(f"Device {device} has no tag {field_id}", node, "", "Binding")
        kind = KINDS[spec["dataType"]]
        if (device, field_id) not in self.cache:
            out = np.full(self.n, np.nan) if kind != "cat" else np.full(self.n, None, dtype=object)
            frame = self._frame(device)
            if frame is not None and field_id in frame:
                column = frame[field_id].dropna()
                slot = (column.index.as_unit("s").asi8 - self.start) // STEP
                inside = (slot >= 0) & (slot < self.n)
                values = column.astype(object if kind == "cat" else "float64").to_numpy()
                out[slot[inside]] = values[inside]  # readings are in time order, so the last one in a slot wins
            out.setflags(write=False)
            self.cache[device, field_id] = out
        label = f"{device} {spec['title']}"
        self.sources[label] = {"device": device, "field": field_id, "title": spec["title"], "unit": spec["unit"]}
        return Val(self.cache[device, field_id], kind, spec["unit"] or None, spec["title"])

    def alias(self, name: str, node: Any = None) -> Val | None:
        target = self.field.names.get(name)
        if target is None:
            return None
        type_code, field_id = target.split(".")
        val = self.stream(self.field.device_for(type_code, self.well), field_id, node)
        val.name = name
        return val
