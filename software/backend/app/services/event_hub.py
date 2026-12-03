from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from threading import RLock

from backend.app.domain.models import AgUiEvent

SubscriberEntry = tuple[asyncio.AbstractEventLoop, asyncio.Queue[AgUiEvent]]


def _enqueue_drop_oldest(queue: asyncio.Queue[AgUiEvent], event: AgUiEvent) -> None:
    if queue.full():
        with contextlib.suppress(asyncio.QueueEmpty):
            queue.get_nowait()
    queue.put_nowait(event)


class EventHub:
    """Thread-safe per-workspace AG-UI pub/sub event hub with bounded replay history."""

    def __init__(self, *, max_history: int = 200, max_queue_size: int = 256) -> None:
        self._max_history = max_history
        self._max_queue_size = max_queue_size
        self._lock = RLock()
        self._history: dict[str, deque[AgUiEvent]] = defaultdict(
            lambda: deque(maxlen=self._max_history)
        )
        self._subscribers: dict[str, set[SubscriberEntry]] = {}

    def publish(self, workspace_id: str, event: AgUiEvent) -> None:
        if event.workspace_id != workspace_id:
            raise ValueError(
                f"Event workspace_id {event.workspace_id!r} does not match "
                f"target stream {workspace_id!r}."
            )
        with self._lock:
            self._history[workspace_id].append(event)
            targets = list(self._subscribers.get(workspace_id, ()))

        for loop, queue in targets:
            if not loop.is_closed():
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(_enqueue_drop_oldest, queue, event)

    def history(self, workspace_id: str) -> list[AgUiEvent]:
        with self._lock:
            if workspace_id not in self._history:
                return []
            return list(self._history[workspace_id])

    def _register(self, workspace_id: str) -> tuple[list[AgUiEvent], SubscriberEntry]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[AgUiEvent] = asyncio.Queue(maxsize=self._max_queue_size)
        entry: SubscriberEntry = (loop, queue)
        with self._lock:
            past = list(self._history[workspace_id]) if workspace_id in self._history else []
            self._subscribers.setdefault(workspace_id, set()).add(entry)
        return past, entry

    def _unregister(self, workspace_id: str, entry: SubscriberEntry) -> None:
        with self._lock:
            subs = self._subscribers.get(workspace_id)
            if subs is not None:
                subs.discard(entry)
                if not subs:
                    del self._subscribers[workspace_id]

    async def subscribe(self, workspace_id: str) -> AsyncIterator[AgUiEvent]:
        _, entry = self._register(workspace_id)
        _, queue = entry
        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            self._unregister(workspace_id, entry)

    async def stream_from_snapshot(
        self,
        workspace_id: str,
        *,
        replay_only: bool = False,
    ) -> AsyncIterator[AgUiEvent]:
        """Yield historical events and (unless replay_only) live events with zero drop window."""
        if replay_only:
            for ev in self.history(workspace_id):
                yield ev
            return

        past, entry = self._register(workspace_id)
        _, queue = entry
        try:
            for ev in past:
                yield ev
            while True:
                live_event = await queue.get()
                yield live_event
        finally:
            self._unregister(workspace_id, entry)

    @staticmethod
    def format_sse(event: AgUiEvent) -> str:
        data_json = event.model_dump_json()
        return f"id: {event.event_id}\nevent: {event.event_type}\ndata: {data_json}\n\n"
