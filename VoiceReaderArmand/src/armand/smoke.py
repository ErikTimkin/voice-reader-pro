from __future__ import annotations

import io
import os
import subprocess
import tempfile
import time
import traceback
import wave
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from armand.audio.mixer import PCMFrameMixer
from armand.config import Settings
from armand.music.ffmpeg_loop import FFmpegLoopingMusic
from armand.tts.tera import TeraTTS


def run_packaged_smoke() -> None:
    """Exercise assets and runtime dependencies from the frozen one-file EXE."""
    # Create a diagnostic file before reading any settings or importing
    # optional Windows backends, so even bootstrap failures leave evidence.
    local_app_data = Path(
        os.getenv("LOCALAPPDATA") or os.getenv("XDG_DATA_HOME") or tempfile.gettempdir()
    )
    output_dir = local_app_data / "VoiceReaderArmand" / "smoke"
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "packaged-smoke-report.txt"
    report_path.write_text("Voice Reader Armand packaged self-test\n", encoding="utf-8")

    def log(message: str) -> None:
        with report_path.open("a", encoding="utf-8") as report:
            report.write(str(message) + "\n")

    tts: TeraTTS | None = None
    music: FFmpegLoopingMusic | None = None

    try:
        settings = Settings.from_env()
        if settings.data_dir / "smoke" != output_dir:
            log(f"NOTE: Settings.data_dir resolves to {settings.data_dir}")

        # In a frozen build these paths must resolve into the one-file
        # extraction directory, while mutable test output stays in LOCALAPPDATA.
        if not (settings.model_dir / "teratts.py").is_file():
            raise FileNotFoundError(f"Bundled TeraTTSv2 model not found: {settings.model_dir}")
        ffmpeg = Path(settings.ffmpeg_path)
        cloudflared = Path(settings.cloudflared_path)
        if not ffmpeg.is_file():
            raise FileNotFoundError(f"Bundled FFmpeg not found: {ffmpeg}")
        if not cloudflared.is_file():
            raise FileNotFoundError(f"Bundled cloudflared not found: {cloudflared}")
        log(f"Bundle paths OK: model={settings.model_dir}, ffmpeg={ffmpeg}, cloudflared={cloudflared}")

        # Confirm that the Discord voice fork, Opus DLL, DAVE and credential
        # backend survived PyInstaller collection. This still does not connect
        # to a real Discord guild or validate live networking.
        import discord
        from discord import opus
        from discord.voice_state import has_dave
        import importlib

        if not has_dave:
            raise RuntimeError("Discord DAVE voice support (davey) is missing from the packaged EXE")
        opus_encoder = opus.Encoder()
        opus_packet = opus_encoder.encode(
            bytes(PCMFrameMixer.FRAME_BYTES),
            opus_encoder.SAMPLES_PER_FRAME,
        )
        if not opus_packet or not opus.is_loaded():
            raise RuntimeError("discord.py could not load libopus or encode a PCM frame")
        log(
            f"Discord voice runtime OK: discord.py {discord.__version__}, "
            f"DAVE enabled, Opus={opus.Encoder.get_opus_version()}, "
            f"test packet={len(opus_packet)} bytes"
        )
        del opus_encoder

        keyring_windows = importlib.import_module("keyring.backends.Windows")
        log(f"Windows Credential Manager backend import OK: {keyring_windows.__name__}")

        # A windowed PyInstaller EXE has no console. Capture any incidental
        # stdout/stderr from third-party model code while keeping the report.
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            tts = TeraTTS(settings.model_dir, log)
            load_started = time.perf_counter()
            tts.load()
            model_load_seconds = time.perf_counter() - load_started
            log(f"TeraTTSv2 model loaded from bundled assets in {model_load_seconds:.2f}s")

            phrases = {
                "ru_m5": "Привет! Проверка встроенного русского голоса Voice Reader Armand.",
                "eng_m4": "Проверка второго встроенного голосового профиля Voice Reader Armand.",
            }
            for style, phrase in phrases.items():
                target = output_dir / f"{style}.wav"
                started = time.perf_counter()
                size_bytes, audio_seconds = tts.synthesize_to_wav(phrase, target, style)
                elapsed = time.perf_counter() - started
                with wave.open(str(target), "rb") as wav:
                    channels = wav.getnchannels()
                    width = wav.getsampwidth()
                    rate = wav.getframerate()
                    frame_count = wav.getnframes()
                if channels != 1 or width != 2 or rate != TeraTTS.SAMPLE_RATE or frame_count <= 0:
                    raise RuntimeError(f"{style}: packaged TTS produced an invalid WAV")
                if size_bytes <= 44 or audio_seconds <= 0:
                    raise RuntimeError(f"{style}: packaged TTS produced empty audio")
                log(
                    f"{style}: packaged WAV OK, {size_bytes} bytes, "
                    f"audio={audio_seconds:.2f}s, inference={elapsed:.2f}s"
                )

            # Generate a short real WAV with the embedded FFmpeg and pass it
            # through the same looping PCM source used by the Discord mixer.
            loop_input = output_dir / "ffmpeg-loop-source.wav"
            subprocess.run(
                [
                    str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.08",
                    "-ac", "2", "-c:a", "pcm_s16le", "-y", str(loop_input),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            music = FFmpegLoopingMusic(loop_input, str(ffmpeg))
            music.start()
            frames = [music.read_frame() for _ in range(10)]
            if any(len(frame) != PCMFrameMixer.FRAME_BYTES for frame in frames):
                raise RuntimeError("Packaged FFmpeg returned invalid PCM frame size")
            if not all(any(frame) for frame in frames):
                raise RuntimeError("Packaged FFmpeg returned silent or incomplete looping PCM frames")
            music.stop()
            music = None
            log(
                f"Packaged FFmpeg loop OK: 10 x {PCMFrameMixer.FRAME_BYTES}-byte "
                f"48 kHz stereo frames"
            )

        version = subprocess.run(
            [str(cloudflared), "--version"],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        log("Bundled cloudflared OK: " + version.stdout.strip())
        log("PASS: packaged EXE runtime self-test completed")
    except Exception:
        with report_path.open("a", encoding="utf-8") as report:
            report.write("\nFAIL: packaged EXE runtime self-test failed\n")
            report.write(traceback.format_exc())
        raise
    finally:
        if music is not None:
            music.stop()
        if tts is not None:
            tts.unload()
