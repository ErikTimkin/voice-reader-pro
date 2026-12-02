from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def application_dir() -> Path:
    """Return a writable directory beside the executable or project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class Settings:
    app_dir: Path
    host: str = "127.0.0.1"
    port: int = 8765
    discord_token: str | None = None
    voice_channel_id: int | None = None
    voice_style: str = "ru_m5"
    ffmpeg_path: str = "ffmpeg"
    cloudflared_path: str = "cloudflared"
    max_text_chars: int = 1500
    max_queue_items: int = 100
    music_path: Path | None = None
    music_volume: float = 0.32
    speech_volume: float = 1.0
    duck_ratio: float = 0.22

    @classmethod
    def from_env(cls, app_dir: Path | None = None) -> "Settings":
        root = app_dir or application_dir()
        token = os.getenv("ARMAND_DISCORD_TOKEN", "").strip() or None
        raw_channel = os.getenv("ARMAND_VOICE_CHANNEL_ID", "").strip()
        channel_id = int(raw_channel) if raw_channel else None
        style = os.getenv("ARMAND_VOICE_STYLE", "ru_m5").strip() or "ru_m5"
        if style not in {"ru_m5", "eng_m4"}:
            raise ValueError("ARMAND_VOICE_STYLE must be ru_m5 or eng_m4")
        music = Path(os.getenv("ARMAND_MUSIC_FILE", str(root / "music" / "background.mp3")))
        bundle_root = Path(getattr(sys, "_MEIPASS", root))
        bundled_ffmpeg = bundle_root / "bin" / "ffmpeg.exe"
        ffmpeg = os.getenv("ARMAND_FFMPEG", str(bundled_ffmpeg) if bundled_ffmpeg.is_file() else "ffmpeg")
        bundled_cloudflared = bundle_root / "bin" / "cloudflared.exe"
        cloudflared = os.getenv(
            "ARMAND_CLOUDFLARED",
            str(bundled_cloudflared) if bundled_cloudflared.is_file() else "cloudflared",
        )
        return cls(
            app_dir=root,
            host=os.getenv("ARMAND_HOST", "127.0.0.1"),
            port=int(os.getenv("ARMAND_PORT", "8765")),
            discord_token=token,
            voice_channel_id=channel_id,
            voice_style=style,
            ffmpeg_path=ffmpeg,
            cloudflared_path=cloudflared,
            music_path=music,
            music_volume=float(os.getenv("ARMAND_MUSIC_VOLUME", "0.32")),
            speech_volume=float(os.getenv("ARMAND_SPEECH_VOLUME", "1.0")),
            duck_ratio=float(os.getenv("ARMAND_DUCK_RATIO", "0.22")),
        )

    @property
    def model_dir(self) -> Path:
        # PyInstaller one-file extracts bundled immutable model assets to _MEIPASS.
        bundle_root = Path(getattr(sys, "_MEIPASS", self.app_dir))
        return bundle_root / "voices" / "teratts"

    def validate(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if self.max_text_chars < 1 or self.max_queue_items < 1:
            raise ValueError("text and queue limits must be positive")
        for name, value in (("music_volume", self.music_volume), ("speech_volume", self.speech_volume), ("duck_ratio", self.duck_ratio)):
            if not 0.0 <= value <= 2.0:
                raise ValueError(f"{name} must be between 0 and 2")
