from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def application_dir() -> Path:
    """Return the executable or project root used to locate bundled resources."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def user_config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "VoiceReaderArmand"


def user_data_dir() -> Path:
    """Return a per-user writable directory for music and generated audio."""
    if os.name == "nt" or os.getenv("LOCALAPPDATA"):
        base = Path(
            os.getenv("LOCALAPPDATA")
            or os.getenv("APPDATA")
            or Path.home() / "AppData" / "Local"
        )
    else:
        base = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "VoiceReaderArmand"


def _profile_path() -> Path:
    return user_config_dir() / "settings.json"


def load_user_config() -> dict[str, Any]:
    path = _profile_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def get_saved_discord_token() -> str | None:
    try:
        import keyring
        return keyring.get_password("VoiceReaderArmand", "discord-bot")
    except Exception:
        # Missing or locked OS credential backend should not block offline UI.
        return None


def save_user_config(channel_id: int, voice_style: str, discord_token: str | None = None) -> None:
    if channel_id <= 0:
        raise ValueError("ID голосового канала должен быть положительным числом")
    if voice_style not in {"ru_m5", "eng_m4"}:
        raise ValueError("Неизвестный голосовой профиль")

    if discord_token and discord_token.strip():
        import keyring
        keyring.set_password("VoiceReaderArmand", "discord-bot", discord_token.strip())

    path = _profile_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"voice_channel_id": channel_id, "voice_style": voice_style}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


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
        profile = load_user_config()
        token = os.getenv("ARMAND_DISCORD_TOKEN", "").strip() or get_saved_discord_token()
        raw_channel = os.getenv("ARMAND_VOICE_CHANNEL_ID", "").strip()
        channel_id = int(raw_channel) if raw_channel else profile.get("voice_channel_id")
        style = os.getenv("ARMAND_VOICE_STYLE", "").strip() or profile.get("voice_style", "ru_m5")
        if style not in {"ru_m5", "eng_m4"}:
            raise ValueError("ARMAND_VOICE_STYLE or saved voice_style must be ru_m5 or eng_m4")
        music_default = profile.get("music_path") or str(user_data_dir() / "music" / "background.mp3")
        music = Path(os.getenv("ARMAND_MUSIC_FILE", music_default))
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
            voice_channel_id=int(channel_id) if channel_id else None,
            voice_style=style,
            ffmpeg_path=ffmpeg,
            cloudflared_path=cloudflared,
            music_path=music,
            music_volume=float(os.getenv("ARMAND_MUSIC_VOLUME", "0.32")),
            speech_volume=float(os.getenv("ARMAND_SPEECH_VOLUME", "1.0")),
            duck_ratio=float(os.getenv("ARMAND_DUCK_RATIO", "0.22")),
        )

    @property
    def data_dir(self) -> Path:
        """Writable per-user storage; never place mutable data in PyInstaller _MEIPASS."""
        return user_data_dir()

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
