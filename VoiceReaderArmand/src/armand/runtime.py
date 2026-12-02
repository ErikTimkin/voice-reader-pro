from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

from aiohttp import web

from armand.audio.mixer import PCMFrameMixer
from armand.audio.source import MixedAudioSource
from armand.config import Settings
from armand.discord.gateway import DiscordGateway
from armand.music.ffmpeg_loop import FFmpegLoopingMusic
from armand.queue import SpeechQueue
from armand.tts.tera import TeraTTS
from armand.web.server import create_app
from armand.worker import SpeechWorker


class ArmandRuntime:
    def __init__(self, settings: Settings, logger: logging.Logger | None = None) -> None:
        settings.validate()
        self.settings = settings
        self.log = logger or logging.getLogger("voice-reader-armand")
        self.queue = SpeechQueue(settings.max_queue_items, settings.max_text_chars)
        self.music: FFmpegLoopingMusic | None = None
        if settings.music_path and settings.music_path.is_file() and shutil.which(settings.ffmpeg_path):
            self.music = FFmpegLoopingMusic(settings.music_path, settings.ffmpeg_path)
        self.mixer = PCMFrameMixer(settings.music_volume, settings.speech_volume, settings.duck_ratio)
        self.audio_source = MixedAudioSource(self.mixer, self.music)
        self.tts = TeraTTS(settings.model_dir, self.log.info)
        self.gateway: DiscordGateway | None = None
        self.worker_task: asyncio.Task | None = None
        self.runner: web.AppRunner | None = None

    def status(self) -> dict:
        return {
            "discord_connected": bool(self.gateway and self.gateway.connected),
            "voice_channel": self.gateway.channel_name if self.gateway else None,
            "music_available": bool(self.audio_source.music and self.settings.music_path and self.settings.music_path.is_file()),
            "tts_model_available": (self.settings.model_dir / "teratts.py").is_file(),
            "music_volume": self.mixer.music_volume,
            "speech_volume": self.mixer.speech_volume,
            "duck_ratio": self.mixer.duck_ratio,
            "voice_style": self.settings.voice_style,
        }

    async def start(self) -> None:
        if self.music:
            self.music.start()
            self.log.info("Фоновая музыка запущена: %s", self.settings.music_path)
        app = create_app(self.queue, self.status, self.update_audio, self.reload_music, self.settings.voice_style)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.settings.host, self.settings.port)
        await site.start()
        self.log.info("Веб-интерфейс: http://%s:%s", self.settings.host, self.settings.port)

        if not self.settings.discord_token or not self.settings.voice_channel_id:
            self.log.warning("Discord не настроен: задайте ARMAND_DISCORD_TOKEN и ARMAND_VOICE_CHANNEL_ID")
            return
        self.gateway = DiscordGateway(self.settings.discord_token, self.settings.voice_channel_id, self.audio_source, self.log)
        try:
            await self.gateway.start()
        except Exception:
            self.log.exception("Discord не подключился; веб-интерфейс оставлен доступным, очередь не будет озвучиваться")
            return
        worker = SpeechWorker(
            self.queue,
            self.tts,
            self.audio_source,
            self.settings.ffmpeg_path,
            self.settings.app_dir / "data" / "generated",
            self.log,
        )
        self.worker_task = asyncio.create_task(worker.run(), name="armand-speech-worker")
        self.log.info("Voice Reader Armand готов к работе")

    def update_audio(self, values: dict[str, float]) -> None:
        self.mixer.update_levels(values["music_volume"], values["speech_volume"], values["duck_ratio"])

    def reload_music(self) -> None:
        if not self.settings.music_path:
            raise FileNotFoundError("Путь к музыкальному файлу не настроен")
        self.audio_source.replace_music(self.settings.music_path, self.settings.ffmpeg_path)
        self.music = self.audio_source.music
        self.log.info("Фоновая музыка перезапущена: %s", self.settings.music_path)

    async def stop(self) -> None:
        if self.worker_task:
            self.worker_task.cancel()
            await asyncio.gather(self.worker_task, return_exceptions=True)
            self.worker_task = None
        if self.gateway:
            await self.gateway.stop()
            self.gateway = None
        self.audio_source.cleanup()
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
        await asyncio.to_thread(self.tts.unload)
        self.log.info("Voice Reader Armand остановлен")
