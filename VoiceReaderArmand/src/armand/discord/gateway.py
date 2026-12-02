from __future__ import annotations

import asyncio
import logging

import discord

from armand.audio.source import MixedAudioSource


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
            if not self.voice_client.is_playing():
                self.voice_client.play(self.audio_source)
            self.connected_event.set()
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
        self._task: asyncio.Task | None = None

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
                return
            if self._task in done:
                await self._task
                raise RuntimeError("Discord session ended before voice connection was ready")
            raise TimeoutError(self.client.last_error or "Discord не подтвердил подключение за отведённое время")
        except BaseException:
            ready_wait.cancel()
            await asyncio.gather(ready_wait, return_exceptions=True)
            try:
                await self.client.close()
            finally:
                if self._task and not self._task.done():
                    self._task.cancel()
                    await asyncio.gather(self._task, return_exceptions=True)
            raise

    @property
    def connected(self) -> bool:
        return bool(self.client.voice_client and self.client.voice_client.is_connected())

    @property
    def channel_name(self) -> str | None:
        if self.client.voice_client and self.client.voice_client.channel:
            return self.client.voice_client.channel.name
        return None

    async def stop(self) -> None:
        await self.client.close()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (asyncio.TimeoutError, Exception):
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
