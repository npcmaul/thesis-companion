from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from collections.abc import AsyncIterator

from backend.app.domain.models import AgUiEvent


class EventHub:
    """Per-workspace in-memory AG-UI pub/sub event hub with bounded replay history."""

    def __init__(self, *, max_history: int = 200) -> None:
        self._max_history = max_history
        self._history: dict[str, deque[AgUiEvent]] = defaultdict(
            lambda: deque(maxlen=self._max_history)
        )
        self._subscribers: dict[str, set[asyncio.Queue[AgUiEvent]]] = defaultdict(set)

    def publish(self, workspace_id: str, event: AgUiEvent) -> None:
        self._history[workspace_id].append(event)
        for queue in list(self._subscribers[workspace_id]):
            queue.put_nowait(event)

    def history(self, workspace_id: str) -> list[AgUiEvent]:
        return list(self._history[workspace_id])

    async def subscribe(self, workspace_id: str) -> AsyncIterator[AgUiEvent]:
        queue: asyncio.Queue[AgUiEvent] = asyncio.Queue()
        self._subscribers[workspace_id].add(queue)
        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            self._subscribers[workspace_id].discard(queue)

    @staticmethod
    def format_sse(event: AgUiEvent) -> str:
        data_json = event.model_dump_json()
        return f"id: {event.event_id}\nevent: {event.event_type}\ndata: {data_json}\n\n"
