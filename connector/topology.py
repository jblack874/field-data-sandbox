"""Device topology and tag definitions derived from the shared contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FieldSpec:
    field_id: str
    title: str
    unit: str
    data_type: str
    agg: str


@dataclass(frozen=True)
class DeviceMeta:
    device_id: int
    name: str
    type_code: str
    well: int | None
    compressor_id: int | None


FIELD_SPECS_BY_TYPE: dict[str, tuple[FieldSpec, ...]] = {
    "MTR": (
        FieldSpec("F1", "Diff. Pressure", "inH2O", "NUMBER", "mean"),
        FieldSpec("F2", "Static Pressure", "PSIA", "NUMBER", "mean"),
        FieldSpec("F3", "Flow Temp", "degF", "NUMBER", "mean"),
        FieldSpec("F4", "Flow Rate", "MCF/D", "NUMBER", "mean"),
        FieldSpec("F5", "Yest. Volume", "MCF", "NUMBER", "last"),
        FieldSpec("F6", "Battery", "V", "NUMBER", "mean"),
        FieldSpec("S1", "Flow Status", "", "STRING", "last"),
        FieldSpec("B1", "Low Battery Alarm", "", "BOOLEAN", "last"),
    ),
    "POC": (
        FieldSpec("F1", "Pump Speed", "SPM", "NUMBER", "mean"),
        FieldSpec("F2", "Runtime", "%", "NUMBER", "mean"),
        FieldSpec("F3", "Peak Rod Load", "lbf", "NUMBER", "mean"),
        FieldSpec("F4", "Min Rod Load", "lbf", "NUMBER", "mean"),
        FieldSpec("F5", "Pump Fillage", "%", "NUMBER", "mean"),
        FieldSpec("F6", "Motor Current", "A", "NUMBER", "mean"),
        FieldSpec("F7", "Tubing Pressure", "PSIG", "NUMBER", "mean"),
        FieldSpec("F8", "Casing Pressure", "PSIG", "NUMBER", "mean"),
        FieldSpec("S1", "Well State", "", "STRING", "last"),
        FieldSpec("S2", "Control Mode", "", "STRING", "last"),
        FieldSpec("B1", "Load Alarm", "", "BOOLEAN", "last"),
    ),
    "CMP": (
        FieldSpec("F1", "Suction Pressure", "PSIG", "NUMBER", "mean"),
        FieldSpec("F2", "Discharge Pressure", "PSIG", "NUMBER", "mean"),
        FieldSpec("F3", "Discharge Temp", "degF", "NUMBER", "mean"),
        FieldSpec("F4", "Engine Speed", "RPM", "NUMBER", "mean"),
        FieldSpec("F5", "Oil Pressure", "PSIG", "NUMBER", "mean"),
        FieldSpec("F6", "Oil Temp", "degF", "NUMBER", "mean"),
        FieldSpec("F7", "Coolant Temp", "degF", "NUMBER", "mean"),
        FieldSpec("F8", "Frame Vibration", "g", "NUMBER", "mean"),
        FieldSpec("S1", "Unit Status", "", "STRING", "last"),
        FieldSpec("S2", "Shutdown Code", "", "STRING", "last"),
        FieldSpec("B1", "ESD Active", "", "BOOLEAN", "last"),
    ),
}

VALID_CHANNELS = ("sv", "hourly", "daily")
TYPE_ORDER = ("MTR", "POC", "CMP")


def compressor_for_well(well: int) -> int:
    if 1 <= well <= 8:
        return 30001
    if 9 <= well <= 17:
        return 30002
    if 18 <= well <= 25:
        return 30003
    raise ValueError(f"Well out of contract range 1..25: {well}")


def infer_type_code(device_id: int, type_label: str = "") -> str:
    if 10001 <= device_id <= 10025:
        return "MTR"
    if 20001 <= device_id <= 20025:
        return "POC"
    if 30001 <= device_id <= 30003:
        return "CMP"
    upper = type_label.upper()
    if "METER" in upper or "MTR" in upper:
        return "MTR"
    if "RODLIFT" in upper or "POC" in upper:
        return "POC"
    if "COMPRESSOR" in upper or "CMP" in upper:
        return "CMP"
    raise ValueError(f"Cannot infer typeCode for device {device_id} ({type_label!r})")


def build_device_meta(api_device: dict[str, Any]) -> DeviceMeta:
    device_id = int(api_device["id"])
    name = str(api_device.get("name", f"DEV-{device_id}"))
    type_code = infer_type_code(device_id, str(api_device.get("type", "")))
    if type_code in ("MTR", "POC"):
        well: int | None = device_id % 10000
        compressor_id: int | None = compressor_for_well(well)
    else:
        well = None
        compressor_id = None
    return DeviceMeta(
        device_id=device_id,
        name=name,
        type_code=type_code,
        well=well,
        compressor_id=compressor_id,
    )


def field_ids_for_type(type_code: str) -> list[str]:
    return [f.field_id for f in FIELD_SPECS_BY_TYPE[type_code]]


def query_fields_for_type(type_code: str, channel: str) -> list[dict[str, str]]:
    if channel not in VALID_CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")
    return [
        {
            "path": f"{channel}/{spec.field_id}",
            "title": spec.title,
            "dataType": spec.data_type,
        }
        for spec in FIELD_SPECS_BY_TYPE[type_code]
    ]
