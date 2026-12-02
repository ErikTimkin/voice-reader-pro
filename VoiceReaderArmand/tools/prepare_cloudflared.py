from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

# Cloudflare cloudflared release 2026.11.2 (Windows x64).
URL = "https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-windows-amd64.exe"
SHA256 = "555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113"
TARGET = Path("bin/cloudflared.exe")


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    temp = TARGET.with_suffix(".download")
    print(f"Downloading pinned cloudflared 2026.11.2 from {URL}", flush=True)
    urllib.request.urlretrieve(URL, temp)
    digest = hashlib.sha256(temp.read_bytes()).hexdigest()
    if digest.lower() != SHA256:
        temp.unlink(missing_ok=True)
        raise RuntimeError(f"cloudflared SHA256 mismatch: {digest}")
    temp.replace(TARGET)
    print(f"Verified cloudflared 2026.11.2: {TARGET}", flush=True)


if __name__ == "__main__":
    main()
