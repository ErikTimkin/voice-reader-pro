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

    def restart(self) -> None:
        """Reopen the source after discord.py stops its audio player.

        discord.py calls AudioSource.cleanup() whenever its player exits,
        including after a voice reconnect timeout. The source object is reused
        by Armand's watchdog, so cleanup must be reversible until runtime
        shutdown explicitly discards this source.
        """
        with self._music_lock:
            if not self._closed:
                return
            if self.music is not None:
                self.music.start()
            self._closed = False

    def read(self) -> bytes:
        with self._music_lock:
            if self._closed:
                return b""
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
        # Keep the music object so a voice-player restart can call restart().
        # Runtime shutdown also calls cleanup, but its Discord watchdog is
        # stopped first and will never reopen this source.
        with self._music_lock:
            if self._closed:
                return
            self._closed = True
            if self.music is not None:
                self.music.stop()
