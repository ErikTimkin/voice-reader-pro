from armand.audio.mixer import PCMFrameMixer
from armand.audio.source import MixedAudioSource


class FakeMusic:
    def __init__(self):
        self.start_calls = 0
        self.stop_calls = 0
        self.frame_calls = 0

    def start(self):
        self.start_calls += 1

    def stop(self):
        self.stop_calls += 1

    def read_frame(self):
        self.frame_calls += 1
        return bytes([1]) * PCMFrameMixer.FRAME_BYTES


def test_source_cleanup_can_be_reversed_for_voice_player_recovery():
    music = FakeMusic()
    source = MixedAudioSource(PCMFrameMixer(), music)

    first_frame = source.read()
    assert len(first_frame) == PCMFrameMixer.FRAME_BYTES
    assert music.frame_calls == 1

    source.cleanup()
    source.cleanup()
    assert source.read() == b""
    assert music.stop_calls == 1

    source.restart()
    source.restart()
    second_frame = source.read()
    assert len(second_frame) == PCMFrameMixer.FRAME_BYTES
    assert music.start_calls == 1
    assert music.frame_calls == 2


def test_cleanup_without_music_can_restart_source():
    source = MixedAudioSource(PCMFrameMixer())
    source.cleanup()
    assert source.read() == b""

    source.restart()
    frame = source.read()
    assert len(frame) == PCMFrameMixer.FRAME_BYTES
