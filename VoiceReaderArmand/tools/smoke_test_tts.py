from __future__ import annotations

import sys
import time
import wave
from pathlib import Path

from armand.tts.tera import TeraTTS


def main() -> None:
    # Hosted Windows runners may start with a legacy console code page such
    # as cp1252. The model logs Russian status messages, so force UTF-8 output
    # for this diagnostic process rather than mistaking a console encoding
    # failure for a TTS inference failure.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")

    model_dir = Path("voices") / "teratts"
    if not (model_dir / "teratts.py").is_file():
        raise FileNotFoundError(f"TeraTTSv2 model not found: {model_dir}")

    phrases = {
        "ru_m5": "Привет! Это проверка русского голоса Voice Reader Armand.",
        "eng_m4": "Проверка второго голосового профиля Voice Reader Armand.",
    }
    tts = TeraTTS(model_dir)
    output_dir = Path("test-output") / "tts"
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        load_started = time.perf_counter()
        tts.load()
        load_elapsed = time.perf_counter() - load_started
        print(f"TeraTTSv2 model load: {load_elapsed:.2f}s", flush=True)

        for style, phrase in phrases.items():
            target = output_dir / f"{style}.wav"
            started = time.perf_counter()
            size_bytes, audio_seconds = tts.synthesize_to_wav(phrase, target, style)
            elapsed = time.perf_counter() - started

            with wave.open(str(target), "rb") as wav:
                channels = wav.getnchannels()
                sample_width = wav.getsampwidth()
                sample_rate = wav.getframerate()
                frame_count = wav.getnframes()

            if channels != 1 or sample_width != 2 or sample_rate != TeraTTS.SAMPLE_RATE:
                raise RuntimeError(
                    f"{style}: unexpected WAV format: "
                    f"{channels} ch, {sample_width * 8} bit, {sample_rate} Hz"
                )
            if frame_count <= 0 or size_bytes <= 44 or audio_seconds <= 0:
                raise RuntimeError(f"{style}: TeraTTSv2 generated an empty WAV")

            duration_from_wav = frame_count / sample_rate
            if abs(duration_from_wav - audio_seconds) > 0.05:
                raise RuntimeError(f"{style}: WAV duration metadata does not match the generated audio")

            real_time_factor = elapsed / audio_seconds
            print(
                f"{style}: WAV OK, {size_bytes} bytes, "
                f"audio={audio_seconds:.2f}s, inference={elapsed:.2f}s, "
                f"RTF={real_time_factor:.2f}, file={target}",
                flush=True,
            )
    finally:
        tts.unload()


if __name__ == "__main__":
    main()
