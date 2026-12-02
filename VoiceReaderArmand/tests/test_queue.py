import pytest

from armand.queue import SpeechQueue


@pytest.mark.asyncio
async def test_fifo_and_active_item_survives_pending_clear():
    queue = SpeechQueue(max_items=4)
    first = await queue.put("Первое сообщение")
    second = await queue.put("Второе сообщение")
    active = await queue.get()
    assert active.id == first.id
    assert await queue.clear_pending() == 1
    snapshot = await queue.snapshot()
    assert snapshot["active"]["id"] == first.id
    assert snapshot["items"] == []
    await queue.complete(first.id)
    assert (await queue.snapshot())["active"] is None
    assert second.id != first.id


@pytest.mark.asyncio
async def test_rejects_empty_oversized_and_unknown_voice():
    queue = SpeechQueue(max_text_chars=5)
    with pytest.raises(ValueError):
        await queue.put("   ")
    with pytest.raises(ValueError):
        await queue.put("слишком длинно")
    with pytest.raises(ValueError):
        await queue.put("hello", "unknown")
