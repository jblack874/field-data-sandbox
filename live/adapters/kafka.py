"""DRAFT Redpanda adapter. Requires injected Kafka clients. No outside service has been tested."""
from dataclasses import asdict
import json

from live.contract import Reading


class KafkaQueue:
    """Use a single ordered partition and a consumer with auto-commit off. Commit after SQLite."""
    status = "draft"

    def __init__(self, producer, consumer, topic="synthetic-readings"):
        self.producer, self.consumer, self.topic = producer, consumer, topic
        self.current = None

    def publish(self, batch):
        body = json.dumps([asdict(r) for r in batch], allow_nan=False).encode("utf8")
        self.producer.send(self.topic, value=body, partition=0).get(timeout=5)

    def take(self):
        if self.current is None:
            polled = self.consumer.poll(timeout_ms=100, max_records=1)
            for records in polled.values():
                if records:
                    self.current = [Reading(**r) for r in json.loads(records[0].value)]
                    break
        return self.current.copy() if self.current is not None else None

    def commit(self):
        self.consumer.commit()
        self.current = None
