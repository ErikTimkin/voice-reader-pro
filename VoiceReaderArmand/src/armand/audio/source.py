from __future__ import annotations

import threading
from pathlib import Path
from queue import Empty, Queue
from typing import Callable

import discord

from armand.audio.mixer import PCMFrameMixer
from armand.music.ffmpeg_loop import FFmpegLoopingMusic


class MixedAudioSource(discord.AudioSource):
    """Discord PCM source mixing a looping music bed with queued speech frames."""

    def __init__(
        self,
        mixer: PCMFrameMixer,
        music: FFmpegLoopingMusic | None = None,
        on_item_finished: Callable[[str], None] | None = None,
        queue_frames: int = 180,
    ) -> None:
        self.mixer = mixer
        self.music = music
        self.on_item_finished = on_item_finished
        self._frames: Queue[tuple[str, bytes | None]] = Queue(maxsize=queue_frames)
        self._closed = False
        self._music_lock = threading.Lock()

    def push_frame(self, item_id: str, frame: bytes) -> None:
        if len(frame) != PCMFrameMixer.FRAME_BYTES:
            frame = PCMFrameMixer._normalize_frame(frame)
        self._frames.put((item_id, frame), timeout=5)

    def finish_item(self, item_id: str) -> None:
        self._frames.put((item_id, None), timeout=5)

    def replace_music(self, path: Path, ffmpeg: str = "ffmpeg") -> None:
        replacement = FFmpegLoopingMusic(path, ffmpeg)
        replacement.start()
        with self._music_lock:
            previous, self.music = self.music, replacement
        if previous is not None:
            previous.stop()

    def read(self) -> bytes:
        if self._closed:
            return b""
        with self._music_lock:
            music = self.music
        music_frame = music.read_frame() if music else None
        speech_frame = None
        try:
            item_id, frame = self._frames.get_nowait()
            if frame is None:
                if self.on_item_finished:
                    self.on_item_finished(item_id)
            else:
                speech_frame = frame
        except Empty:
            pass
        return self.mixer.mix(music_frame, speech_frame)

    def is_opus(self) -> bool:
        return False

    def cleanup(self) -> None:
        self._closed = True
        with self._music_lock:
            music, self.music = self.music, None
        if music:
            music.stop()
