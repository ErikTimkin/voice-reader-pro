from __future__ import annotations

import struct
import threading


class PCMFrameMixer:
    """Mix 20 ms, 48 kHz stereo s16le frames with smooth speech ducking."""

    SAMPLE_RATE = 48_000
    CHANNELS = 2
    FRAME_MS = 20
    SAMPLES_PER_CHANNEL = SAMPLE_RATE * FRAME_MS // 1000
    SAMPLE_COUNT = SAMPLES_PER_CHANNEL * CHANNELS
    FRAME_BYTES = SAMPLE_COUNT * 2

    def __init__(
        self,
        music_volume: float = 0.32,
        speech_volume: float = 1.0,
        duck_ratio: float = 0.22,
        attack: float = 0.35,
        release: float = 0.08,
    ) -> None:
        for name, value in (("music_volume", music_volume), ("speech_volume", speech_volume), ("duck_ratio", duck_ratio)):
            if not 0.0 <= value <= 2.0:
                raise ValueError(f"{name} must be between 0 and 2")
        if not 0.0 < attack <= 1.0 or not 0.0 < release <= 1.0:
            raise ValueError("attack and release must be in (0, 1]")
        self.music_volume = music_volume
        self.speech_volume = speech_volume
        self.duck_ratio = duck_ratio
        self.attack = attack
        self.release = release
        self._music_gain = music_volume
        self._settings_lock = threading.Lock()

    def update_levels(self, music_volume: float, speech_volume: float, duck_ratio: float) -> None:
        for name, value in (("music_volume", music_volume), ("speech_volume", speech_volume), ("duck_ratio", duck_ratio)):
            if not 0.0 <= value <= 2.0:
                raise ValueError(f"{name} must be between 0 and 2")
        with self._settings_lock:
            self.music_volume = music_volume
            self.speech_volume = speech_volume
            self.duck_ratio = duck_ratio

    @classmethod
    def _normalize_frame(cls, frame: bytes | None) -> bytes:
        if frame is None:
            return bytes(cls.FRAME_BYTES)
        if len(frame) == cls.FRAME_BYTES:
            return frame
        if len(frame) > cls.FRAME_BYTES:
            return frame[: cls.FRAME_BYTES]
        return frame + bytes(cls.FRAME_BYTES - len(frame))

    def mix(self, music_frame: bytes | None, speech_frame: bytes | None) -> bytes:
        music = struct.unpack("<1920h", self._normalize_frame(music_frame))
        speech_active = speech_frame is not None
        speech = struct.unpack("<1920h", self._normalize_frame(speech_frame))
        with self._settings_lock:
            music_volume = self.music_volume
            speech_volume = self.speech_volume
            duck_ratio = self.duck_ratio
        # Background music is audible only while speech frames are being played.
        # During speech it stays underneath the voice at the configured duck ratio;
        # when speech ends it smoothly fades to silence.
        target_gain = music_volume * duck_ratio if speech_active else 0.0
        smoothing = self.attack if target_gain < self._music_gain else self.release
        self._music_gain += (target_gain - self._music_gain) * smoothing

        mixed = [0] * self.SAMPLE_COUNT
        for index, (music_sample, speech_sample) in enumerate(zip(music, speech)):
            value = music_sample * self._music_gain + speech_sample * speech_volume
            mixed[index] = max(-32768, min(32767, round(value)))
        return struct.pack("<1920h", *mixed)

    @property
    def current_music_gain(self) -> float:
        return self._music_gain
