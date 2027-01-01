"""Local queue and optional checkpoint mirror. SQLite remains the restart authority."""
from collections import deque
from copy import deepcopy
from typing import Protocol

from live.contract import Reading


class Queue(Protocol):
    def publish(self, batch: list[Reading]) -> None: ...
    def take(self) -> list[Reading] | None: ...
    def commit(self) -> None: ...


class Mirror(Protocol):
    def put(self, key: str, state: dict) -> None: ...
    def get(self, key: str) -> dict | None: ...


class LocalQueue:
    def __init__(self):
        self.pending = deque()

    def publish(self, batch):
        self.pending.append(list(batch))

    def take(self):
        return self.pending[0].copy() if self.pending else None

    def commit(self):
        self.pending.popleft()


class LocalMirror:
    def __init__(self):
        self.memory = {}

    def put(self, key, state):
        self.memory[key] = deepcopy(state)

    def get(self, key):
        return deepcopy(self.memory.get(key))
