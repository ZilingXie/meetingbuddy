from __future__ import annotations

import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class FFmpegSegmentRecorder:
    device_index: int
    output_dir: Path
    prefix: str
    segment_seconds: int
    process: subprocess.Popen[str] | None = None

    def start(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_pattern = self.output_dir / f"{self.prefix}_%Y%m%d_%H%M%S.wav"
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "avfoundation",
            "-i",
            f":{self.device_index}",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "segment",
            "-segment_time",
            str(self.segment_seconds),
            "-reset_timestamps",
            "1",
            "-strftime",
            "1",
            str(output_pattern),
        ]
        try:
            self.process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("ffmpeg is not installed or not in PATH.") from exc

    def stop(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.process = None


def list_audio_devices() -> list[tuple[int, str]]:
    command = ["ffmpeg", "-f", "avfoundation", "-list_devices", "true", "-i", ""]
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg is not installed or not in PATH.") from exc

    output = "\n".join([result.stdout, result.stderr])
    devices: list[tuple[int, str]] = []
    in_audio_section = False

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if "AVFoundation audio devices" in line:
            in_audio_section = True
            continue
        if "AVFoundation video devices" in line:
            in_audio_section = False
            continue
        if not in_audio_section:
            continue

        match = re.search(r"\[(\d+)\]\s+(.+)$", line)
        if match:
            devices.append((int(match.group(1)), match.group(2).strip()))

    return devices
