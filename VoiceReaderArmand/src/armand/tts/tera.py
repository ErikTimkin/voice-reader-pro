from __future__ import annotations

import gc
import importlib
import os
import sys
import wave
from pathlib import Path
from threading import Lock
from typing import Callable

import numpy as np


class TeraTTS:
    """Offline TeraTTSv2 ONNX adapter; model files are provisioned separately."""

    SAMPLE_RATE = 44_100
    VOICE_STYLES = {"ru_m5", "eng_m4"}

    def __init__(self, model_dir: Path, logger: Callable[[str], None] = print) -> None:
        self.model_dir = Path(model_dir)
        self.log = logger
        self.module = None
        self.model = None
        self._load_lock = Lock()
        self._synthesis_lock = Lock()

    def load(self) -> None:
        if self.model is not None:
            return
        with self._load_lock:
            if self.model is not None:
                return
            if not (self.model_dir / "teratts.py").is_file():
                raise FileNotFoundError(
                    f"Не найдены локальные файлы TeraTTSv2: {self.model_dir}. "
                    "Сначала запустите tools/prepare_voices.py."
                )
            model_path = str(self.model_dir.resolve())
            if model_path not in sys.path:
                sys.path.insert(0, model_path)
            importlib.invalidate_caches()
            self.log("Загружаю TeraTTSv2 ONNX на CPU…")
            module = importlib.import_module("teratts")
            threads = max(1, min(6, (os.cpu_count() or 2) // 2))
            model = module.load_model(
                self.model_dir,
                provider="CPUExecutionProvider",
                threads=threads,
                russian_stress=True,
                ruaccent_mode="dictionary",
            )
            self.module, self.model = module, model
            self.log(f"TeraTTSv2 готова; CPU-потоков: {threads}.")

    def synthesize_to_wav(self, text: str, target_path: Path, voice_style: str = "ru_m5") -> tuple[int, float]:
        if voice_style not in self.VOICE_STYLES:
            raise ValueError(f"Неподдерживаемый стиль: {voice_style}")
        prepared = " ".join(str(text).split())
        if not prepared:
            raise ValueError("Нельзя озвучить пустой текст")
        self.load()
        duration_scale = 0.8 if voice_style == "eng_m4" else 0.94
        with self._synthesis_lock:
            audio = self.module.generate_speech(
                self.model,
                f"<ru>{prepared}</ru>",
                voice_style,
                duration_scale=duration_scale,
                guidance=3.0,
            )
        samples = audio.detach().to("cpu").numpy() if hasattr(audio, "detach") else np.asarray(audio)
        samples = np.asarray(samples, dtype=np.float32).reshape(-1)
        if samples.size == 0 or not np.isfinite(samples).all() or float(np.max(np.abs(samples))) < 1e-5:
            raise RuntimeError("TeraTTSv2 вернула пустой или некорректный звук")
        pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
        target_path = Path(target_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(target_path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(self.SAMPLE_RATE)
            output.writeframes(pcm.tobytes())
        return target_path.stat().st_size, len(pcm) / self.SAMPLE_RATE

    def unload(self) -> None:
        # Do not release ONNX sessions while a worker thread is synthesizing.
        with self._synthesis_lock, self._load_lock:
            self.model = None
            if self.module is not None:
                try:
                    self.module.clear_session_cache()
                except Exception:
                    pass
            self.module = None
        gc.collect()
