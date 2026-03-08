from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Callable

from dotenv import load_dotenv

from .audio import FFmpegSegmentRecorder
from .speaker import SpeakerAttributor, attribute_by_track
from .summarizer import generate_summary
from .transcriber import SegmentTranscriber, TranscriptEntry, build_openai_client, sort_entries


@dataclass
class SessionConfig:
    mic_index: int
    remote_index: int
    segment_seconds: int
    stable_seconds: float
    language: str | None
    transcribe_model: str
    diarization_model: str
    speaker_mode: str
    summary_model: str
    write_diarization: bool
    write_summary: bool
    storage_root: Path = Path("sessions")
    session_dir: Path | None = None


def _new_session_dir(root: Path = Path("sessions")) -> Path:
    return root / datetime.now().strftime("%Y%m%d_%H%M%S_meeting")


def _is_segment_stable(path: Path, stable_seconds: float) -> bool:
    now = time.time()
    return now - path.stat().st_mtime >= stable_seconds


def _is_incomplete_audio_error(exc: Exception) -> bool:
    message = str(exc)
    return "Invalid file format" in message


def _append_live_entry(entry: TranscriptEntry, jsonl_path: Path, md_path: Path) -> None:
    with jsonl_path.open("a", encoding="utf-8") as jsonl_file:
        jsonl_file.write(entry.to_json() + "\n")
    with md_path.open("a", encoding="utf-8") as md_file:
        md_file.write(entry.to_markdown_line() + "\n")


def _write_final_transcript(entries: list[TranscriptEntry], md_path: Path) -> None:
    with md_path.open("w", encoding="utf-8") as md_file:
        md_file.write("# 会议转录\n\n")
        for entry in entries:
            md_file.write(entry.to_markdown_line() + "\n")


def _write_final_jsonl(entries: list[TranscriptEntry], jsonl_path: Path) -> None:
    with jsonl_path.open("w", encoding="utf-8") as jsonl_file:
        for entry in entries:
            jsonl_file.write(entry.to_json() + "\n")


def _write_speaker_profiles(profiles: list[dict[str, object]], output_path: Path) -> None:
    payload = {"speakers": profiles}
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_session(
    config: SessionConfig,
    stop_event: Event | None = None,
    log_func: Callable[[str], None] | None = None,
) -> Path:
    def log(message: str) -> None:
        if log_func is not None:
            log_func(message)
        else:
            print(message, flush=True)

    load_dotenv()
    client = build_openai_client()

    session_dir = config.session_dir or _new_session_dir(config.storage_root)
    mic_dir = session_dir / "chunks" / "mic"
    remote_dir = session_dir / "chunks" / "remote"
    transcript_jsonl = session_dir / "transcript.jsonl"
    transcript_md = session_dir / "transcript.md"
    speakers_json = session_dir / "speakers.json"
    summary_md = session_dir / "summary.md"
    session_dir.mkdir(parents=True, exist_ok=True)

    transcript_md.write_text("# 会议转录\n\n", encoding="utf-8")

    mic_recorder = FFmpegSegmentRecorder(
        device_index=config.mic_index,
        output_dir=mic_dir,
        prefix="mic",
        segment_seconds=config.segment_seconds,
    )
    remote_recorder = FFmpegSegmentRecorder(
        device_index=config.remote_index,
        output_dir=remote_dir,
        prefix="remote",
        segment_seconds=config.segment_seconds,
    )
    transcriber = SegmentTranscriber(
        client=client,
        model=config.transcribe_model,
        language=config.language,
    )

    log(f"Session directory: {session_dir}")
    log("Press Ctrl+C to stop recording and generate outputs.")
    mic_recorder.start()
    remote_recorder.start()

    processed: set[Path] = set()
    failed_attempts: dict[Path, int] = {}
    entries: list[TranscriptEntry] = []

    def handle_directory(source_label: str, directory: Path, include_latest: bool = False) -> None:
        segments = sorted(directory.glob("*.wav"))
        if not include_latest:
            # The newest file is usually still being written by ffmpeg.
            segments = segments[:-1]

        for segment in segments:
            if segment in processed:
                continue
            if not _is_segment_stable(segment, config.stable_seconds):
                continue
            if segment.stat().st_size < 512:
                continue
            try:
                entry = transcriber.transcribe(segment, source_label)
                processed.add(segment)
                if entry:
                    entries.append(entry)
                    _append_live_entry(entry, transcript_jsonl, transcript_md)
                    log(f"[{entry.timestamp.strftime('%H:%M:%S')}] {source_label}: {entry.text}")
            except Exception as exc:  # noqa: BLE001
                count = failed_attempts.get(segment, 0) + 1
                failed_attempts[segment] = count
                if _is_incomplete_audio_error(exc) and count < 10:
                    log(f"Transcribe retry for {segment.name} ({count}/10): {exc}")
                    continue
                log(f"Transcribe failed for {segment.name} ({count}/3): {exc}")
                if count >= 3:
                    processed.add(segment)

    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                log("Stop signal received.")
                break
            handle_directory("ME", mic_dir, include_latest=False)
            handle_directory("THEM", remote_dir, include_latest=False)
            time.sleep(1)
    except KeyboardInterrupt:
        log("Stopping recorders...")
    finally:
        mic_recorder.stop()
        remote_recorder.stop()

    # Final drain to pick up last chunks written during shutdown.
    for _ in range(4):
        handle_directory("ME", mic_dir, include_latest=True)
        handle_directory("THEM", remote_dir, include_latest=True)
        time.sleep(1)

    final_entries = sort_entries(entries)
    unique_sources = sorted({entry.source for entry in final_entries})
    if len(unique_sources) == 1 and final_entries:
        log(
            f"Warning: only one source detected in transcript ({unique_sources[0]}). "
            "Check remote audio routing if you expect both sides.",
        )

    if config.write_diarization and final_entries:
        log(f"Running speaker attribution mode: {config.speaker_mode}")
        if config.speaker_mode == "track":
            diarized_entries, profiles = attribute_by_track(final_entries, split_turns=False)
        else:
            attributor = SpeakerAttributor(client=client, model=config.diarization_model)
            diarized_entries, profiles = attributor.attribute(final_entries)
        if diarized_entries:
            final_entries = diarized_entries
            _write_speaker_profiles(profiles, speakers_json)
            log(f"Speaker profiles written: {speakers_json}")
        else:
            log("Diarization returned empty result, keep raw transcript.")

    _write_final_jsonl(final_entries, transcript_jsonl)
    _write_final_transcript(final_entries, transcript_md)
    log(f"Transcript written: {transcript_md}")

    if config.write_summary:
        summary = generate_summary(client=client, model=config.summary_model, entries=final_entries)
        summary_md.write_text(summary + "\n", encoding="utf-8")
        log(f"Summary written: {summary_md}")

    return session_dir
