import asyncio
from contextlib import asynccontextmanager


class RWLock:
    """Many readers or one writer. A waiting writer blocks new readers."""

    def __init__(self):
        self._changed = asyncio.Condition()
        self._readers = 0
        self._writers_waiting = 0
        self._writing = False

    @asynccontextmanager
    async def shared(self):
        async with self._changed:
            await self._changed.wait_for(
                lambda: not self._writing and not self._writers_waiting
            )
            self._readers += 1
        try:
            yield
        finally:
            async with self._changed:
                self._readers -= 1
                self._changed.notify_all()

    @asynccontextmanager
    async def exclusive(self):
        async with self._changed:
            self._writers_waiting += 1
            try:
                await self._changed.wait_for(
                    lambda: not self._writing and not self._readers
                )
                self._writing = True
            finally:
                self._writers_waiting -= 1
                self._changed.notify_all()  # wake readers if the wait was cancelled
        try:
            yield
        finally:
            async with self._changed:
                self._writing = False
                self._changed.notify_all()
