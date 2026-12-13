import time
from collections import OrderedDict
from typing import Any


class ReadCache:
    """Answers of the shards, by key. At most `max_entries`, each for `ttl` seconds.

    The least recently used entry is dropped when the cache is full. A hit does
    not extend the TTL. A `ttl` of 0 turns the cache off.
    """

    def __init__(self, ttl: float, max_entries: int):
        self.ttl = ttl
        self.max_entries = max_entries
        self.entries: OrderedDict[Any, tuple[float, Any]] = OrderedDict()

    @property
    def on(self) -> bool:
        return self.ttl > 0

    def get(self, key: Any) -> tuple[bool, Any]:
        """(True, answer) on a hit, (False, None) on a miss."""
        found = self.entries.get(key)
        if found is None:
            return False, None
        stored_at, answer = found
        if time.monotonic() - stored_at >= self.ttl:
            del self.entries[key]
            return False, None
        self.entries.move_to_end(key)  # a hit is a use
        return True, answer

    def put(self, key: Any, answer: Any) -> None:
        if not self.on:
            return
        self.entries[key] = (time.monotonic(), answer)
        self.entries.move_to_end(key)
        if len(self.entries) > self.max_entries:
            self.entries.popitem(last=False)

    def drop(self, key: Any) -> None:
        self.entries.pop(key, None)
