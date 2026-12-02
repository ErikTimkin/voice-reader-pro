import pytest
from aiohttp.test_utils import TestClient, TestServer

from armand.queue import SpeechQueue
from armand.web.server import create_app


@pytest.mark.asyncio
async def test_web_can_enqueue_list_and_clear_pending_messages():
    queue = SpeechQueue()
    client = TestClient(TestServer(create_app(queue)))
    await client.start_server()
    try:
        response = await client.post("/api/messages", json={"text": "Привет", "voice_style": "ru_m5"})
        assert response.status == 201
        snapshot = await (await client.get("/api/queue")).json()
        assert snapshot["pending"] == 1
        assert snapshot["items"][0]["text"] == "Привет"
        cleared = await (await client.delete("/api/queue")).json()
        assert cleared["cleared"] == 1
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_web_rejects_invalid_payload():
    client = TestClient(TestServer(create_app(SpeechQueue())))
    await client.start_server()
    try:
        response = await client.post("/api/messages", json={"text": ""})
        assert response.status == 400
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_live_audio_controls_and_music_reload_callbacks():
    queue = SpeechQueue()
    updates = []
    reloads = []
    client = TestClient(TestServer(create_app(queue, audio_update=updates.append, music_reload=lambda: reloads.append(True))))
    await client.start_server()
    try:
        response = await client.post("/api/audio", json={"music_volume": 0.3, "speech_volume": 1.1, "duck_ratio": 0.2})
        assert response.status == 200
        assert updates == [{"music_volume": 0.3, "speech_volume": 1.1, "duck_ratio": 0.2}]
        response = await client.post("/api/music/reload")
        assert response.status == 200
        assert reloads == [True]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_default_voice_style_is_used_when_client_omits_it():
    queue = SpeechQueue()
    client = TestClient(TestServer(create_app(queue, default_voice_style="eng_m4")))
    await client.start_server()
    try:
        page = await (await client.get("/")).text()
        assert 'value="eng_m4" selected' in page
        response = await client.post("/api/messages", json={"text": "Проверка голоса"})
        assert response.status == 201
        snapshot = await (await client.get("/api/queue")).json()
        assert snapshot["items"][0]["voice_style"] == "eng_m4"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_personal_access_link_sets_http_only_cookie_and_protects_api():
    client = TestClient(TestServer(create_app(SpeechQueue(), access_token="test-secret")))
    await client.start_server()
    try:
        denied = await client.get("/api/status")
        assert denied.status == 401
        unlocked = await client.get("/?access=test-secret", allow_redirects=False)
        assert unlocked.status == 302
        assert "armand_session" in unlocked.cookies
        allowed = await client.get("/api/status")
        assert allowed.status == 200
    finally:
        await client.close()


def test_cloudflare_quick_tunnel_url_parser():
    from armand.web.tunnel import parse_quick_tunnel_url

    assert parse_quick_tunnel_url("INF | https://quiet-cat.trycloudflare.com |") == "https://quiet-cat.trycloudflare.com"
    assert parse_quick_tunnel_url("starting tunnel, waiting for connection") is None


@pytest.mark.asyncio
async def test_cloudflared_tunnel_can_start_and_stop_without_reader_race(monkeypatch):
    import asyncio

    import armand.web.tunnel as tunnel_module
    from armand.web.tunnel import CloudflaredQuickTunnel

    class FakeStdout:
        def __init__(self):
            self.finished = asyncio.Event()
            self.sent_line = False

        async def readline(self):
            if not self.sent_line:
                self.sent_line = True
                return b"INF | https://quiet-cat.trycloudflare.com |\n"
            await self.finished.wait()
            return b""

    class FakeProcess:
        def __init__(self):
            self.returncode = None
            self.stdout = FakeStdout()

        def terminate(self):
            self.returncode = -15
            self.stdout.finished.set()

        def kill(self):
            self.terminate()

        async def wait(self):
            await self.stdout.finished.wait()
            return self.returncode

    process = FakeProcess()

    async def fake_create_subprocess_exec(*args, **kwargs):
        assert args[0] == "fake-cloudflared"
        return process

    monkeypatch.setattr(tunnel_module.shutil, "which", lambda _: "fake-cloudflared")
    monkeypatch.setattr(tunnel_module.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    tunnel = CloudflaredQuickTunnel("fake-cloudflared")
    url = await tunnel.start("http://127.0.0.1:8765", timeout=3)
    assert url == "https://quiet-cat.trycloudflare.com"
    assert tunnel.running
    await tunnel.stop()
    assert not tunnel.running
