from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from openai import OpenAI


@dataclass
class TranscriptEntry:
    timestamp: datetime
    source: str
    text: str
    segment_path: str
    turn_index: int = 0
    speaker_id: str | None = None
    role: str | None = None
    speaker_confidence: float | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "timestamp": self.timestamp.isoformat(timespec="seconds"),
                "source": self.source,
                "turn_index": self.turn_index,
                "speaker_id": self.speaker_id,
                "role": self.role,
                "speaker_confidence": self.speaker_confidence,
                "text": self.text,
                "segment_path": self.segment_path,
            },
            ensure_ascii=False,
        )

    def display_speaker(self) -> str:
        label = self.speaker_id or self.source
        if self.role:
            return f"{label} ({self.role})"
        return label

    def to_markdown_line(self) -> str:
        time_label = self.timestamp.strftime("%H:%M:%S")
        return f"- [{time_label}] **{self.display_speaker()}**: {self.text}"


def build_openai_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is missing. Please set it in your environment or .env file.")
    return OpenAI(api_key=api_key)


def parse_segment_timestamp(segment_path: Path) -> datetime:
    match = re.search(r"_(\d{8}_\d{6})\.wav$", segment_path.name)
    if match:
        return datetime.strptime(match.group(1), "%Y%m%d_%H%M%S")
    return datetime.fromtimestamp(segment_path.stat().st_mtime)


class SegmentTranscriber:
    def __init__(self, client: OpenAI, model: str, language: str | None) -> None:
        self.client = client
        self.model = model
        self.language = language

    def transcribe(self, segment_path: Path, source: str) -> TranscriptEntry | None:
        with segment_path.open("rb") as audio_file:
            params: dict[str, object] = {
                "model": self.model,
                "file": audio_file,
                "response_format": "text",
            }
            if self.language:
                params["language"] = self.language
            response = self.client.audio.transcriptions.create(**params)

        if isinstance(response, str):
            text = response.strip()
        else:
            text = str(getattr(response, "text", "")).strip()

        if not text:
            return None

        return TranscriptEntry(
            timestamp=parse_segment_timestamp(segment_path),
            source=source,
            text=text,
            segment_path=str(segment_path),
        )


def sort_entries(entries: list[TranscriptEntry]) -> list[TranscriptEntry]:
    return sorted(
        entries,
        key=lambda entry: (entry.timestamp, entry.segment_path, entry.turn_index, entry.source),
    )
