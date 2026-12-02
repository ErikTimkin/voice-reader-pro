import io
import subprocess

from armand.audio.mixer import PCMFrameMixer
from armand.music.ffmpeg_loop import FFmpegLoopingMusic


class FakeProcess:
    def __init__(self, payload=b"", returncode=None, timeout_first_wait=False):
        self.stdout = io.BytesIO(payload)
        self.returncode = returncode
        self.timeout_first_wait = timeout_first_wait
        self.wait_calls = 0
        self.terminate_calls = 0
        self.kill_calls = 0

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminate_calls += 1
        self.returncode = -15

    def kill(self):
        self.kill_calls += 1
        self.returncode = -9

    def wait(self, timeout=None):
        self.wait_calls += 1
        if self.timeout_first_wait and self.wait_calls == 1:
            raise subprocess.TimeoutExpired("ffmpeg", timeout)
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def test_start_is_idempotent_for_a_running_ffmpeg_process(tmp_path, monkeypatch):
    music_file = tmp_path / "music.mp3"
    music_file.write_bytes(b"test")
    process = FakeProcess(payload=bytes(PCMFrameMixer.FRAME_BYTES))
    starts = []

    monkeypatch.setattr("armand.music.ffmpeg_loop.shutil.which", lambda _: "ffmpeg.exe")
    monkeypatch.setattr(
        "armand.music.ffmpeg_loop.subprocess.Popen",
        lambda *args, **kwargs: starts.append((args, kwargs)) or process,
    )

    music = FFmpegLoopingMusic(music_file, "ffmpeg.exe")
    music.start()
    music.start()

    assert len(starts) == 1
    command = starts[0][0][0]
    assert "-re" not in command  # Discord's player controls the 20 ms cadence.
    music.stop()
    assert process.terminate_calls == 1
    assert process.wait_calls == 1


def test_failed_ffmpeg_process_uses_backoff_before_respawning(tmp_path, monkeypatch):
    music_file = tmp_path / "music.mp3"
    music_file.write_bytes(b"test")
    clock = [10.0]
    failed = FakeProcess(returncode=1)
    recovered = FakeProcess(payload=bytes(PCMFrameMixer.FRAME_BYTES))
    processes = [failed, recovered]
    starts = []

    monkeypatch.setattr("armand.music.ffmpeg_loop.shutil.which", lambda _: "ffmpeg.exe")
    monkeypatch.setattr("armand.music.ffmpeg_loop.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(
        "armand.music.ffmpeg_loop.subprocess.Popen",
        lambda *args, **kwargs: starts.append(True) or processes.pop(0),
    )

    music = FFmpegLoopingMusic(music_file, "ffmpeg.exe")
    music.start()
    assert len(starts) == 1

    # A dead process is retired; repeated 20 ms reads do not respawn it.
    assert music.read_frame() == bytes(PCMFrameMixer.FRAME_BYTES)
    assert music.read_frame() == bytes(PCMFrameMixer.FRAME_BYTES)
    assert len(starts) == 1

    clock[0] += 0.30
    frame = music.read_frame()
    assert len(frame) == PCMFrameMixer.FRAME_BYTES
    assert len(starts) == 2
    music.stop()


def test_killed_ffmpeg_process_is_waited_and_reaped(tmp_path, monkeypatch):
    music_file = tmp_path / "music.mp3"
    music_file.write_bytes(b"test")
    process = FakeProcess(timeout_first_wait=True)

    monkeypatch.setattr("armand.music.ffmpeg_loop.shutil.which", lambda _: "ffmpeg.exe")
    monkeypatch.setattr(
        "armand.music.ffmpeg_loop.subprocess.Popen",
        lambda *args, **kwargs: process,
    )

    music = FFmpegLoopingMusic(music_file, "ffmpeg.exe")
    music.start()
    music.stop()

    assert process.terminate_calls == 1
    assert process.kill_calls == 1
    assert process.wait_calls == 2
