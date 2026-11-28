"""Runtime diagnostics and safer device routing for the independent live voice mode.

The DSP implementation remains in :mod:`voice_reader.live_audio`. This module
adds device/host-API validation, common sample-rate negotiation, callback meters
and an optional VB-CABLE read-back stream. The read-back meter observes the
paired CABLE Output capture endpoint; it does not claim that Discord itself has
selected or received the microphone.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from typing import Any

from voice_reader.live_audio import (
    BLOCK_SIZE,
    SAMPLE_RATE,
    LiveVoiceEngine,
    _audio_libraries,
)


SIGNAL_RMS_THRESHOLD = 0.0002
CABLE_SIGNAL_RMS_THRESHOLD = 0.0002


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def list_diagnostic_audio_devices() -> list[dict[str, Any]]:
    """List devices with the PortAudio host API and default-device markers."""
    _, sd, _ = _audio_libraries()
    queried = list(sd.query_devices())
    host_apis = list(sd.query_hostapis())
    try:
        default_input, default_output = sd.default.device
    except Exception:
        default_input, default_output = -1, -1

    devices: list[dict[str, Any]] = []
    for index, raw in enumerate(queried):
        item = dict(raw)
        inputs = _safe_int(item.get("max_input_channels"))
        outputs = _safe_int(item.get("max_output_channels"))
        if not inputs and not outputs:
            continue
        hostapi = _safe_int(item.get("hostapi"), -1)
        hostapi_name = "Unknown audio API"
        if 0 <= hostapi < len(host_apis):
            hostapi_name = str(host_apis[hostapi].get("name", hostapi_name))
        devices.append({
            "index": index,
            "name": str(item.get("name", f"Audio device {index}")),
            "inputs": inputs,
            "outputs": outputs,
            "default_samplerate": float(item.get("default_samplerate", SAMPLE_RATE)),
            "hostapi": hostapi,
            "hostapi_name": hostapi_name,
            "is_default_input": index == _safe_int(default_input, -1),
            "is_default_output": index == _safe_int(default_output, -1),
        })
    return devices


def candidate_sample_rates(input_default: float, output_default: float) -> list[int]:
    """Return unique practical rates, preferring the two device defaults."""
    candidates = [
        SAMPLE_RATE,
        44_100,
        round(float(input_default)),
        round(float(output_default)),
        96_000,
        88_200,
        32_000,
        24_000,
        22_050,
        16_000,
    ]
    result: list[int] = []
    for value in candidates:
        rate = _safe_int(value)
        if rate > 0 and rate not in result:
            result.append(rate)
    return result


def callback_startup_timed_out(
    started_at: float | None,
    now: float,
    timeout_seconds: float = 5.0,
) -> bool:
    """Return whether an opened stream has exceeded its callback startup grace period."""
    if started_at is None:
        return False
    return float(now) - float(started_at) >= float(timeout_seconds)


def choose_common_sample_rate(
    sd: Any,
    input_device: int,
    output_device: int,
    input_info: dict[str, Any],
    output_info: dict[str, Any],
) -> int:
    """Find a rate accepted by both endpoints, preserving useful error detail."""
    rates = candidate_sample_rates(
        input_info.get("default_samplerate", SAMPLE_RATE),
        output_info.get("default_samplerate", SAMPLE_RATE),
    )
    failures: list[str] = []
    for rate in rates:
        try:
            sd.check_input_settings(
                device=input_device, channels=1, dtype="float32", samplerate=rate
            )
            sd.check_output_settings(
                device=output_device, channels=1, dtype="float32", samplerate=rate
            )
            return rate
        except Exception as exc:
            failures.append(f"{rate} Hz: {type(exc).__name__}: {exc}")
    details = "\n".join(failures[-5:])
    raise RuntimeError(
        "Не найден общий формат аудио для микрофона и выхода. "
        "Проверь устройства/драйверы Windows и попробуй другую пару.\n" + details
    )


class DiagnosticLiveVoiceEngine(LiveVoiceEngine):
    """Live DSP engine with observable input, output and VB-CABLE read-back."""

    def __init__(self) -> None:
        super().__init__()
        self._lifecycle_lock = threading.RLock()
        self._metrics_lock = threading.Lock()
        self._monitor_stream = None
        self._cable_monitor_available = False
        self._cable_monitor_error: str | None = None
        self._stream_started_at: float | None = None
        self._selected_input: dict[str, Any] | None = None
        self._selected_output: dict[str, Any] | None = None
        self._paired_cable_input: dict[str, Any] | None = None
        self._processing_times: deque[float] = deque(maxlen=256)
        self._events: deque[str] = deque(maxlen=100)
        self._last_status_text = ""
        self._reset_metrics()

    def _reset_metrics(self) -> None:
        with self._metrics_lock:
            self._metrics = {
                "callback_count": 0,
                "cable_callback_count": 0,
                "callback_errors": 0,
                "input_overflows": 0,
                "output_underflows": 0,
                "input_rms": 0.0,
                "input_peak": 0.0,
                "output_rms": 0.0,
                "output_peak": 0.0,
                "cable_rms": 0.0,
                "cable_peak": 0.0,
                "last_callback_at": None,
                "last_input_signal_at": None,
                "last_output_signal_at": None,
                "last_cable_signal_at": None,
                "last_error": None,
                "last_status": "",
                "last_callback_ms": 0.0,
            }
        self._processing_times.clear()
        self._events.clear()
        self._append_event("Диагностика аудиотракта инициализирована.")

    def _append_event(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self._metrics_lock:
            self._events.append(f"[{stamp}] {message}")

    @staticmethod
    def _levels(samples: Any, np: Any) -> tuple[float, float]:
        if samples is None or len(samples) == 0:
            return 0.0, 0.0
        values = np.asarray(samples, dtype=np.float32).reshape(-1)
        if values.size == 0:
            return 0.0, 0.0
        finite = np.nan_to_num(values, nan=0.0, posinf=0.0, neginf=0.0)
        rms = float(np.sqrt(np.mean(finite * finite)))
        peak = float(np.max(np.abs(finite)))
        return rms, peak

    def _record_callback_status(self, status: Any) -> None:
        if not status:
            return
        text = str(status)
        messages: list[str] = []
        with self._metrics_lock:
            if text != self._last_status_text:
                self._last_status_text = text
                self._metrics["last_status"] = text
                messages.append(f"PortAudio: {text}")
            for attr, key in (
                ("input_overflow", "input_overflows"),
                ("output_underflow", "output_underflows"),
            ):
                if bool(getattr(status, attr, False)):
                    self._metrics[key] += 1
            lowered = text.lower()
            if "input overflow" in lowered and not bool(getattr(status, "input_overflow", False)):
                self._metrics["input_overflows"] += 1
            if "output underflow" in lowered and not bool(getattr(status, "output_underflow", False)):
                self._metrics["output_underflows"] += 1
        for message in messages:
            self._append_event(message)

    def _callback(self, indata, outdata, frames, time_info, status) -> None:
        started = time.perf_counter()
        np = self._np
        self._record_callback_status(status)
        input_rms = input_peak = output_rms = output_peak = 0.0
        try:
            if np is None:
                raise RuntimeError("NumPy engine is closed.")
            if frames <= 0 or indata is None or indata.shape[0] == 0:
                outdata.fill(0)
                return
            source = np.asarray(indata[:, 0], dtype=np.float32)
            input_rms, input_peak = self._levels(source, np)
            processed = self.process_block(source)
            processed = np.nan_to_num(
                np.asarray(processed, dtype=np.float32).reshape(-1),
                nan=0.0, posinf=0.0, neginf=0.0,
            )
            if processed.size != frames:
                if processed.size > frames:
                    processed = processed[:frames]
                else:
                    processed = np.pad(processed, (0, frames - processed.size))
            processed = np.clip(processed, -1.0, 1.0)
            outdata[:, 0] = processed
            output_rms, output_peak = self._levels(processed, np)
        except Exception as exc:
            outdata.fill(0)
            message = f"{type(exc).__name__}: {exc}"
            with self._metrics_lock:
                self._metrics["callback_errors"] += 1
                self._metrics["last_error"] = message
            self._append_event(f"Ошибка аудиоколбэка: {message}")
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            now = time.monotonic()
            with self._metrics_lock:
                self._metrics["callback_count"] += 1
                self._metrics["input_rms"] = input_rms
                self._metrics["input_peak"] = input_peak
                self._metrics["output_rms"] = output_rms
                self._metrics["output_peak"] = output_peak
                self._metrics["last_callback_at"] = now
                self._metrics["last_callback_ms"] = elapsed_ms
                if input_rms >= SIGNAL_RMS_THRESHOLD:
                    self._metrics["last_input_signal_at"] = now
                if output_rms >= SIGNAL_RMS_THRESHOLD:
                    self._metrics["last_output_signal_at"] = now
                self._processing_times.append(elapsed_ms)

    def _cable_callback(self, indata, frames, time_info, status) -> None:
        self._record_callback_status(status)
        np = self._np
        if np is None or indata is None:
            return
        rms, peak = self._levels(indata[:, 0], np)
        now = time.monotonic()
        with self._metrics_lock:
            self._metrics["cable_callback_count"] += 1
            self._metrics["cable_rms"] = rms
            self._metrics["cable_peak"] = peak
            if rms >= CABLE_SIGNAL_RMS_THRESHOLD:
                first_signal = self._metrics["last_cable_signal_at"] is None
                self._metrics["last_cable_signal_at"] = now
            else:
                first_signal = False
        if first_signal:
            self._append_event("Обнаружен сигнал на парном входе CABLE Output.")

    @staticmethod
    def _cable_endpoint_stem(name: str, direction: str) -> str | None:
        match = re.search(r"\b" + re.escape(direction) + r"\b", name, flags=re.IGNORECASE)
        if not match:
            return None
        return name[:match.start()].lower().strip(" -_()")

    def _find_paired_cable_capture(
        self, devices: list[dict[str, Any]], output_info: dict[str, Any]
    ) -> dict[str, Any] | None:
        output_name = str(output_info.get("name", ""))
        output_lower = output_name.lower()
        if ("cable" not in output_lower and "vb-audio" not in output_lower) or "input" not in output_lower:
            return None
        hostapi = _safe_int(output_info.get("hostapi"), -1)
        output_stem = self._cable_endpoint_stem(output_name, "input")
        candidates = []
        for device in devices:
            candidate_name = str(device.get("name", ""))
            candidate_lower = candidate_name.lower()
            if (
                device.get("inputs", 0) < 1
                or _safe_int(device.get("hostapi"), -2) != hostapi
                or "output" not in candidate_lower
            ):
                continue
            candidate_stem = self._cable_endpoint_stem(candidate_name, "output")
            if output_stem and candidate_stem == output_stem:
                candidates.append(device)
        return candidates[0] if candidates else None

    def _discard_inactive_streams(self) -> None:
        """Close stale PortAudio handles left behind after a device disconnect."""
        with self._lifecycle_lock:
            if self.running:
                return
            if self._stream is None and self._monitor_stream is None:
                return
            # A disconnected device can make stream.active false without clearing
            # the Python stream reference. stop() closes both the main and cable
            # monitor streams before a replacement is opened.
            self.stop()
            self._append_event("Закрыты оставшиеся дескрипторы предыдущего аудиопотока.")

    def start(self, input_device: int, output_device: int) -> None:
        with self._lifecycle_lock:
            if self.running:
                return
            self._discard_inactive_streams()
            np, sd, _ = _audio_libraries()
            queried = list(sd.query_devices())
            input_device = _safe_int(input_device, -1)
            output_device = _safe_int(output_device, -1)
            if not (0 <= input_device < len(queried)):
                raise RuntimeError(f"Индекс микрофона недействителен: {input_device}")
            if not (0 <= output_device < len(queried)):
                raise RuntimeError(f"Индекс устройства вывода недействителен: {output_device}")

            input_info = dict(queried[input_device])
            output_info = dict(queried[output_device])
            if _safe_int(input_info.get("max_input_channels")) < 1:
                raise RuntimeError("Выбранное устройство не поддерживает аудиоввод.")
            if _safe_int(output_info.get("max_output_channels")) < 1:
                raise RuntimeError("Выбранное устройство не поддерживает аудиовывод.")
            input_hostapi = _safe_int(input_info.get("hostapi"), -1)
            output_hostapi = _safe_int(output_info.get("hostapi"), -2)
            if input_hostapi != output_hostapi:
                raise RuntimeError(
                    "Микрофон и CABLE Input выбраны через разные аудиодрайверы. "
                    "Выбери устройства с одинаковой пометкой WASAPI/MME/DirectSound."
                )

            rate = choose_common_sample_rate(
                sd, input_device, output_device, input_info, output_info
            )
            self._np = np
            self._sample_rate = rate
            self._history_capacity = max(int(rate * 0.12), 1024)
            self._input_history = np.zeros(self._history_capacity, dtype=np.float32)
            self._history_write = 0
            self._history_count = 0
            self.configure(self._preset, self._settings)

            try:
                host_apis = list(sd.query_hostapis())
                hostapi_name = (
                    str(host_apis[input_hostapi].get("name", "Unknown"))
                    if 0 <= input_hostapi < len(host_apis) else "Unknown"
                )
            except Exception:
                hostapi_name = "Unknown"
            self._selected_input = {
                "index": input_device, "name": str(input_info.get("name", input_device)),
                "hostapi": input_hostapi, "hostapi_name": hostapi_name,
            }
            self._selected_output = {
                "index": output_device, "name": str(output_info.get("name", output_device)),
                "hostapi": output_hostapi, "hostapi_name": hostapi_name,
            }
            self._paired_cable_input = self._find_paired_cable_capture(
                list_diagnostic_audio_devices(), output_info
            )
            self._reset_metrics()
            self.last_error = None
            self.last_status = ""

            stream = sd.Stream(
                device=(input_device, output_device),
                samplerate=rate,
                blocksize=0,
                channels=(1, 1),
                dtype="float32",
                latency="low",
                callback=self._callback,
            )
            self._stream = stream
            self._stream_started_at = time.monotonic()
            try:
                stream.start()
            except Exception:
                self._stream = None
                self._stream_started_at = None
                try:
                    stream.close()
                finally:
                    self._append_event("Не удалось запустить основной аудиопоток.")
                raise

            self._append_event(
                f"Поток запущен: {rate} Hz; вход={input_device}; выход={output_device}; "
                f"API={hostapi_name}; buffer=PortAudio auto."
            )
            self._cable_monitor_available = False
            self._cable_monitor_error = None
            self._monitor_stream = None
            if self._paired_cable_input:
                monitor_device = int(self._paired_cable_input["index"])
                monitor = None
                try:
                    monitor = sd.InputStream(
                        device=monitor_device,
                        samplerate=rate,
                        blocksize=0,
                        channels=1,
                        dtype="float32",
                        latency="low",
                        callback=self._cable_callback,
                    )
                    monitor.start()
                    self._monitor_stream = monitor
                    self._cable_monitor_available = True
                    self._append_event(
                        "Монитор CABLE Output открыт: проверяется фактический сигнал на виртуальном кабеле."
                    )
                except Exception as exc:
                    self._cable_monitor_error = f"{type(exc).__name__}: {exc}"
                    if monitor is not None:
                        try:
                            monitor.close()
                        except Exception:
                            pass
                    self._append_event(
                        f"Монитор VB-CABLE недоступен; передача до устройства не подтверждается: "
                        f"{self._cable_monitor_error}"
                    )
            else:
                output_name = str(output_info.get("name", ""))
                self._cable_monitor_error = (
                    "Не найден парный вход CABLE Output для выбранного выхода "
                    f"{output_name!r} и этого аудиодрайвера."
                )
                self._append_event(self._cable_monitor_error)

    def stop(self) -> None:
        with self._lifecycle_lock:
            monitor, self._monitor_stream = self._monitor_stream, None
            if monitor is not None:
                try:
                    if monitor.active:
                        monitor.stop()
                except Exception as exc:
                    self._append_event(f"Ошибка остановки монитора кабеля: {exc}")
                finally:
                    try:
                        monitor.close()
                    except Exception:
                        pass
            try:
                super().stop()
            except Exception as exc:
                self._append_event(f"Ошибка остановки основного аудиопотока: {exc}")
            self._cable_monitor_available = False
            self._stream_started_at = None
            self._append_event("Аудиопотоки остановлены.")

    def close(self) -> None:
        # LiveVoiceEngine.close() would dispatch self.stop() a second time.
        # Stop exactly once, then release the base DSP resources.
        self.stop()
        with self._lock:
            self._board = None
            self._pitch_shifter = None
            self._np = None

    def diagnostics(self) -> dict[str, Any]:
        with self._metrics_lock:
            result = dict(self._metrics)
            events = list(self._events)
            durations = list(self._processing_times)
        durations.sort()
        p95 = durations[min(len(durations) - 1, int(len(durations) * 0.95))] if durations else 0.0
        result.update({
            "running": self.running,
            "stream_started_at": self._stream_started_at,
            "sample_rate": self._sample_rate,
            "block_size_target": BLOCK_SIZE,
            "input_device": dict(self._selected_input or {}),
            "output_device": dict(self._selected_output or {}),
            "cable_capture_device": dict(self._paired_cable_input or {}),
            "cable_monitor_available": self._cable_monitor_available,
            "cable_monitor_error": self._cable_monitor_error,
            "processing_ms_avg": (
                sum(durations) / len(durations) if durations else 0.0
            ),
            "processing_ms_p95": p95,
            "events": events,
        })
        try:
            result["stream_latency"] = getattr(self._stream, "latency", None)
            result["stream_cpu_load"] = (
                self._stream.cpu_load if self._stream is not None else None
            )
        except Exception:
            result["stream_latency"] = None
            result["stream_cpu_load"] = None
        return result

    def diagnostic_report(self) -> str:
        data = self.diagnostics()
        input_device = data["input_device"]
        output_device = data["output_device"]
        cable_device = data["cable_capture_device"]
        lines = [
            "VOICE READER PRO — LIVE AUDIO DIAGNOSTIC REPORT",
            f"Running: {data['running']}",
            f"Sample rate: {data['sample_rate']} Hz",
            f"DSP preset: {self.preset}",
            f"Input: {input_device.get('name', 'not selected')} "
            f"(index={input_device.get('index')}, API={input_device.get('hostapi_name')})",
            f"Output: {output_device.get('name', 'not selected')} "
            f"(index={output_device.get('index')}, API={output_device.get('hostapi_name')})",
            f"VB-CABLE capture: {cable_device.get('name', 'not found')}",
            f"VB-CABLE monitor available: {data['cable_monitor_available']}",
            f"VB-CABLE monitor error: {data['cable_monitor_error']}",
            f"Callbacks: {data['callback_count']}; cable callbacks: {data['cable_callback_count']}",
            f"Callback errors: {data['callback_errors']}; input overflows: {data['input_overflows']}; "
            f"output underflows: {data['output_underflows']}",
            f"Input RMS/Peak: {data['input_rms']:.6f}/{data['input_peak']:.6f}",
            f"DSP output RMS/Peak: {data['output_rms']:.6f}/{data['output_peak']:.6f}",
            f"VB-CABLE capture RMS/Peak: {data['cable_rms']:.6f}/{data['cable_peak']:.6f}",
            f"DSP processing ms avg/p95/last: {data['processing_ms_avg']:.3f}/"
            f"{data['processing_ms_p95']:.3f}/{data['last_callback_ms']:.3f}",
            f"PortAudio stream latency (input/output): {data['stream_latency']}",
            f"PortAudio stream CPU load: {data['stream_cpu_load']}",
            f"PortAudio status: {data['last_status']}",
            f"Last callback error: {data['last_error']}",
            "",
            "Note: DSP output RMS is measured before the device driver. "
            "Only the paired CABLE Output capture meter confirms signal at the VB-CABLE endpoint; "
            "it does not verify Discord input settings.",
            "",
            "Recent events:",
        ]
        lines.extend(data["events"][-30:] or ["(no events)"])
        return "\n".join(lines)
