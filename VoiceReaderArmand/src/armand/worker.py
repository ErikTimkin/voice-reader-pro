from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from armand.audio.mixer import PCMFrameMixer
from armand.audio.source import MixedAudioSource
from armand.queue import SpeechQueue
from armand.tts.tera import TeraTTS
from armand.tts.normalize import normalize_numbers_for_speech


class SpeechWorker:
    """Generate each queued utterance and stream decoded PCM to the Discord source."""

    def __init__(
        self,
        queue: SpeechQueue,
        tts: TeraTTS,
        source: MixedAudioSource,
        ffmpeg: str,
        temp_dir: Path,
        logger: logging.Logger,
    ) -> None:
        self.queue = queue
        self.tts = tts
        self.source = source
        self.ffmpeg = ffmpeg
        self.temp_dir = Path(temp_dir)
        self.log = logger
        self._loop: asyncio.AbstractEventLoop | None = None
        self._finished: dict[str, asyncio.Event] = {}
        self.source.on_item_finished = self._notify_finished

    def _notify_finished(self, item_id: str) -> None:
        event = self._finished.get(item_id)
        if event and self._loop:
            self._loop.call_soon_threadsafe(event.set)

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        while True:
            item = await self.queue.get()
            wav_path = self.temp_dir / f"{item.id}.wav"
            try:
                self.log.info("Генерирую речь: %s", item.text[:100])
                speech_text = normalize_numbers_for_speech(item.text)
                synthesis = asyncio.create_task(
                    asyncio.to_thread(self.tts.synthesize_to_wav, speech_text, wav_path, item.voice_style)
                )
                try:
                    await asyncio.shield(synthesis)
                except asyncio.CancelledError:
                    # to_thread cannot be force-cancelled; wait for its file write and
                    # model lock to finish before deleting the WAV or unloading ONNX.
                    await asyncio.gather(synthesis, return_exceptions=True)
                    raise
                finished = asyncio.Event()
                self._finished[item.id] = finished
                await self._stream_wav(wav_path, item.id)
                await asyncio.wait_for(finished.wait(), timeout=240)
                self.log.info("Озвучивание завершено: %s", item.id)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.log.exception("Не удалось озвучить сообщение %s", item.id)
            finally:
                self._finished.pop(item.id, None)
                await self.queue.complete(item.id)
                wav_path.unlink(missing_ok=True)

    async def _stream_wav(self, wav_path: Path, item_id: str) -> None:
        process = await asyncio.create_subprocess_exec(
            self.ffmpeg,
            "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(wav_path),
            "-f", "s16le", "-ar", str(PCMFrameMixer.SAMPLE_RATE), "-ac", str(PCMFrameMixer.CHANNELS),
            "-acodec", "pcm_s16le", "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert process.stdout is not None
        frame_size = PCMFrameMixer.FRAME_BYTES
        try:
            while True:
                try:
                    chunk = await process.stdout.readexactly(frame_size)
                except asyncio.IncompleteReadError as exc:
                    chunk = exc.partial
                    if not chunk:
                        break
                    chunk += bytes(frame_size - len(chunk))
                    await asyncio.to_thread(self.source.push_frame, item_id, chunk)
                    break
                await asyncio.to_thread(self.source.push_frame, item_id, chunk)
            return_code = await process.wait()
            if return_code != 0:
                raise RuntimeError(f"FFmpeg audio decode failed with exit code {return_code}")
            await asyncio.to_thread(self.source.finish_item, item_id)
        except BaseException:
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise
