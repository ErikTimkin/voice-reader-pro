"""Dark diagnostic UI for the independent live microphone mode."""
from __future__ import annotations

import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from voice_reader.live_audio import PRESETS
from voice_reader.live_audio_diagnostics import (
    DiagnosticLiveVoiceEngine,
    callback_startup_timed_out,
    list_diagnostic_audio_devices,
)


class LiveVoiceApp:
    def __init__(self, root: tk.Tk, on_back=None):
        self.root = root
        self.on_back = on_back
        self.engine = DiagnosticLiveVoiceEngine()
        self.devices = []
        self.input_lookup = {}
        self.output_lookup = {}
        self._poll_job = None
        self._updating_controls = False
        self._last_event_snapshot = ""

        root.title("Voice Reader Pro — Live Voice Changer")
        root.geometry("820x900")
        root.minsize(700, 760)
        root.configure(bg="#090d18")
        root.option_add("*Font", ("Segoe UI", 9))

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        bg, panel, field = "#090d18", "#121a2b", "#0b1322"
        text, muted, purple = "#edf2ff", "#93a0b6", "#887cff"
        style.configure("Live.TFrame", background=bg)
        style.configure("LiveCard.TFrame", background=panel)
        style.configure("LiveTitle.TLabel", background=bg, foreground=text, font=("Segoe UI", 22, "bold"))
        style.configure("LiveSub.TLabel", background=bg, foreground=muted, font=("Segoe UI", 9))
        style.configure("LiveCardTitle.TLabel", background=panel, foreground=text, font=("Segoe UI", 11, "bold"))
        style.configure("LiveField.TLabel", background=panel, foreground="#aebbd0", font=("Segoe UI", 9, "bold"))
        style.configure("LiveStatus.TLabel", background=bg, foreground="#f2d28b", font=("Segoe UI", 10, "bold"))
        style.configure("Live.TCombobox", fieldbackground=field, background=field, foreground=text, padding=7)
        style.configure("Live.TButton", background="#26334b", foreground=text, padding=(10, 7), borderwidth=0)
        style.map("Live.TButton", background=[("active", "#33435f")])
        style.configure("LivePrimary.TButton", background=purple, foreground="white",
                        font=("Segoe UI", 10, "bold"), padding=(14, 11), borderwidth=0)
        style.map("LivePrimary.TButton", background=[("active", "#9a90ff"), ("disabled", "#4c4a70")])
        style.configure("Live.Horizontal.TProgressbar", troughcolor=field, background=purple, thickness=10)

        outer = ttk.Frame(root, style="Live.TFrame", padding=18)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer, style="Live.TFrame")
        header.pack(fill="x", pady=(0, 12))
        title_line = ttk.Frame(header, style="Live.TFrame")
        title_line.pack(fill="x")
        ttk.Label(title_line, text="Изменение голоса", style="LiveTitle.TLabel").pack(side="left")
        if on_back:
            ttk.Button(title_line, text="← Все режимы", style="Live.TButton",
                       command=self.back).pack(side="right")
        ttk.Label(header, text="Микрофон → DSP → VB-CABLE → Discord",
                  style="LiveSub.TLabel").pack(anchor="w", pady=(3, 0))

        devices_card = ttk.Frame(outer, style="LiveCard.TFrame", padding=13)
        devices_card.pack(fill="x", pady=(0, 10))
        ttk.Label(devices_card, text="Аудиоустройства", style="LiveCardTitle.TLabel").pack(anchor="w", pady=(0, 8))
        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        ttk.Label(devices_card, text="ФИЗИЧЕСКИЙ МИКРОФОН", style="LiveField.TLabel").pack(anchor="w")
        self.input_combo = ttk.Combobox(devices_card, textvariable=self.input_var, state="readonly")
        self.input_combo.pack(fill="x", pady=(3, 7))
        ttk.Label(devices_card, text="ВЫХОД В VB-CABLE (CABLE INPUT)", style="LiveField.TLabel").pack(anchor="w")
        self.output_combo = ttk.Combobox(devices_card, textvariable=self.output_var, state="readonly")
        self.output_combo.pack(fill="x", pady=(3, 7))
        device_actions = ttk.Frame(devices_card, style="LiveCard.TFrame")
        device_actions.pack(fill="x")
        ttk.Button(device_actions, text="Обновить список", style="Live.TButton",
                   command=self.refresh_devices).pack(side="left")
        ttk.Button(device_actions, text="Установить VB-CABLE", style="Live.TButton",
                   command=lambda: webbrowser.open("https://vb-audio.com/Cable/")).pack(side="right")
        ttk.Label(
            devices_card,
            text="Выбирай микрофон и CABLE Input через один и тот же драйвер (например, оба WASAPI). "
                 "В Discord в качестве микрофона выбери CABLE Output.",
            style="LiveSub.TLabel", wraplength=740,
        ).pack(anchor="w", pady=(7, 0))

        presets_card = ttk.Frame(outer, style="LiveCard.TFrame", padding=13)
        presets_card.pack(fill="x", pady=(0, 10))
        ttk.Label(presets_card, text="Готовые эффекты", style="LiveCardTitle.TLabel").pack(anchor="w", pady=(0, 7))
        presets_grid = ttk.Frame(presets_card, style="LiveCard.TFrame")
        presets_grid.pack(fill="x")
        for i, name in enumerate(PRESETS):
            button = ttk.Button(
                presets_grid, text=name, style="Live.TButton",
                command=lambda selected=name: self.select_preset(selected),
            )
            button.grid(row=i // 3, column=i % 3, sticky="ew", padx=3, pady=3)
            presets_grid.columnconfigure(i % 3, weight=1)
        self.selected_preset = tk.StringVar(value="Выбран эффект: Обычный")
        ttk.Label(presets_card, textvariable=self.selected_preset, style="LiveSub.TLabel").pack(anchor="w", pady=(5, 0))

        custom_card = ttk.Frame(outer, style="LiveCard.TFrame", padding=13)
        custom_card.pack(fill="x", pady=(0, 10))
        ttk.Label(custom_card, text="Ручная настройка", style="LiveCardTitle.TLabel").pack(anchor="w", pady=(0, 6))
        self.values = {
            "pitch": tk.DoubleVar(value=0.0),
            "bass": tk.DoubleVar(value=0.0),
            "treble": tk.DoubleVar(value=0.0),
            "drive": tk.DoubleVar(value=0.0),
        }
        self.value_labels = {}
        slider_specs = (
            ("pitch", "Высота голоса", -8, 8, " полутонов"),
            ("bass", "Бас", -12, 12, " дБ"),
            ("treble", "Высокие частоты", -12, 12, " дБ"),
            ("drive", "Искажение", 0, 30, " дБ"),
        )
        for key, title, minimum, maximum, suffix in slider_specs:
            line = ttk.Frame(custom_card, style="LiveCard.TFrame")
            line.pack(fill="x", pady=2)
            ttk.Label(line, text=title, style="LiveField.TLabel").pack(side="left")
            value_label = ttk.Label(line, text=f"0{suffix}", style="LiveSub.TLabel")
            value_label.pack(side="right")
            self.value_labels[key] = (value_label, suffix)
            scale = ttk.Scale(
                custom_card, from_=minimum, to=maximum, variable=self.values[key],
                command=lambda value, k=key: self._slider_changed(k, value),
            )
            scale.pack(fill="x", pady=(0, 3))

        diagnostic_card = ttk.Frame(outer, style="LiveCard.TFrame", padding=13)
        diagnostic_card.pack(fill="both", expand=True, pady=(0, 10))
        ttk.Label(diagnostic_card, text="Диагностика аудиотракта", style="LiveCardTitle.TLabel").pack(anchor="w", pady=(0, 8))
        self.status = tk.StringVar(value="Остановлено")
        ttk.Label(outer, textvariable=self.status, style="LiveStatus.TLabel").pack(anchor="w", pady=(0, 6))

        self.meter_vars = {}
        self.meter_value_labels = {}
        for key, label in (
            ("input", "Микрофон — вход"),
            ("output", "DSP → PortAudio — выходной буфер"),
            ("cable", "CABLE Output — чтение из VB-CABLE"),
        ):
            line = ttk.Frame(diagnostic_card, style="LiveCard.TFrame")
            line.pack(fill="x", pady=3)
            ttk.Label(line, text=label, style="LiveField.TLabel").pack(side="left")
            value = tk.StringVar(value="RMS 0.0000 · Peak 0.0000")
            ttk.Label(line, textvariable=value, style="LiveSub.TLabel").pack(side="right")
            self.meter_value_labels[key] = value
            meter = ttk.Progressbar(
                diagnostic_card, maximum=100, mode="determinate",
                style="Live.Horizontal.TProgressbar",
            )
            meter.pack(fill="x", pady=(0, 3))
            self.meter_vars[key] = meter

        self.stats = tk.StringVar(
            value="Частота: — · Callback: 0 · Ошибки: 0 · Input overflow: 0 · Output underflow: 0"
        )
        ttk.Label(diagnostic_card, textvariable=self.stats, style="LiveSub.TLabel",
                  wraplength=740).pack(anchor="w", pady=(4, 3))
        self.device_status = tk.StringVar(value="Устройства: не запущены")
        ttk.Label(diagnostic_card, textvariable=self.device_status, style="LiveSub.TLabel",
                  wraplength=740).pack(anchor="w", pady=(0, 5))

        log_header = ttk.Frame(diagnostic_card, style="LiveCard.TFrame")
        log_header.pack(fill="x")
        ttk.Label(log_header, text="Журнал событий", style="LiveField.TLabel").pack(side="left")
        ttk.Button(log_header, text="Копировать отчёт", style="Live.TButton",
                   command=self.copy_report).pack(side="right")
        self.log_box = tk.Text(
            diagnostic_card, height=4, bg="#0b1322", fg="#cbd5e1",
            insertbackground="white", relief="flat", wrap="word",
            font=("Consolas", 8), state="disabled",
        )
        self.log_box.pack(fill="both", expand=True, pady=(5, 0))

        actions = ttk.Frame(outer, style="Live.TFrame")
        actions.pack(fill="x")
        self.start_button = ttk.Button(
            actions, text="▶  Запустить обработку", style="LivePrimary.TButton",
            command=self.toggle,
        )
        self.start_button.pack(fill="x")

        self.refresh_devices()
        self.engine.configure("Обычный")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._schedule_poll()

    def refresh_devices(self):
        if self.engine.running:
            messagebox.showinfo("Voice Reader Pro", "Сначала останови аудиопоток.")
            return
        try:
            self.devices = list_diagnostic_audio_devices()
        except Exception as exc:
            self.devices = []
            self.status.set(f"Не удалось перечислить аудиоустройства: {exc}")
            self.input_combo["values"] = ()
            self.output_combo["values"] = ()
            return

        self.input_lookup = {}
        self.output_lookup = {}
        inputs, outputs = [], []
        for device in self.devices:
            api = device.get("hostapi_name", "Audio API")
            label = f'{device["index"]} — {device["name"]} [{api}]'
            if device["inputs"] > 0:
                inputs.append(label)
                self.input_lookup[label] = device
            if device["outputs"] > 0:
                outputs.append(label)
                self.output_lookup[label] = device
        self.input_combo["values"] = inputs
        self.output_combo["values"] = outputs

        if inputs and self.input_var.get() not in self.input_lookup:
            physical = [
                label for label in inputs
                if "cable output" not in label.lower()
                and "vb-audio" not in label.lower()
            ]
            preferred = next(
                (label for label in physical if self.input_lookup[label].get("is_default_input")),
                None,
            )
            if preferred is None:
                preferred = next(
                    (label for label in physical
                     if "microphone" in label.lower() or "микрофон" in label.lower()),
                    physical[0] if physical else inputs[0],
                )
            self.input_var.set(preferred)

        if outputs and self.output_var.get() not in self.output_lookup:
            input_device = self.input_lookup.get(self.input_var.get())
            input_api = input_device.get("hostapi") if input_device else None
            cable_outputs = [
                label for label in outputs
                if ("cable" in label.lower() or "vb-audio" in label.lower())
                and "input" in label.lower()
            ]
            same_api = next(
                (label for label in cable_outputs
                 if self.output_lookup[label].get("hostapi") == input_api),
                None,
            )
            preferred = same_api or (cable_outputs[0] if cable_outputs else None)
            if preferred is None:
                preferred = next(
                    (label for label in outputs if self.output_lookup[label].get("is_default_output")),
                    outputs[0],
                )
            self.output_var.set(preferred)

        if not inputs or not outputs:
            self.status.set("Не найдены устройства ввода или вывода.")
        else:
            self.status.set("Устройства найдены. Проверь совпадение WASAPI/MME у входа и выхода.")

    def select_preset(self, name: str):
        try:
            self.engine.configure(name)
            settings = PRESETS[name]
            self._updating_controls = True
            try:
                for key, variable in self.values.items():
                    variable.set(float(settings.get(key, 0.0)))
                    self._update_value_label(key)
            finally:
                self._updating_controls = False
            self.selected_preset.set(f"Выбран эффект: {name}")
        except Exception as exc:
            messagebox.showerror("Voice Reader Pro", f"Не удалось применить эффект: {exc}")

    def _update_value_label(self, key: str):
        label, suffix = self.value_labels[key]
        label.configure(text=f"{self.values[key].get():+.1f}{suffix}")

    def _slider_changed(self, key: str, value: str):
        self._update_value_label(key)
        if self._updating_controls:
            return
        self.selected_preset.set("Выбран эффект: Ручная настройка")
        settings = {name: variable.get() for name, variable in self.values.items()}
        settings["radio"] = False
        try:
            self.engine.configure("Обычный", settings)
        except Exception as exc:
            self.status.set(f"Не удалось изменить DSP: {exc}")

    def toggle(self):
        if self.engine.running:
            self.stop()
            return
        input_device = self.input_lookup.get(self.input_var.get())
        output_device = self.output_lookup.get(self.output_var.get())
        if not input_device or not output_device:
            messagebox.showwarning("Voice Reader Pro", "Выбери физический микрофон и CABLE Input.")
            return
        output_name = output_device["name"].lower()
        if "cable input" not in output_name and "vb-audio" not in output_name:
            messagebox.showwarning(
                "Voice Reader Pro",
                "В качестве выхода выбери CABLE Input (VB-Audio Virtual Cable).",
            )
            return
        if input_device.get("hostapi") != output_device.get("hostapi"):
            messagebox.showwarning(
                "Voice Reader Pro",
                "Микрофон и CABLE Input выбраны через разные драйверы. "
                "Выбери две строки с одинаковой пометкой в квадратных скобках "
                "(например, обе WASAPI).",
            )
            return
        try:
            self.engine.start(input_device["index"], output_device["index"])
            self.start_button.configure(text="■  Остановить обработку")
            self.status.set("Поток запускается — проверяю вход, DSP и VB-CABLE…")
        except Exception as exc:
            self.engine.stop()
            self.start_button.configure(text="▶  Запустить обработку")
            self.status.set("Не удалось запустить аудиопоток.")
            messagebox.showerror("Voice Reader Pro", f"Не удалось запустить аудиопоток:\n\n{exc}")

    def stop(self):
        try:
            self.engine.stop()
        finally:
            self.start_button.configure(text="▶  Запустить обработку")
            self.status.set("Остановлено")

    def _meter(self, key: str, rms: float, peak: float):
        self.meter_value_labels[key].set(f"RMS {rms:.4f} · Peak {peak:.4f}")
        self.meter_vars[key]["value"] = min(100.0, max(0.0, peak * 100.0))

    def _poll(self):
        self._poll_job = None
        data = self.engine.diagnostics()
        self._meter("input", data["input_rms"], data["input_peak"])
        self._meter("output", data["output_rms"], data["output_peak"])
        self._meter("cable", data["cable_rms"], data["cable_peak"])

        self.stats.set(
            f"Частота: {data['sample_rate']} Hz · Callback: {data['callback_count']} · "
            f"Ошибки: {data['callback_errors']} · Input overflow: {data['input_overflows']} · "
            f"Output underflow: {data['output_underflows']} · "
            f"DSP p95: {data['processing_ms_p95']:.2f} мс · "
            f"PA CPU: {data['stream_cpu_load'] if data['stream_cpu_load'] is not None else '—'}"
        )
        input_device = data["input_device"]
        output_device = data["output_device"]
        cable_device = data["cable_capture_device"]
        self.device_status.set(
            f"Вход: {input_device.get('name', '—')} [{input_device.get('hostapi_name', '—')}] · "
            f"Выход: {output_device.get('name', '—')} [{output_device.get('hostapi_name', '—')}] · "
            f"Монитор: {cable_device.get('name', 'не найден')}"
        )

        events = "\n".join(data["events"][-8:])
        if events != self._last_event_snapshot:
            self._last_event_snapshot = events
            self.log_box.configure(state="normal")
            self.log_box.delete("1.0", "end")
            self.log_box.insert("end", events or "Журнал пока пуст.")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        if data["last_error"]:
            # Do not keep feeding silence into the virtual cable after a fatal
            # callback failure. Stop from the UI thread, never inside PortAudio.
            self.status.set(f"Ошибка аудиоколбэка: {data['last_error']}")
            if data["running"]:
                try:
                    self.engine.stop()
                except Exception as exc:
                    self.status.set(
                        f"Ошибка аудиообработки: {data['last_error']} · Ошибка остановки: {exc}"
                    )
            self.start_button.configure(text="▶  Запустить обработку")
        elif not data["running"]:
            if data.get("stream_started_at") is not None:
                try:
                    self.engine.stop()
                except Exception as exc:
                    self.status.set(f"Аудиопоток остановился до первого callback; ошибка закрытия: {exc}")
                else:
                    self.status.set("Аудиопоток остановился до первого callback. Проверь устройство и драйвер.")
                self.start_button.configure(text="▶  Запустить обработку")
            elif data["callback_count"] > 0:
                self.status.set("Аудиопоток остановлен или устройство отключено.")
                self.start_button.configure(text="▶  Запустить обработку")
        elif data["callback_count"] == 0:
            if callback_startup_timed_out(
                data.get("stream_started_at"), time.monotonic()
            ):
                try:
                    self.engine.stop()
                except Exception as exc:
                    self.status.set(f"Callback не поступил за 5 секунд; ошибка остановки: {exc}")
                else:
                    self.status.set(
                        "За 5 секунд не поступил ни один ауди callback. "
                        "Проверь микрофон, CABLE Input и выбранный аудиодрайвер."
                    )
                self.start_button.configure(text="▶  Запустить обработку")
            else:
                self.status.set("Поток открыт, ожидаю первый callback…")
        elif data["last_callback_at"] is not None and time.monotonic() - data["last_callback_at"] > 1.0:
            self.status.set("Поток не выдаёт callback больше 1 секунды. Проверь драйвер/устройство.")
        elif (
            data["last_input_signal_at"] is None
            or time.monotonic() - data["last_input_signal_at"] > 2.0
        ):
            self.status.set("Нет входящего сигнала. Проверь микрофон, mute и уровень Windows.")
        elif data["output_rms"] < 0.0002:
            self.status.set("Микрофон сигнал получает, но DSP output сейчас практически нулевой.")
        elif data["cable_monitor_available"]:
            if (
                data["last_cable_signal_at"] is not None
                and time.monotonic() - data["last_cable_signal_at"] <= 2.0
            ):
                self.status.set("Сигнал обнаружен на CABLE Output. VB-CABLE принимает аудио.")
            else:
                self.status.set("DSP выдаёт сигнал, но на CABLE Output он не обнаружен.")
        else:
            self.status.set(
                "Микрофон и DSP выдают сигнал. Приём VB-CABLE не подтверждён: "
                + str(data["cable_monitor_error"] or "монитор недоступен")
            )

        if self.root.winfo_exists():
            self._schedule_poll()

    def _schedule_poll(self):
        self._poll_job = self.root.after(250, self._poll)

    def copy_report(self):
        report = self.engine.diagnostic_report()
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(report)
            self.status.set("Диагностический отчёт скопирован.")
        except tk.TclError as exc:
            messagebox.showerror("Voice Reader Pro", f"Не удалось скопировать отчёт: {exc}")

    def back(self):
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        self.engine.close()
        if self.on_back:
            self.on_back()

    def close(self):
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        self.engine.close()
        self.root.destroy()
