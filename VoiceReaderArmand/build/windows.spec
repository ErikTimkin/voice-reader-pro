# PyInstaller spec for the separate Armand application.
from pathlib import Path
import struct

import discord
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path.cwd()
SRC = ROOT / "src"
VOICE_DIR = ROOT / "voices" / "teratts"
FFMPEG = ROOT / "bin" / "ffmpeg.exe"

if not VOICE_DIR.is_dir():
    raise SystemExit("Missing voices/teratts. Run: python tools/prepare_voices.py --voices-dir voices")
if not FFMPEG.is_file():
    raise SystemExit("Missing bin/ffmpeg.exe. Add a Windows FFmpeg build before packaging.")
if struct.calcsize("P") != 8:
    raise SystemExit("Voice Reader Armand Windows build requires a 64-bit Python interpreter.")

datas = [(str(VOICE_DIR), "voices/teratts"), (str(FFMPEG), "bin")]
CLOUDFLARED = ROOT / "bin" / "cloudflared.exe"
if CLOUDFLARED.is_file():
    datas.append((str(CLOUDFLARED), "bin"))

# discord.py's PCM AudioSource path uses its own libopus DLL, not FFmpeg's
# separately linked libopus encoder. Keep the DLL at the exact package-relative
# location used by discord.opus._load_default().
DISCORD_BIN = Path(discord.__file__).resolve().parent / "bin"
OPUS_DLL = DISCORD_BIN / "libopus-0.x64.dll"
OPUS_COPYING = DISCORD_BIN / "COPYING"
if not OPUS_DLL.is_file():
    raise SystemExit(f"Missing discord.py Windows Opus runtime: {OPUS_DLL}")
if not OPUS_COPYING.is_file():
    raise SystemExit(f"Missing discord.py Opus license notice: {OPUS_COPYING}")

hiddenimports = []
for package in ("discord", "aiohttp", "onnxruntime", "num2words"):
    hiddenimports += collect_submodules(package)
# Windows Credential Manager backend is loaded through keyring's entry points.
hiddenimports += ["keyring.backends.Windows"]

binaries = collect_dynamic_libs("onnxruntime")
binaries.append((str(OPUS_DLL), "discord/bin"))
datas.append((str(OPUS_COPYING), "discord/bin"))

a = Analysis(
    [str(SRC / "armand" / "main.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "transformers", "tokenizers", "PyQt5", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VoiceReaderArmand",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
