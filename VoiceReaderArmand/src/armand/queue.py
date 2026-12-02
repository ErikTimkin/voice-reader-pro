from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class SpeechItem:
    id: str
    text: str
    voice_style: str
    created_at: str

    @classmethod
    def create(cls, text: str, voice_style: str) -> "SpeechItem":
        return cls(
            id=uuid4().hex,
            text=text,
            voice_style=voice_style,
            created_at=datetime.now(timezone.utc).isoformat(),
        )


class SpeechQueue:
    """Async FIFO queue with a separately tracked in-flight item."""

    def __init__(self, max_items: int = 100, max_text_chars: int = 1500):
        if max_items < 1 or max_text_chars < 1:
            raise ValueError("queue limits must be positive")
        self.max_items = max_items
        self.max_text_chars = max_text_chars
        self._items: deque[SpeechItem] = deque()
        self._active: SpeechItem | None = None
        self._condition = asyncio.Condition()

    async def put(self, text: str, voice_style: str = "ru_m5") -> SpeechItem:
        normalized = " ".join(str(text).split())
        if not normalized:
            raise ValueError("Текст пустой")
        if len(normalized) > self.max_text_chars:
            raise ValueError(f"Максимальная длина сообщения — {self.max_text_chars} символов")
        if voice_style not in {"ru_m5", "eng_m4"}:
            raise ValueError("Неизвестный голосовой профиль")
        async with self._condition:
            if len(self._items) >= self.max_items:
                raise OverflowError("Очередь заполнена")
            item = SpeechItem.create(normalized, voice_style)
            self._items.append(item)
            self._condition.notify(1)
            return item

    async def get(self) -> SpeechItem:
        async with self._condition:
            await self._condition.wait_for(lambda: bool(self._items))
            self._active = self._items.popleft()
            return self._active

    async def complete(self, item_id: str) -> None:
        async with self._condition:
            if self._active and self._active.id == item_id:
                self._active = None
            self._condition.notify_all()

    async def clear_pending(self) -> int:
        async with self._condition:
            count = len(self._items)
            self._items.clear()
            return count

    async def snapshot(self) -> dict:
        async with self._condition:
            return {
                "active": self._serialize(self._active) if self._active else None,
                "items": [self._serialize(item) for item in self._items],
                "pending": len(self._items),
            }

    @staticmethod
    def _serialize(item: SpeechItem) -> dict:
        return {
            "id": item.id,
            "text": item.text,
            "voice_style": item.voice_style,
            "created_at": item.created_at,
        }
