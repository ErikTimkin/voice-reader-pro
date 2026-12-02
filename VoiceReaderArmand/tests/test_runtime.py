import logging

import pytest

from armand.config import Settings
from armand import runtime as runtime_module


class FakeMusic:
    def __init__(self, path, ffmpeg):
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


class FailingRunner:
    instances = []

    def __init__(self, app, access_log=None):
        self.cleaned = False
        self.instances.append(self)

    async def setup(self):
        raise OSError("test port is already in use")

    async def cleanup(self):
        self.cleaned = True


@pytest.mark.asyncio
async def test_start_failure_cleans_partial_resources_and_runtime_is_one_shot(tmp_path, monkeypatch):
    music_file = tmp_path / "background.mp3"
    music_file.write_bytes(b"placeholder")
    FailingRunner.instances.clear()

    monkeypatch.setattr(runtime_module.shutil, "which", lambda _: "ffmpeg")
    monkeypatch.setattr(runtime_module, "FFmpegLoopingMusic", FakeMusic)
    monkeypatch.setattr(runtime_module.web, "AppRunner", FailingRunner)

    settings = Settings(
        app_dir=tmp_path,
        ffmpeg_path="ffmpeg",
        music_path=music_file,
    )
    runtime = runtime_module.ArmandRuntime(settings, logging.getLogger("test-armand-runtime"))

    with pytest.raises(OSError, match="test port is already in use"):
        await runtime.start()

    assert runtime.music is not None and runtime.music.started
    assert runtime.music.stopped
    assert FailingRunner.instances and FailingRunner.instances[0].cleaned
    assert runtime.runner is None

    # A failed instance is fully closed, not reusable with a closed AudioSource.
    await runtime.stop()
    with pytest.raises(RuntimeError, match="только один раз"):
        await runtime.start()
