# PyInstaller spec for the separate Armand application.
from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path.cwd()
SRC = ROOT / "src"
VOICE_DIR = ROOT / "voices" / "teratts"
FFMPEG = ROOT / "bin" / "ffmpeg.exe"

if not VOICE_DIR.is_dir():
    raise SystemExit("Missing voices/teratts. Run: python tools/prepare_voices.py --voices-dir voices")
if not FFMPEG.is_file():
    raise SystemExit("Missing bin/ffmpeg.exe. Add a Windows FFmpeg build before packaging.")

datas = [(str(VOICE_DIR), "voices/teratts"), (str(FFMPEG), "bin")]
CLOUDFLARED = ROOT / "bin" / "cloudflared.exe"
if CLOUDFLARED.is_file():
    datas.append((str(CLOUDFLARED), "bin"))

hiddenimports = []
for package in ("discord", "aiohttp", "onnxruntime", "num2words"):
    hiddenimports += collect_submodules(package)
# Windows Credential Manager backend is loaded through keyring's entry points.
hiddenimports += ["keyring.backends.Windows"]

binaries = collect_dynamic_libs("onnxruntime")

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
