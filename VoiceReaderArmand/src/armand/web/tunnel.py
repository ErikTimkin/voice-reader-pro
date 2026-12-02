from __future__ import annotations

import asyncio
import os
import re
import shutil
from collections import deque


_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)


def parse_quick_tunnel_url(line: str) -> str | None:
    match = _URL_RE.search(line)
    return match.group(0) if match else None


class CloudflaredQuickTunnel:
    """Manage an ephemeral Cloudflare Quick Tunnel to a local HTTP server."""

    def __init__(self, executable: str = "cloudflared") -> None:
        self.executable = executable
        self.process: asyncio.subprocess.Process | None = None
        self.url: str | None = None
        self._reader_task: asyncio.Task | None = None
        self._url_future: asyncio.Future[str] | None = None
        self._tail: deque[str] = deque(maxlen=12)

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.returncode is None and self.url is not None

    async def start(self, local_url: str, timeout: float = 35.0) -> str:
        if self.running and self.url:
            return self.url
        if self.process is not None and self.process.returncode is None and self._url_future is not None:
            return await asyncio.wait_for(asyncio.shield(self._url_future), timeout=timeout)
        if not shutil.which(self.executable):
            raise FileNotFoundError(
                f"cloudflared не найден: {self.executable}. Положи cloudflared.exe в bin/ или установи его в PATH."
            )
        self._tail.clear()
        loop = asyncio.get_running_loop()
        self._url_future = loop.create_future()
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        self.process = await asyncio.create_subprocess_exec(
            self.executable, "tunnel", "--no-autoupdate", "--url", local_url,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, **kwargs,
        )
        self._reader_task = asyncio.create_task(self._read_output(), name="armand-cloudflared-reader")
        try:
            self.url = await asyncio.wait_for(asyncio.shield(self._url_future), timeout=timeout)
            return self.url
        except BaseException:
            await self.stop()
            raise

    async def _read_output(self) -> None:
        # Capture the subprocess locally. stop() clears self.process while this
        # task may still be waking from readline(); dereferencing self.process
        # after that would race with shutdown.
        process = self.process
        assert process is not None and process.stdout is not None
        while True:
            raw = await process.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            self._tail.append(line[:240])
            url = parse_quick_tunnel_url(line)
            if url and self._url_future and not self._url_future.done():
                self._url_future.set_result(url)
        code = await process.wait()
        if self._url_future and not self._url_future.done():
            detail = "\n".join(self._tail) or f"cloudflared завершился с кодом {code}"
            self._url_future.set_exception(RuntimeError(f"Не удалось получить публичную ссылку: {detail}"))

    async def stop(self) -> None:
        process, self.process = self.process, None
        reader, self._reader_task = self._reader_task, None
        self.url = None
        if process and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        if reader and not reader.done():
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        if self._url_future and not self._url_future.done():
            self._url_future.cancel()
        self._url_future = None
