import json
import sys
from types import SimpleNamespace

from armand import config


def test_profile_keeps_token_out_of_plaintext_config(tmp_path, monkeypatch):
    saved = {}
    fake_keyring = SimpleNamespace(
        set_password=lambda service, username, password: saved.update({(service, username): password}),
        get_password=lambda service, username: saved.get((service, username)),
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "VoiceReaderArmand")

    config.save_user_config(123456789, "eng_m4", "secret-discord-token")
    profile = json.loads((tmp_path / "VoiceReaderArmand" / "settings.json").read_text(encoding="utf-8"))

    assert profile == {"voice_channel_id": 123456789, "voice_style": "eng_m4"}
    assert "secret-discord-token" not in json.dumps(profile)
    assert config.get_saved_discord_token() == "secret-discord-token"


def test_settings_loads_profile_defaults_and_keyring_token(tmp_path, monkeypatch):
    saved = {}
    fake_keyring = SimpleNamespace(
        set_password=lambda service, username, password: saved.update({(service, username): password}),
        get_password=lambda service, username: saved.get((service, username)),
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "VoiceReaderArmand")
    config.save_user_config(987654321, "ru_m5", "token-value")
    for key in ("ARMAND_DISCORD_TOKEN", "ARMAND_VOICE_CHANNEL_ID", "ARMAND_VOICE_STYLE", "ARMAND_MUSIC_FILE"):
        monkeypatch.delenv(key, raising=False)

    settings = config.Settings.from_env(app_dir=tmp_path)
    assert settings.discord_token == "token-value"
    assert settings.voice_channel_id == 987654321
    assert settings.voice_style == "ru_m5"
    assert settings.music_path == tmp_path / "music" / "background.mp3"
