from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from dotenv import load_dotenv

from .audio import list_audio_devices
from .pipeline import SessionConfig, run_session

TK_IMPORT_ERROR: Exception | None = None
try:
    import tkinter as tk
    from tkinter import BOTH, END, LEFT, RIGHT, W, X, filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText
except Exception as exc:  # noqa: BLE001
    TK_IMPORT_ERROR = exc

CONFIG_PATH = Path.home() / ".meetingbuddy" / "gui_config.json"
REMOTE_NAME_HINTS = ("blackhole", "teams", "loopback", "soundflower", "zoom")
LANGUAGE_OPTIONS = ("zh", "en", "ja", "ko", "fr", "de", "es", "auto")


def _load_config() -> dict[str, str]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    return {str(k): str(v) for k, v in data.items()}


def _save_config(data: dict[str, str]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _device_display(index: int, name: str) -> str:
    return f"[{index}] {name}"


def _parse_device_index(value: str) -> int:
    if not value.startswith("["):
        raise ValueError(f"Invalid device value: {value}")
    end = value.find("]")
    if end <= 1:
        raise ValueError(f"Invalid device value: {value}")
    return int(value[1:end])


def _pick_remote_index(devices: list[tuple[int, str]], mic_index: int) -> int:
    for index, name in devices:
        if index == mic_index:
            continue
        if any(hint in name.lower() for hint in REMOTE_NAME_HINTS):
            return index
    for index, _ in devices:
        if index != mic_index:
            return index
    return mic_index


def _normalize_language(value: str) -> str | None:
    cleaned = value.strip().lower()
    if cleaned in {"", "auto", "auto-detect", "自动"}:
        return None
    return cleaned


class MeetingBuddyApp:
    def __init__(self, root: tk.Tk) -> None:
        load_dotenv()
        self.root = root
        self.root.title("MeetingBuddy")
        self.root.geometry("820x560")

        self.devices: list[tuple[int, str]] = []
        self.session_thread: threading.Thread | None = None
        self.stop_event: threading.Event | None = None
        self.pending_close = False

        defaults = _load_config()
        default_key = defaults.get("openai_api_key", os.getenv("OPENAI_API_KEY", ""))
        default_storage = defaults.get(
            "storage_dir",
            os.getenv("MEETING_STORAGE_DIR", str(Path.cwd() / "meetings")),
        )
        default_language = defaults.get("meeting_language", os.getenv("MEETING_LANGUAGE", "zh"))
        default_mode = defaults.get("speaker_mode", os.getenv("MEETING_SPEAKER_MODE", "track"))
        default_mic = defaults.get("mic_device", "")

        self.openai_key_var = tk.StringVar(value=default_key)
        self.storage_dir_var = tk.StringVar(value=default_storage)
        self.language_var = tk.StringVar(value=default_language.strip() or "zh")
        self.speaker_mode_var = tk.StringVar(value=default_mode if default_mode in {"track", "llm"} else "track")
        self.mic_device_var = tk.StringVar(value=default_mic)
        self.status_var = tk.StringVar(value="Ready")

        self._build_layout()
        self._refresh_devices(initial=True)
        self.root.protocol("WM_DELETE_WINDOW", self._handle_close)

    def _build_layout(self) -> None:
        content = ttk.Frame(self.root, padding=12)
        content.pack(fill=BOTH, expand=True)

        form = ttk.Frame(content)
        form.pack(fill=X)

        ttk.Label(form, text="OpenAI Key").grid(row=0, column=0, sticky=W, padx=(0, 8), pady=6)
        key_entry = ttk.Entry(form, textvariable=self.openai_key_var, show="*", width=64)
        key_entry.grid(row=0, column=1, sticky=W, pady=6)

        ttk.Label(form, text="本地麦克风音轨").grid(row=1, column=0, sticky=W, padx=(0, 8), pady=6)
        self.mic_combo = ttk.Combobox(form, textvariable=self.mic_device_var, state="readonly", width=62)
        self.mic_combo.grid(row=1, column=1, sticky=W, pady=6)
        ttk.Button(form, text="刷新设备", command=self._refresh_devices).grid(row=1, column=2, sticky=W, padx=(8, 0))

        ttk.Label(form, text="文件保存路径").grid(row=2, column=0, sticky=W, padx=(0, 8), pady=6)
        ttk.Entry(form, textvariable=self.storage_dir_var, width=64).grid(row=2, column=1, sticky=W, pady=6)
        ttk.Button(form, text="选择", command=self._choose_storage_dir).grid(row=2, column=2, sticky=W, padx=(8, 0))

        ttk.Label(form, text="Speaker Mode").grid(row=3, column=0, sticky=W, padx=(0, 8), pady=6)
        mode_combo = ttk.Combobox(
            form,
            textvariable=self.speaker_mode_var,
            values=["track", "llm"],
            state="readonly",
            width=20,
        )
        mode_combo.grid(row=3, column=1, sticky=W, pady=6)

        ttk.Label(form, text="通话语言").grid(row=4, column=0, sticky=W, padx=(0, 8), pady=6)
        self.language_combo = ttk.Combobox(
            form,
            textvariable=self.language_var,
            values=LANGUAGE_OPTIONS,
            state="normal",
            width=20,
        )
        self.language_combo.grid(row=4, column=1, sticky=W, pady=6)

        btn_row = ttk.Frame(content)
        btn_row.pack(fill=X, pady=(10, 8))
        self.save_button = ttk.Button(btn_row, text="保存配置", command=self._save_settings)
        self.save_button.pack(side=LEFT)

        self.start_button = ttk.Button(btn_row, text="开始", command=self._start_session)
        self.start_button.pack(side=LEFT, padx=(8, 0))

        self.stop_button = ttk.Button(btn_row, text="停止", command=self._stop_session, state="disabled")
        self.stop_button.pack(side=LEFT, padx=(8, 0))

        ttk.Label(btn_row, textvariable=self.status_var).pack(side=RIGHT)

        log_frame = ttk.Frame(content)
        log_frame.pack(fill=BOTH, expand=True)
        ttk.Label(log_frame, text="运行日志").pack(anchor=W)
        self.log_widget = ScrolledText(log_frame, wrap=tk.WORD, height=20)
        self.log_widget.pack(fill=BOTH, expand=True, pady=(6, 0))
        self.log_widget.configure(state="disabled")

    def _append_log(self, message: str) -> None:
        self.log_widget.configure(state="normal")
        self.log_widget.insert(END, message.rstrip() + "\n")
        self.log_widget.see(END)
        self.log_widget.configure(state="disabled")

    def _thread_log(self, message: str) -> None:
        self.root.after(0, lambda: self._append_log(message))

    def _choose_storage_dir(self) -> None:
        selected = filedialog.askdirectory(
            initialdir=self.storage_dir_var.get() or str(Path.home()),
            title="选择会议文件保存路径",
        )
        if selected:
            self.storage_dir_var.set(selected)

    def _refresh_devices(self, initial: bool = False) -> None:
        try:
            self.devices = list_audio_devices()
        except Exception as exc:  # noqa: BLE001
            message = f"获取音频设备失败: {exc}"
            self._append_log(message)
            if not initial:
                messagebox.showerror("设备错误", message)
            return

        values = [_device_display(index, name) for index, name in self.devices]
        self.mic_combo["values"] = values
        if not values:
            self.mic_device_var.set("")
            self._append_log("未检测到音频设备。")
            return

        current = self.mic_device_var.get()
        if current in values:
            return
        self.mic_device_var.set(values[0])

    def _save_settings(self) -> None:
        payload = {
            "openai_api_key": self.openai_key_var.get().strip(),
            "mic_device": self.mic_device_var.get().strip(),
            "storage_dir": self.storage_dir_var.get().strip(),
            "speaker_mode": self.speaker_mode_var.get().strip(),
            "meeting_language": self.language_var.get().strip(),
        }
        _save_config(payload)
        self._append_log(f"配置已保存到: {CONFIG_PATH}")
        self.status_var.set("配置已保存")

    def _set_running(self, running: bool) -> None:
        self.start_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        self.save_button.configure(state="disabled" if running else "normal")
        self.mic_combo.configure(state="disabled" if running else "readonly")
        self.language_combo.configure(state="disabled" if running else "normal")

    def _start_session(self) -> None:
        key = self.openai_key_var.get().strip()
        mic_value = self.mic_device_var.get().strip()
        storage_dir = self.storage_dir_var.get().strip()
        language_value = self.language_var.get().strip()
        speaker_mode = self.speaker_mode_var.get().strip()
        language = _normalize_language(language_value)

        if not key:
            messagebox.showerror("配置错误", "请填写 OpenAI Key。")
            return
        if not mic_value:
            messagebox.showerror("配置错误", "请选择本地麦克风音轨。")
            return
        if not storage_dir:
            messagebox.showerror("配置错误", "请选择文件保存路径。")
            return
        if speaker_mode not in {"track", "llm"}:
            messagebox.showerror("配置错误", "Speaker Mode 必须是 track 或 llm。")
            return

        try:
            mic_index = _parse_device_index(mic_value)
        except ValueError as exc:
            messagebox.showerror("配置错误", str(exc))
            return

        remote_index = _pick_remote_index(self.devices, mic_index)
        if remote_index == mic_index:
            messagebox.showwarning(
                "提醒",
                "未找到与麦克风不同的远端音轨设备，将使用同一设备。建议检查 BlackHole/Teams Audio 设置。",
            )

        storage_root = Path(storage_dir).expanduser()
        storage_root.mkdir(parents=True, exist_ok=True)

        os.environ["OPENAI_API_KEY"] = key
        os.environ["MEETING_STORAGE_DIR"] = str(storage_root)
        os.environ["MEETING_SPEAKER_MODE"] = speaker_mode
        if language is None:
            os.environ.pop("MEETING_LANGUAGE", None)
        else:
            os.environ["MEETING_LANGUAGE"] = language

        self._save_settings()
        self._append_log(f"选择的麦克风: {mic_value}")
        self._append_log(f"通话语言: {language if language is not None else 'auto'}")
        remote_name = next((name for idx, name in self.devices if idx == remote_index), "Unknown")
        self._append_log(f"自动选择远端音轨: [{remote_index}] {remote_name}")

        config = SessionConfig(
            mic_index=mic_index,
            remote_index=remote_index,
            segment_seconds=8,
            stable_seconds=2.0,
            language=language,
            transcribe_model="whisper-1",
            diarization_model="gpt-4.1-mini",
            speaker_mode=speaker_mode,
            summary_model="gpt-4.1-mini",
            write_diarization=True,
            write_summary=True,
            storage_root=storage_root,
            session_dir=None,
        )

        self.stop_event = threading.Event()
        self.session_thread = threading.Thread(
            target=self._session_worker,
            args=(config, self.stop_event),
            daemon=True,
        )
        self._set_running(True)
        self.status_var.set("录制中")
        self.session_thread.start()

    def _session_worker(self, config: SessionConfig, stop_event: threading.Event) -> None:
        error: Exception | None = None
        session_dir: Path | None = None
        try:
            session_dir = run_session(config=config, stop_event=stop_event, log_func=self._thread_log)
        except Exception as exc:  # noqa: BLE001
            error = exc
        self.root.after(0, lambda: self._on_session_complete(session_dir, error))

    def _on_session_complete(self, session_dir: Path | None, error: Exception | None) -> None:
        self._set_running(False)
        self.stop_event = None
        self.session_thread = None
        if error is not None:
            self.status_var.set("运行失败")
            self._append_log(f"运行失败: {error}")
            messagebox.showerror("运行失败", str(error))
            return
        if session_dir is not None:
            self.status_var.set("已停止")
            self._append_log(f"会话已完成: {session_dir}")
            messagebox.showinfo("完成", f"会议输出目录:\n{session_dir}")
        else:
            self.status_var.set("已停止")
        if self.pending_close:
            self.root.destroy()

    def _stop_session(self) -> None:
        if self.stop_event is None:
            return
        self.status_var.set("停止中")
        self.stop_event.set()
        self._append_log("已发送停止信号，正在收尾...")

    def _handle_close(self) -> None:
        if self.session_thread is not None and self.session_thread.is_alive():
            if not messagebox.askyesno("确认退出", "当前正在录制，是否先停止并退出？"):
                return
            self.pending_close = True
            self._stop_session()
            return
        self.root.destroy()


def main() -> None:
    if TK_IMPORT_ERROR is not None:
        print(
            "Tkinter is not available in this Python environment. "
            "Install a Python build with Tk support, then run meetingbuddy-app again."
        )
        return
    root = tk.Tk()
    MeetingBuddyApp(root)
    root.mainloop()
