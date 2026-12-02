import logging

from armand.audio.mixer import PCMFrameMixer
from armand.audio.source import MixedAudioSource
from armand.discord.gateway import ensure_voice_audio_playing


class FakeSource(MixedAudioSource):
    def __init__(self):
        super().__init__(PCMFrameMixer())
        self.restart_calls = 0

    def restart(self):
        self.restart_calls += 1


class FakeAudioPlayer:
    def __init__(self, owner):
        self.owner = owner

    def is_alive(self):
        return self.owner.player_alive


class FakeVoiceClient:
    def __init__(self):
        self.connected = True
        self.playing = False
        self.paused = False
        self.play_calls = 0
        self.last_source = None
        self.player_alive = False
        self._player = FakeAudioPlayer(self)

    def is_connected(self):
        return self.connected

    def is_playing(self):
        return self.playing

    def is_paused(self):
        return self.paused

    def play(self, source):
        if not self.connected:
            raise RuntimeError("not connected")
        if self.playing:
            raise RuntimeError("already playing")
        self.last_source = source
        self.play_calls += 1
        self.playing = True
        self.player_alive = True


def test_voice_audio_helper_restarts_source_after_player_ended():
    voice_client = FakeVoiceClient()
    source = FakeSource()

    assert ensure_voice_audio_playing(voice_client, source) is True
    assert voice_client.play_calls == 1
    assert source.restart_calls == 1
    assert voice_client.last_source is source

    # A live or deliberately paused player must never be replaced.
    assert ensure_voice_audio_playing(voice_client, source) is False
    voice_client.playing = False
    voice_client.paused = True
    assert ensure_voice_audio_playing(voice_client, source) is False
    assert source.restart_calls == 1

    # After an AudioPlayer exits during a failed voice recovery, the same
    # connected VoiceClient and source instance can safely be re-used.
    voice_client.paused = False
    voice_client.player_alive = True  # stop requested; player cleanup still running
    assert ensure_voice_audio_playing(voice_client, source) is False
    assert voice_client.play_calls == 1
    assert source.restart_calls == 1

    voice_client.player_alive = False  # old audio thread has completed cleanup
    assert ensure_voice_audio_playing(voice_client, source) is True
    assert voice_client.play_calls == 2
    assert source.restart_calls == 2


def test_voice_audio_helper_waits_until_transport_is_connected():
    voice_client = FakeVoiceClient()
    voice_client.connected = False
    source = FakeSource()

    assert ensure_voice_audio_playing(voice_client, source) is False
    assert voice_client.play_calls == 0
    assert source.restart_calls == 0
