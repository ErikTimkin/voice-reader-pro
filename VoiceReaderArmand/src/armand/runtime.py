from __future__ import annotations

import asyncio
import logging
import secrets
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
from armand.web.tunnel import CloudflaredQuickTunnel
from armand.worker import SpeechWorker


class ArmandRuntime:
    def __init__(self, settings: Settings, logger: logging.Logger | None = None) -> None:
        settings.validate()
        self.settings = settings
        self.log = logger or logging.getLogger("voice-reader-armand")
        self.web_access_token = secrets.token_urlsafe(32)
        self.tunnel = CloudflaredQuickTunnel(settings.cloudflared_path)
        self.public_url: str | None = None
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
        self._start_attempted = False
        self._stopped = False

    @property
    def access_url(self) -> str:
        return f"http://{self.settings.host}:{self.settings.port}/?access={self.web_access_token}"

    async def create_share_link(self) -> str:
        base_url = await self.tunnel.start(f"http://127.0.0.1:{self.settings.port}")
        self.public_url = f"{base_url}/?access={self.web_access_token}"
        self.log.info("Временная публичная ссылка создана (секрет не выводится в журнал).")
        return self.public_url

    async def stop_share_link(self) -> None:
        await self.tunnel.stop()
        self.public_url = None
        self.log.info("Публичная ссылка закрыта.")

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
            "share_link_active": bool(self.tunnel.running and self.public_url),
        }

    async def start(self) -> None:
        if self._start_attempted or self._stopped:
            raise RuntimeError("Экземпляр ArmandRuntime можно запустить только один раз; создай новый экземпляр")
        self._start_attempted = True
        try:
            if self.music:
                self.music.start()
                self.log.info("Фоновая музыка запущена: %s", self.settings.music_path)
            app = create_app(
                self.queue, self.status, self.update_audio, self.reload_music,
                self.settings.voice_style, self.web_access_token,
            )
            self.runner = web.AppRunner(app, access_log=None)
            await self.runner.setup()
            site = web.TCPSite(self.runner, self.settings.host, self.settings.port)
            await site.start()
            self.log.info(
                "Локальный веб-интерфейс запущен на http://%s:%s (секрет не выводится)",
                self.settings.host,
                self.settings.port,
            )

            if not self.settings.discord_token or not self.settings.voice_channel_id:
                self.log.warning("Discord не настроен: задайте ARMAND_DISCORD_TOKEN и ARMAND_VOICE_CHANNEL_ID")
                return

            self.gateway = DiscordGateway(
                self.settings.discord_token,
                self.settings.voice_channel_id,
                self.audio_source,
                self.log,
            )
            try:
                await self.gateway.start()
            except Exception:
                failed_gateway, self.gateway = self.gateway, None
                if failed_gateway is not None:
                    try:
                        await failed_gateway.stop()
                    except Exception:
                        self.log.exception("Ошибка при очистке неудачного Discord-подключения")
                self.log.exception(
                    "Discord не подключился; веб-интерфейс оставлен доступным, очередь не будет озвучиваться"
                )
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
        except BaseException:
            self.log.exception("Ошибка запуска Armand; очищаю частично запущенные сервисы")
            try:
                await self.stop()
            except Exception:
                self.log.exception("Не удалось полностью очистить ресурсы после ошибки запуска")
            raise

    def update_audio(self, values: dict[str, float]) -> None:
        self.mixer.update_levels(values["music_volume"], values["speech_volume"], values["duck_ratio"])

    def reload_music(self) -> None:
        if not self.settings.music_path:
            raise FileNotFoundError("Путь к музыкальному файлу не настроен")
        self.audio_source.replace_music(self.settings.music_path, self.settings.ffmpeg_path)
        self.music = self.audio_source.music
        self.log.info("Фоновая музыка перезапущена: %s", self.settings.music_path)

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True

        try:
            await self.stop_share_link()
        except Exception:
            self.log.exception("Не удалось остановить публичную ссылку")

        worker, self.worker_task = self.worker_task, None
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

        gateway, self.gateway = self.gateway, None
        if gateway:
            try:
                await gateway.stop()
            except Exception:
                self.log.exception("Не удалось корректно остановить Discord-клиент")

        try:
            self.audio_source.cleanup()
        except Exception:
            self.log.exception("Не удалось корректно остановить аудиосистему")

        runner, self.runner = self.runner, None
        if runner:
            try:
                await runner.cleanup()
            except Exception:
                self.log.exception("Не удалось корректно остановить веб-сервер")

        try:
            await asyncio.to_thread(self.tts.unload)
        except Exception:
            self.log.exception("Не удалось полностью освободить TTS-модель")

        self.log.info("Voice Reader Armand остановлен")
