import time

MAX_FOLLOWERS = 2


class Followers:
    """The followers of a leader, learned from their requests (ADR-0008, Membership).

    Kept in memory only: after a restart of the leader the running followers
    fill it again with their next requests.
    """

    def __init__(self, timeout: float, clock=time.monotonic):
        self.timeout = timeout
        self.clock = clock
        self._members: dict[str, tuple[int, float]] = {}  # address -> (offset, time of the request)

    def request(self, address: str, offset: int) -> bool:
        """Record a request of a follower. False if it is a third follower."""
        if address not in self._members and len(self._members) >= MAX_FOLLOWERS:
            return False
        self._members[address] = offset, self.clock()
        return True

    def expire(self) -> list[str]:
        """Remove the followers that sent no request for longer than the timeout."""
        now = self.clock()
        gone = [a for a, (_, seen) in self._members.items() if now - seen > self.timeout]
        for address in gone:
            del self._members[address]
        return gone

    def offsets(self) -> dict[str, int]:
        return {address: offset for address, (offset, _) in self._members.items()}
