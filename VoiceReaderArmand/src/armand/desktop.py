from __future__ import annotations

import asyncio
import logging
import os
import queue
import threading
import tkinter as tk
import webbrowser
from concurrent.futures import Future
from tkinter import messagebox, ttk

from armand.config import Settings, get_saved_discord_token, load_user_config, save_user_config
from armand.runtime import ArmandRuntime


class _TkLogHandler(logging.Handler):
    def __init__(self, sink: queue.Queue[str]) -> None:
        super().__init__()
        self.sink = sink
        self.setFormatter(logging.Formatter("%(asctime)s  %(levelname)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.sink.put_nowait(self.format(record))
        except Exception:
            self.handleError(record)


class ArmandDesktop:
    """Small native Windows shell; the actual services run on a private asyncio loop."""

    BG = "#0b0f16"
    PANEL = "#151c28"
    FG = "#f3f5fa"
    MUTED = "#9aa8bd"
    ACCENT = "#6e91f3"

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Voice Reader Armand")
        self.root.geometry("780x590")
        self.root.minsize(680, 500)
        self.root.configure(bg=self.BG)
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.logger = logging.getLogger("voice-reader-armand")
        self.logger.setLevel(logging.INFO)
        self.logger.handlers.clear()
        self.logger.addHandler(_TkLogHandler(self.log_queue))
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self._loop_main, name="armand-asyncio", daemon=True)
        self.loop_thread.start()
        self.runtime: ArmandRuntime | None = None
        self.pending_future: Future | None = None
        self.started = False
        self._closing = False
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(150, self._drain_logs)
        self.root.after(1000, self._refresh_status)

    def _loop_main(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        pending = asyncio.all_tasks(self.loop)
        for task in pending:
            task.cancel()
        if pending:
            self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self.loop.close()

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=self.BG)
        style.configure("TLabel", background=self.BG, foreground=self.FG, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=self.BG, foreground=self.MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=self.BG, foreground=self.FG, font=("Segoe UI Semibold", 21))
        style.configure("Accent.TButton", background=self.ACCENT, foreground="#ffffff", borderwidth=0, padding=(17, 10), font=("Segoe UI Semibold", 10))
        style.map("Accent.TButton", background=[("disabled", "#45516b"), ("active", "#86a2fa")])
        style.configure("Secondary.TButton", background="#263248", foreground=self.FG, borderwidth=0, padding=(14, 10))
        style.map("Secondary.TButton", background=[("active", "#34435f")])

        outer = ttk.Frame(self.root, padding=24)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 20))
        icon = tk.Label(header, text="♪", bg="#25385f", fg="#b9ccff", font=("Segoe UI", 22, "bold"), width=3, height=2)
        icon.pack(side="left", padx=(0, 14))
        title_box = ttk.Frame(header)
        title_box.pack(side="left", fill="x", expand=True)
        ttk.Label(title_box, text="Voice Reader Armand", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_box, text="Discord TTS · непрерывная фоновая музыка · локальный движок", style="Muted.TLabel").pack(anchor="w", pady=(3, 0))

        panel = tk.Frame(outer, bg=self.PANEL, highlightthickness=1, highlightbackground="#29364b")
        panel.pack(fill="x", pady=(0, 16))
        info = tk.Frame(panel, bg=self.PANEL)
        info.pack(fill="x", padx=18, pady=17)
        self.status_var = tk.StringVar(value="Приложение остановлено")
        tk.Label(info, textvariable=self.status_var, bg=self.PANEL, fg=self.FG, font=("Segoe UI Semibold", 12)).pack(anchor="w")
        self.detail_var = tk.StringVar(value="Нажми «Запустить», чтобы поднять веб-сервер и подключить Discord.")
        tk.Label(info, textvariable=self.detail_var, bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 9), wraplength=680, justify="left").pack(anchor="w", pady=(5, 0))
        controls = tk.Frame(panel, bg=self.PANEL)
        controls.pack(fill="x", padx=18, pady=(0, 17))
        self.start_button = ttk.Button(controls, text="Запустить", style="Accent.TButton", command=self._start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(controls, text="Остановить", style="Secondary.TButton", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=9)
        ttk.Button(controls, text="Открыть веб-интерфейс", style="Secondary.TButton", command=self._open_web).pack(side="left")
        ttk.Button(controls, text="Обновить музыку", style="Secondary.TButton", command=self._reload_music).pack(side="left", padx=9)
        ttk.Button(controls, text="Папка музыки", style="Secondary.TButton", command=self._open_music_folder).pack(side="left")
        ttk.Button(controls, text="Настройки Discord", style="Secondary.TButton", command=self._open_settings).pack(side="left", padx=9)
        ttk.Button(controls, text="Создать ссылку", style="Secondary.TButton", command=self._create_share_link).pack(side="left", padx=9)
        ttk.Button(controls, text="Остановить ссылку", style="Secondary.TButton", command=self._stop_share_link).pack(side="left")
        ttk.Button(controls, text="Копировать адрес", style="Secondary.TButton", command=self._copy_url).pack(side="right")

        log_header = ttk.Frame(outer)
        log_header.pack(fill="x", pady=(4, 8))
        ttk.Label(log_header, text="Журнал приложения", style="TLabel").pack(side="left")
        ttk.Button(log_header, text="Копировать журнал", style="Secondary.TButton", command=self._copy_logs).pack(side="right")
        log_frame = tk.Frame(outer, bg="#080b11", highlightthickness=1, highlightbackground="#283247")
        log_frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_frame, bg="#080b11", fg="#d4deef", insertbackground=self.FG, relief="flat", font=("Cascadia Mono", 9), wrap="word", padx=12, pady=10, state="disabled")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Label(footer, text="TTS powered by TeraTTSv2 by TeraSpace · Discord-токен сохраняется в системном хранилище Windows.", style="Muted.TLabel").pack(side="left")
        ttk.Label(footer, text="v0.1.0", style="Muted.TLabel").pack(side="right")

    def _start(self) -> None:
        if self.pending_future and not self.pending_future.done():
            return
        try:
            settings = Settings.from_env()
            self.runtime = ArmandRuntime(settings, self.logger)
        except Exception as exc:
            messagebox.showerror("Ошибка конфигурации", str(exc), parent=self.root)
            return
        self.status_var.set("Запуск сервисов…")
        self.detail_var.set("Запускаю локальный веб-сервер, аудиосистему и подключение Discord.")
        self.start_button.configure(state="disabled")
        self.pending_future = asyncio.run_coroutine_threadsafe(self.runtime.start(), self.loop)
        self.pending_future.add_done_callback(lambda future: self.root.after(0, self._start_finished, future))

    def _start_finished(self, future: Future) -> None:
        try:
            future.result()
            self.started = True
            self.status_var.set("Сервисы запущены")
            self.detail_var.set(f"Локальная защищённая панель: http://{self.runtime.settings.host}:{self.runtime.settings.port}")
            self.stop_button.configure(state="normal")
        except Exception as exc:
            self.status_var.set("Не удалось запустить приложение")
            self.detail_var.set(str(exc))
            self.start_button.configure(state="normal")
            messagebox.showerror("Ошибка запуска", str(exc), parent=self.root)

    def _stop(self) -> None:
        if not self.runtime or self.pending_future and not self.pending_future.done():
            return
        self.stop_button.configure(state="disabled")
        self.status_var.set("Остановка…")
        self.pending_future = asyncio.run_coroutine_threadsafe(self.runtime.stop(), self.loop)
        self.pending_future.add_done_callback(lambda future: self.root.after(0, self._stop_finished, future))

    def _stop_finished(self, future: Future) -> None:
        try:
            future.result()
            self.status_var.set("Приложение остановлено")
            self.detail_var.set("Сервисы завершены; старые сообщения и музыка не продолжают воспроизводиться.")
        except Exception as exc:
            self.status_var.set("Остановка завершилась с ошибкой")
            self.detail_var.set(str(exc))
        self.started = False
        self.runtime = None
        self.start_button.configure(state="normal")

    def _open_web(self) -> None:
        if not self.runtime:
            messagebox.showinfo("Веб-интерфейс", "Сначала запусти приложение.", parent=self.root)
            return
        webbrowser.open(self.runtime.access_url)

    def _reload_music(self) -> None:
        if not self.runtime:
            messagebox.showinfo("Музыка", "Сначала запусти приложение.", parent=self.root)
            return
        async def reload_music() -> None:
            await asyncio.to_thread(self.runtime.reload_music)
        future = asyncio.run_coroutine_threadsafe(reload_music(), self.loop)
        future.add_done_callback(lambda result: self.root.after(0, self._music_reload_finished, result))

    def _music_reload_finished(self, future: Future) -> None:
        try:
            future.result()
            self.detail_var.set(f"Фоновая музыка перезапущена: {self.runtime.settings.music_path}")
        except Exception as exc:
            messagebox.showerror("Ошибка музыки", str(exc), parent=self.root)

    def _open_music_folder(self) -> None:
        try:
            folder = Settings.from_env().music_path.parent
            folder.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(str(folder))
            else:
                webbrowser.open(folder.as_uri())
        except Exception as exc:
            messagebox.showerror("Папка музыки", str(exc), parent=self.root)

    def _copy_logs(self) -> None:
        content = self.log_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.detail_var.set("Журнал скопирован в буфер обмена")

    def _open_settings(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Настройки Voice Reader Armand")
        dialog.configure(bg=self.BG)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        profile = load_user_config()
        saved_token = get_saved_discord_token()
        frame = tk.Frame(dialog, bg=self.PANEL, padx=22, pady=20)
        frame.pack(fill="both", expand=True, padx=16, pady=16)

        tk.Label(frame, text="Discord bot token", bg=self.PANEL, fg=self.FG, font=("Segoe UI Semibold", 11)).pack(anchor="w")
        token_entry = tk.Entry(frame, show="•", width=54, bg="#0d121c", fg=self.FG, insertbackground=self.FG, relief="flat")
        token_entry.pack(fill="x", pady=(6, 3), ipady=7)
        token_hint = "Токен уже сохранён в хранилище Windows" if saved_token else "Вставь токен бота — он сохранится в системном хранилище"
        tk.Label(frame, text=token_hint, bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 14))

        tk.Label(frame, text="ID голосового канала Discord", bg=self.PANEL, fg=self.FG, font=("Segoe UI Semibold", 10)).pack(anchor="w")
        channel_entry = tk.Entry(frame, width=54, bg="#0d121c", fg=self.FG, insertbackground=self.FG, relief="flat")
        channel_entry.insert(0, str(profile.get("voice_channel_id", "")))
        channel_entry.pack(fill="x", pady=(6, 14), ipady=7)

        tk.Label(frame, text="Голос по умолчанию", bg=self.PANEL, fg=self.FG, font=("Segoe UI Semibold", 10)).pack(anchor="w")
        style_var = tk.StringVar(value=profile.get("voice_style", "ru_m5"))
        style_box = ttk.Combobox(frame, textvariable=style_var, state="readonly", values=("ru_m5", "eng_m4"), width=50)
        style_box.pack(fill="x", pady=(6, 8))
        tk.Label(frame, text="ru_m5 — русский мужской · eng_m4 — мужской с иностранным акцентом", bg=self.PANEL, fg=self.MUTED, font=("Segoe UI", 8), wraplength=420, justify="left").pack(anchor="w")

        def save() -> None:
            try:
                channel_id = int(channel_entry.get().strip())
                save_user_config(channel_id, style_var.get(), token_entry.get())
            except Exception as exc:
                messagebox.showerror("Не удалось сохранить", str(exc), parent=dialog)
                return
            dialog.destroy()
            if self.runtime:
                messagebox.showinfo("Настройки сохранены", "Настройки применятся после остановки и повторного запуска Armand.", parent=self.root)
            else:
                self.detail_var.set("Настройки Discord сохранены в профиле Windows.")

        buttons = tk.Frame(frame, bg=self.PANEL)
        buttons.pack(fill="x", pady=(18, 0))
        ttk.Button(buttons, text="Отмена", style="Secondary.TButton", command=dialog.destroy).pack(side="right")
        ttk.Button(buttons, text="Сохранить", style="Accent.TButton", command=save).pack(side="right", padx=(0, 8))

        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{x}+{y}")

    def _create_share_link(self) -> None:
        if not self.runtime:
            messagebox.showinfo("Публичная ссылка", "Сначала запусти приложение.", parent=self.root)
            return
        self.detail_var.set("Создаю временный защищённый туннель…")
        future = asyncio.run_coroutine_threadsafe(self.runtime.create_share_link(), self.loop)
        future.add_done_callback(lambda result: self.root.after(0, self._share_link_finished, result))

    def _share_link_finished(self, future: Future) -> None:
        try:
            url = future.result()
            self.root.clipboard_clear()
            self.root.clipboard_append(url)
            self.detail_var.set("Временная ссылка создана и скопирована. Она работает, пока приложение и туннель запущены.")
        except Exception as exc:
            self.detail_var.set(str(exc))
            messagebox.showerror("Публичная ссылка", str(exc), parent=self.root)

    def _stop_share_link(self) -> None:
        if not self.runtime:
            return
        future = asyncio.run_coroutine_threadsafe(self.runtime.stop_share_link(), self.loop)
        future.add_done_callback(lambda result: self.root.after(0, lambda: self.detail_var.set("Публичная ссылка остановлена.")))

    def _copy_url(self) -> None:
        if not self.runtime:
            return
        address = self.runtime.public_url if self.runtime.tunnel.running and self.runtime.public_url else self.runtime.access_url
        self.root.clipboard_clear()
        self.root.clipboard_append(address)
        self.detail_var.set("Адрес скопирован в буфер обмена")

    def _refresh_status(self) -> None:
        if self.started and self.runtime:
            state = self.runtime.status()
            parts = []
            parts.append("Discord подключён" if state["discord_connected"] else "Discord не подключён")
            parts.append("TTS-модель найдена" if state["tts_model_available"] else "TTS-модель не установлена")
            parts.append("музыка готова" if state["music_available"] else "музыка не найдена")
            parts.append("публичная ссылка активна" if state["share_link_active"] else "публичная ссылка не создана")
            self.detail_var.set(" · ".join(parts) + f" · http://{self.runtime.settings.host}:{self.runtime.settings.port}")
        self.root.after(1000, self._refresh_status)

    def _drain_logs(self) -> None:
        changed = False
        while True:
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            changed = True
        if changed:
            self.log_text.configure(state="disabled")
            self.log_text.see("end")
        self.root.after(150, self._drain_logs)

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        self.status_var.set("Завершение работы…")
        self.detail_var.set("Корректно останавливаю Discord, музыку и TTS.")

        # Wait for an in-flight start/stop operation first, then complete
        # runtime cleanup. In particular, SpeechWorker waits for any active
        # ONNX inference thread before TTS sessions are unloaded.
        pending = self.pending_future
        runtime = self.runtime

        async def shutdown() -> None:
            if pending is not None and not pending.done():
                try:
                    await asyncio.wrap_future(pending)
                except Exception:
                    # A failed startup is already rolled back by ArmandRuntime.
                    pass
            if runtime is not None:
                await runtime.stop()

        if runtime is None and (pending is None or pending.done()):
            self._finish_close(None)
            return

        future = asyncio.run_coroutine_threadsafe(shutdown(), self.loop)
        future.add_done_callback(
            lambda completed: self.root.after(0, self._finish_close, completed)
        )

    def _finish_close(self, future: Future | None) -> None:
        if future is not None:
            try:
                future.result()
            except Exception:
                self.logger.exception("Ошибка при завершении Voice Reader Armand")
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.loop_thread.join(timeout=3)
        self.root.destroy()


def launch_desktop() -> None:
    app = ArmandDesktop()
    app.root.mainloop()
