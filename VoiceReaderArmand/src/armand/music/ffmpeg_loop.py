from __future__ import annotations

import shutil
import subprocess
import threading
import time
from pathlib import Path

from armand.audio.mixer import PCMFrameMixer


class FFmpegLoopingMusic:
    """Read a replaceable audio file as an endless 48 kHz stereo PCM stream."""

    RESTART_BASE_DELAY = 0.25
    RESTART_MAX_DELAY = 5.0
    RESTART_MAX_ATTEMPTS = 8

    def __init__(self, path: Path, ffmpeg: str = "ffmpeg") -> None:
        self.path = Path(path)
        self.ffmpeg = ffmpeg
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._stopped = False
        self._restart_attempt = 0
        self._restart_after = 0.0

    def start(self) -> None:
        if shutil.which(self.ffmpeg) is None:
            raise FileNotFoundError(f"FFmpeg не найден: {self.ffmpeg}")
        if not self.path.is_file():
            raise FileNotFoundError(f"Музыкальный файл не найден: {self.path}")
        with self._lock:
            if self._process is not None and self._process.poll() is None and not self._stopped:
                return
            self._stopped = False
            self._restart_attempt = 0
            self._restart_after = 0.0
            self._spawn()

    def _spawn(self) -> None:
        # Discord's AudioPlayer already paces AudioSource.read() at 20 ms.
        # FFmpeg must fill the pipe ahead of playback; adding -re here would
        # rate-limit reads a second time and slow the Discord stream down.
        self._process = subprocess.Popen(
            [
                self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                "-stream_loop", "-1", "-i", str(self.path), "-vn",
                "-f", "s16le", "-ar", "48000", "-ac", "2",
                "-acodec", "pcm_s16le", "pipe:1",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )

    def _schedule_restart(self) -> None:
        self._restart_attempt = min(self._restart_attempt + 1, self.RESTART_MAX_ATTEMPTS)
        delay = min(
            self.RESTART_MAX_DELAY,
            self.RESTART_BASE_DELAY * (2 ** (self._restart_attempt - 1)),
        )
        self._restart_after = time.monotonic() + delay

    def read_frame(self) -> bytes:
        silence = bytes(PCMFrameMixer.FRAME_BYTES)
        with self._lock:
            if self._stopped:
                return silence

            process = self._process
            if process is not None and process.poll() is not None:
                self._process = None
                try:
                    process.wait(timeout=0)
                except subprocess.TimeoutExpired:
                    pass
                self._schedule_restart()
                process = None

            if process is None:
                if time.monotonic() < self._restart_after:
                    return silence
                try:
                    self._spawn()
                except OSError:
                    self._schedule_restart()
                    return silence
                process = self._process

        if process is None or process.stdout is None:
            return silence

        remaining = PCMFrameMixer.FRAME_BYTES
        chunks: list[bytes] = []
        while remaining:
            try:
                chunk = process.stdout.read(remaining)
            except OSError:
                chunk = b""
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)

        data = b"".join(chunks)
        if len(data) < PCMFrameMixer.FRAME_BYTES:
            data += bytes(PCMFrameMixer.FRAME_BYTES - len(data))

        # Reset the backoff only after a complete frame proves that the new
        # process is producing audio, not merely because Popen succeeded.
        if remaining == 0:
            with self._lock:
                if self._process is process:
                    self._restart_attempt = 0
                    self._restart_after = 0.0
        return data

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            process, self._process = self._process, None
        if process is None:
            return

        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                # Reap the killed child as well; kill() alone does not wait
                # for process exit and can leave a handle/zombie behind.
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        else:
            try:
                process.wait(timeout=0)
            except subprocess.TimeoutExpired:
                pass
