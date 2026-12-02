from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path

from armand.audio.mixer import PCMFrameMixer


class FFmpegLoopingMusic:
    """Read a replaceable audio file as an endless 48 kHz stereo PCM stream."""

    def __init__(self, path: Path, ffmpeg: str = "ffmpeg") -> None:
        self.path = Path(path)
        self.ffmpeg = ffmpeg
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._stopped = False

    def start(self) -> None:
        if shutil.which(self.ffmpeg) is None:
            raise FileNotFoundError(f"FFmpeg не найден: {self.ffmpeg}")
        if not self.path.is_file():
            raise FileNotFoundError(f"Музыкальный файл не найден: {self.path}")
        with self._lock:
            self._stopped = False
            self._spawn()

    def _spawn(self) -> None:
        self._process = subprocess.Popen(
            [
                self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                "-stream_loop", "-1", "-re", "-i", str(self.path), "-vn",
                "-f", "s16le", "-ar", "48000", "-ac", "2",
                "-acodec", "pcm_s16le", "pipe:1",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )

    def read_frame(self) -> bytes:
        with self._lock:
            if self._stopped:
                return bytes(PCMFrameMixer.FRAME_BYTES)
            if self._process is None or self._process.poll() is not None:
                self._spawn()
            process = self._process
        assert process is not None and process.stdout is not None
        remaining = PCMFrameMixer.FRAME_BYTES
        chunks: list[bytes] = []
        while remaining:
            chunk = process.stdout.read(remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) < PCMFrameMixer.FRAME_BYTES:
            data += bytes(PCMFrameMixer.FRAME_BYTES - len(data))
        return data

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            process, self._process = self._process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
