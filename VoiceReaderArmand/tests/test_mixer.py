import struct

import pytest

from armand.audio.mixer import PCMFrameMixer


def constant_frame(value: int) -> bytes:
    return struct.pack("<1920h", *([value] * 1920))


def first_sample(frame: bytes) -> int:
    return struct.unpack("<h", frame[:2])[0]


def test_mixer_silences_music_when_there_is_no_speech():
    mixer = PCMFrameMixer(music_volume=0.5, speech_volume=1.0, attack=1.0)
    out = mixer.mix(constant_frame(1000), None)
    assert first_sample(out) == 0
    assert mixer.current_music_gain == 0


def test_speech_ducks_music_without_cutting_it_off():
    mixer = PCMFrameMixer(music_volume=0.5, speech_volume=1.0, duck_ratio=0.2, attack=1.0)
    music = constant_frame(1000)
    speech = constant_frame(4000)
    out = mixer.mix(music, speech)
    assert first_sample(out) == 4100
    assert mixer.current_music_gain == pytest.approx(0.1)


def test_music_fades_out_smoothly_after_speech():
    mixer = PCMFrameMixer(music_volume=0.5, duck_ratio=0.2, attack=0.35, release=0.25)
    music = constant_frame(1000)
    for _ in range(20):
        mixer.mix(music, constant_frame(1000))
    ducked = mixer.current_music_gain
    out = mixer.mix(music, None)
    assert 0 < mixer.current_music_gain < ducked
    assert first_sample(out) < 1000 * ducked


def test_music_volume_and_duck_ratio_control_background_level_during_speech():
    mixer = PCMFrameMixer(music_volume=0.6, duck_ratio=0.25, attack=1.0)
    mixer.mix(constant_frame(1000), constant_frame(0))
    assert mixer.current_music_gain == pytest.approx(0.15)
