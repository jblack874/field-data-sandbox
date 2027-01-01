"""Values exchanged between the synthetic source, worker and readers. Times are UTC ms."""
from dataclasses import dataclass
from typing import Literal, Protocol

Value = float | str | bool | None


@dataclass(frozen=True, slots=True)
class Reading:
    stream: str
    ts: int
    value: Value


@dataclass(frozen=True, slots=True)
class StateEvent:
    rule: str
    device: str
    ts: int
    kind: Literal["enter", "exit", "notify", "signal_lost"]
    state: str
    previous: str
    value: float | None
    why: str


@dataclass(frozen=True, slots=True)
class Stream:
    stream: str
    tag: str
    device: str
    interval_s: int
    unit: str
    kind: Literal["num", "bool", "cat"]
    sample: Value
    calculated: bool = False


class Generator(Protocol):
    def readings(self, start: int, end: int) -> list[Reading]:
        """Return the synthetic readings with start <= ts < end."""
        ...


class Rules(Protocol):
    def step(self, now: int, new: list[Reading]) -> tuple[list[Reading], list[StateEvent]]: ...
    def save(self) -> dict: ...
    def load(self, saved: dict) -> None: ...
