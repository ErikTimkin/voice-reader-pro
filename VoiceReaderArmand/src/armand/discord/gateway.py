from __future__ import annotations

import asyncio
import logging

import discord

from armand.audio.source import MixedAudioSource


def ensure_voice_audio_playing(
    voice_client: discord.VoiceClient | None,
    audio_source: MixedAudioSource,
) -> bool:
    """Start or restart the PCM source if the voice transport is connected."""
    if voice_client is None or not voice_client.is_connected():
        return False
    if voice_client.is_playing() or voice_client.is_paused():
        return False
    # is_playing() becomes False as soon as AudioPlayer.stop() is requested,
    # before its thread has necessarily finished source.cleanup(). Wait until
    # the old player thread exits so it cannot close a freshly restarted source.
    player = getattr(voice_client, "_player", None)
    if player is not None and player.is_alive():
        return False
    audio_source.restart()
    voice_client.play(audio_source)
    return True


class _ArmandClient(discord.Client):
    def __init__(self, channel_id: int, audio_source: MixedAudioSource, logger: logging.Logger):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        super().__init__(intents=intents)
        self.channel_id = channel_id
        self.audio_source = audio_source
        self.log = logger
        self.voice_client: discord.VoiceClient | None = None
        self.connected_event = asyncio.Event()
        self.last_error: str | None = None

    async def on_ready(self) -> None:
        try:
            channel = self.get_channel(self.channel_id)
            if channel is None:
                channel = await self.fetch_channel(self.channel_id)
            if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                raise TypeError("Указанный ID не является голосовым каналом Discord")
            if self.voice_client and self.voice_client.is_connected():
                if self.voice_client.channel.id != channel.id:
                    await self.voice_client.move_to(channel)
            else:
                self.voice_client = await channel.connect(reconnect=True)

            if ensure_voice_audio_playing(self.voice_client, self.audio_source):
                self.log.info("Discord audio player запущен или восстановлен")
            self.connected_event.set()
            self.last_error = None
            self.log.info("Discord: бот подключён к каналу %s", channel.name)
        except Exception as exc:
            self.last_error = str(exc)
            self.log.exception("Не удалось подключить бота к голосовому каналу")

    async def on_disconnect(self) -> None:
        self.connected_event.clear()
        self.log.warning("Discord gateway disconnected")


class DiscordGateway:
    def __init__(self, token: str, channel_id: int, audio_source: MixedAudioSource, logger: logging.Logger):
        self.client = _ArmandClient(channel_id, audio_source, logger)
        self.token = token
        self.audio_source = audio_source
        self.log = logger
        self._task: asyncio.Task | None = None
        self._watch_task: asyncio.Task | None = None

    async def start(self, timeout: float = 45.0) -> None:
        self._task = asyncio.create_task(self.client.start(self.token), name="armand-discord-client")
        ready_wait = asyncio.create_task(self.client.connected_event.wait())
        try:
            done, _ = await asyncio.wait(
                {self._task, ready_wait},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if ready_wait in done and self.client.connected_event.is_set():
                self._watch_task = asyncio.create_task(
                    self._watch_voice_player(),
                    name="armand-discord-audio-watchdog",
                )
                return
            if self._task in done:
                await self._task
                raise RuntimeError("Discord session ended before voice connection was ready")
            raise TimeoutError(self.client.last_error or "Discord не подтвердил подключение за отведённое время")
        except BaseException:
            ready_wait.cancel()
            await asyncio.gather(ready_wait, return_exceptions=True)
            await self._stop_watchdog()
            try:
                await self.client.close()
            finally:
                if self._task and not self._task.done():
                    self._task.cancel()
                    await asyncio.gather(self._task, return_exceptions=True)
            raise

    async def _watch_voice_player(self) -> None:
        """Restart the audio player after the voice transport reconnects."""
        while True:
            await asyncio.sleep(1.0)
            voice_client = self.client.voice_client
            if voice_client is None or not voice_client.is_connected():
                continue
            if voice_client.is_playing() or voice_client.is_paused():
                continue
            try:
                if ensure_voice_audio_playing(voice_client, self.audio_source):
                    self.log.warning("Discord audio player восстановлен после остановки voice-потока")
            except Exception:
                self.log.exception("Не удалось восстановить Discord audio player")

    async def _stop_watchdog(self) -> None:
        task, self._watch_task = self._watch_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @property
    def connected(self) -> bool:
        return bool(self.client.voice_client and self.client.voice_client.is_connected())

    @property
    def channel_name(self) -> str | None:
        if self.client.voice_client and self.client.voice_client.channel:
            return self.client.voice_client.channel.name
        return None

    async def stop(self) -> None:
        await self._stop_watchdog()
        await self.client.close()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (asyncio.TimeoutError, Exception):
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
