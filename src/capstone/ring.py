"""Consistent hash ring with virtual nodes (ADR-0004)."""

from bisect import bisect_left

import mmh3

VNODES = 100  # K in ADR-0004
SEED = 0


def ring_hash(value: str) -> int:
    """Murmur3-32 position on the ring, 0 .. 2^32-1."""
    return mmh3.hash(value, SEED, signed=False)


class Ring:
    """Immutable: a change of the shards builds a new ring."""

    def __init__(self, addresses: list[str]):
        # sorted by (hash, address), so a hash tie does not depend on the input order
        self._points = sorted(
            (ring_hash(f"{address}#{i}"), address)
            for address in addresses
            for i in range(VNODES)
        )
        self._hashes = [point_hash for point_hash, _ in self._points]

    def lookup(self, table: str, partition_key: str) -> str | None:
        """Address of the shard that owns the key, None if the ring is empty.

        The owner is the first point at or after the key hash, clockwise.
        The hash input is table + "\\0" + partition_key.
        self._hashes[i] is the hash of self._points[i] = (hash, address).
        """
        if len(self._points) == 0:
            return None

        hash_input = ring_hash(f"{table}\0" + partition_key)
        
        return self._points[bisect_left(self._hashes, hash_input) % len(self._hashes)][1]
        
