from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

from .audio import list_audio_devices
from .pipeline import SessionConfig, run_session


def _build_parser(default_language: str, default_storage_dir: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meetingbuddy",
        description="Record mic and remote audio on macOS, then transcribe and summarize.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list-devices", help="List avfoundation audio devices via ffmpeg.")

    run_parser = subparsers.add_parser("run", help="Start a meeting recording session.")
    run_parser.add_argument("--mic-index", type=int, required=True, help="Audio device index for your microphone.")
    run_parser.add_argument(
        "--remote-index",
        type=int,
        required=True,
        help="Audio device index for remote/loopback audio (for example BlackHole).",
    )
    run_parser.add_argument(
        "--segment-seconds",
        type=int,
        default=8,
        help="Segment length in seconds for each WAV chunk (default: 8).",
    )
    run_parser.add_argument(
        "--stable-seconds",
        type=float,
        default=1.5,
        help="Delay before processing a chunk to avoid reading unfinished files (default: 1.5).",
    )
    run_parser.add_argument(
        "--language",
        default=default_language,
        help="ISO language hint for transcription (default from MEETING_LANGUAGE in .env). Use empty string to disable.",
    )
    run_parser.add_argument(
        "--transcribe-model",
        default="whisper-1",
        help="OpenAI transcription model (default: whisper-1).",
    )
    run_parser.add_argument(
        "--summary-model",
        default="gpt-4.1-mini",
        help="OpenAI model for meeting summary (default: gpt-4.1-mini).",
    )
    run_parser.add_argument(
        "--diarization-model",
        default="gpt-4.1-mini",
        help="OpenAI model for speaker diarization and role attribution (default: gpt-4.1-mini).",
    )
    run_parser.add_argument(
        "--speaker-mode",
        choices=["track", "llm"],
        default=os.getenv("MEETING_SPEAKER_MODE", "track"),
        help="Speaker attribution mode: track (recommended) or llm (default from MEETING_SPEAKER_MODE).",
    )
    run_parser.add_argument(
        "--storage-dir",
        type=Path,
        default=default_storage_dir,
        help="Root directory for meeting folders (default from MEETING_STORAGE_DIR in .env).",
    )
    run_parser.add_argument(
        "--session-dir",
        type=Path,
        default=None,
        help="Exact output directory for current session. If set, overrides --storage-dir.",
    )
    run_parser.add_argument(
        "--no-diarization",
        action="store_true",
        help="Skip speaker diarization/role attribution and keep raw track labels.",
    )
    run_parser.add_argument(
        "--no-summary",
        action="store_true",
        help="Skip summary generation and only export transcript.",
    )

    return parser


def _default_storage_dir() -> Path:
    value = os.getenv("MEETING_STORAGE_DIR", "sessions").strip()
    if not value:
        return Path("sessions")
    return Path(value).expanduser()


def _default_language() -> str:
    return os.getenv("MEETING_LANGUAGE", "zh")


def main() -> None:
    load_dotenv()
    parser = _build_parser(
        default_language=_default_language(),
        default_storage_dir=_default_storage_dir(),
    )
    args = parser.parse_args()

    if args.command == "list-devices":
        devices = list_audio_devices()
        if not devices:
            print("No avfoundation audio devices found.")
            return
        for index, name in devices:
            print(f"[{index}] {name}")
        return

    language = args.language.strip() if args.language else None
    if language == "":
        language = None

    config = SessionConfig(
        mic_index=args.mic_index,
        remote_index=args.remote_index,
        segment_seconds=args.segment_seconds,
        stable_seconds=args.stable_seconds,
        language=language,
        transcribe_model=args.transcribe_model,
        diarization_model=args.diarization_model,
        speaker_mode=args.speaker_mode,
        summary_model=args.summary_model,
        write_diarization=not args.no_diarization,
        write_summary=not args.no_summary,
        storage_root=args.storage_dir,
        session_dir=args.session_dir,
    )
    run_session(config)


if __name__ == "__main__":
    main()
