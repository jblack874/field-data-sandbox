"""DRAFT Redis checkpoint mirror. Requires an injected Redis client. No real server has been tested."""
import json


class RedisMirror:
    status = "draft"

    def __init__(self, client, prefix="sandbox:beta:"):
        self.client, self.prefix = client, prefix

    def put(self, key, state):
        self.client.set(self.prefix + key, json.dumps(state, allow_nan=False))

    def get(self, key):
        value = self.client.get(self.prefix + key)
        return json.loads(value) if value is not None else None
