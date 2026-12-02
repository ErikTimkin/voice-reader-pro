from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from armand.audio.mixer import PCMFrameMixer
from armand.music.ffmpeg_loop import FFmpegLoopingMusic


def main() -> None:
    parser = argparse.ArgumentParser(description="Exercise the real FFmpeg looping PCM music source.")
    parser.add_argument("--ffmpeg", type=Path, default=Path("bin") / "ffmpeg.exe")
    args = parser.parse_args()
    ffmpeg = args.ffmpeg.resolve()
    if not ffmpeg.is_file():
        raise FileNotFoundError(f"FFmpeg executable not found: {ffmpeg}")

    output_dir = Path("test-output") / "audio"
    output_dir.mkdir(parents=True, exist_ok=True)
    source_file = output_dir / "short-loop.wav"

    subprocess.run(
        [
            str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.08",
            "-ac", "2", "-c:a", "pcm_s16le", "-y", str(source_file),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )

    music = FFmpegLoopingMusic(source_file, str(ffmpeg))
    try:
        music.start()
        frames = [music.read_frame() for _ in range(10)]
        if len(frames) != 10:
            raise RuntimeError("FFmpeg did not return the expected number of PCM frames")
        if any(len(frame) != PCMFrameMixer.FRAME_BYTES for frame in frames):
            raise RuntimeError("FFmpeg returned a PCM frame with an invalid size")
        if not all(any(frame) for frame in frames):
            raise RuntimeError("FFmpeg returned silent or incomplete frames from the looping audio file")
        print(
            f"FFmpeg looping PCM OK: {len(frames)} frames, "
            f"{PCMFrameMixer.FRAME_BYTES} bytes/frame, "
            f"{PCMFrameMixer.SAMPLE_RATE} Hz stereo",
            flush=True,
        )
    finally:
        music.stop()


if __name__ == "__main__":
    main()
