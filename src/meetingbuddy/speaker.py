from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from itertools import groupby
from typing import Any

from openai import OpenAI

from .transcriber import TranscriptEntry, sort_entries

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？?!；;])\s*")
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[，,])\s*")
_KNOWN_NOISE_PATTERNS = (
    "由 Amara.org 社群提供的字幕",
    "字幕由 amara.org",
)
_TRACK_SPEAKER_MAP: dict[str, tuple[str, str]] = {
    "ME": ("LOCAL", "本地麦克风"),
    "THEM": ("REMOTE", "远端音轨"),
}


def _extract_response_text(response: object) -> str:
    output_text = getattr(response, "output_text", None)
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    parts: list[str] = []
    for item in getattr(response, "output", []):
        if getattr(item, "type", "") != "message":
            continue
        for content in getattr(item, "content", []):
            text = getattr(content, "text", None)
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return "\n".join(parts).strip()


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", cleaned)
        cleaned = re.sub(r"\n```$", "", cleaned)
    return cleaned.strip()


def _to_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        converted = float(value)
    except (TypeError, ValueError):
        return None
    if converted < 0:
        return 0.0
    if converted > 1:
        return 1.0
    return converted


def _to_str(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _iter_chunks(items: list[dict[str, Any]], chunk_size: int) -> list[list[dict[str, Any]]]:
    chunks: list[list[dict[str, Any]]] = []
    for start in range(0, len(items), chunk_size):
        chunks.append(items[start : start + chunk_size])
    return chunks


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_noise_text(text: str) -> bool:
    normalized = _normalize_text(text).lower()
    if not normalized:
        return True
    for pattern in _KNOWN_NOISE_PATTERNS:
        if pattern.lower() in normalized:
            return True
    return False


def _split_text_into_turns(text: str) -> list[str]:
    normalized = _normalize_text(text)
    if not normalized:
        return []

    sentence_parts = [part.strip() for part in _SENTENCE_SPLIT_RE.split(normalized) if part.strip()]
    if len(sentence_parts) <= 1 and len(normalized) > 28 and ("," in normalized or "，" in normalized):
        clause_parts = [part.strip() for part in _CLAUSE_SPLIT_RE.split(normalized) if part.strip()]
        if len(clause_parts) >= 2:
            sentence_parts = clause_parts

    merged: list[str] = []
    for part in sentence_parts:
        if len(part) <= 1 and merged:
            merged[-1] = f"{merged[-1]}{part}"
        else:
            merged.append(part)
    return merged if merged else [normalized]


def _expand_entries(entries: list[TranscriptEntry]) -> list[TranscriptEntry]:
    expanded: list[TranscriptEntry] = []
    for entry in entries:
        if _is_noise_text(entry.text):
            continue
        parts = _split_text_into_turns(entry.text)
        if len(parts) <= 1:
            expanded.append(replace(entry, text=parts[0] if parts else entry.text, turn_index=0))
            continue
        for idx, part in enumerate(parts):
            expanded.append(replace(entry, text=part, turn_index=idx))
    return expanded


def _next_speaker_id(existing_ids: set[str]) -> str:
    max_num = 0
    for speaker_id in existing_ids:
        match = re.match(r"^S(\d+)$", speaker_id)
        if not match:
            continue
        max_num = max(max_num, int(match.group(1)))
    return f"S{max_num + 1 if max_num > 0 else 1}"


def _is_question_like(text: str) -> bool:
    lowered = text.lower()
    return ("?" in text) or ("？" in text) or lowered.endswith("吗")


def _apply_question_answer_fallback(entries: list[TranscriptEntry]) -> None:
    existing_ids = {entry.speaker_id for entry in entries if entry.speaker_id}
    if len(existing_ids) > 1:
        return

    primary_id = sorted(existing_ids)[0] if existing_ids else "S1"
    secondary_id = _next_speaker_id({primary_id})

    changed = False
    key_fn = lambda item: (item.segment_path, item.source)
    for _, group_iter in groupby(entries, key=key_fn):
        group = list(group_iter)
        if len(group) < 2:
            continue
        for idx in range(len(group) - 1):
            current = group[idx]
            nxt = group[idx + 1]
            if not _is_question_like(current.text):
                continue
            current.speaker_id = primary_id
            current.role = current.role or "待识别"
            current.speaker_confidence = 0.35
            nxt.speaker_id = secondary_id
            nxt.role = nxt.role or "待识别"
            nxt.speaker_confidence = 0.35
            changed = True

    if not changed:
        return

    for entry in entries:
        if entry.speaker_id is None:
            entry.speaker_id = primary_id
            entry.role = entry.role or "待识别"


def _build_profiles(entries: list[TranscriptEntry]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for entry in entries:
        speaker_id = entry.speaker_id or entry.source
        profile = grouped.get(speaker_id)
        if profile is None:
            profile = {
                "speaker_id": speaker_id,
                "role": entry.role or "待识别",
                "turn_count": 0,
                "source_hints": [],
            }
            grouped[speaker_id] = profile

        profile["turn_count"] += 1
        if entry.role and profile["role"] == "待识别":
            profile["role"] = entry.role
        if entry.source not in profile["source_hints"]:
            profile["source_hints"].append(entry.source)

    return sorted(grouped.values(), key=lambda item: str(item["speaker_id"]))


def attribute_by_track(entries: list[TranscriptEntry], split_turns: bool = False) -> tuple[list[TranscriptEntry], list[dict[str, Any]]]:
    if not entries:
        return [], []

    ordered_entries = sort_entries(entries)
    working_entries = _expand_entries(ordered_entries) if split_turns else [replace(entry) for entry in ordered_entries]

    attributed: list[TranscriptEntry] = []
    for entry in working_entries:
        if _is_noise_text(entry.text):
            continue
        speaker_id, role = _TRACK_SPEAKER_MAP.get(entry.source, (entry.source, "待识别"))
        entry.speaker_id = speaker_id
        entry.role = role
        entry.speaker_confidence = 1.0
        attributed.append(entry)

    return attributed, _build_profiles(attributed)


class SpeakerAttributor:
    def __init__(self, client: OpenAI, model: str, chunk_size: int = 120) -> None:
        self.client = client
        self.model = model
        self.chunk_size = chunk_size

    def attribute(self, entries: list[TranscriptEntry]) -> tuple[list[TranscriptEntry], list[dict[str, Any]]]:
        if not entries:
            return [], []

        ordered_entries = _expand_entries(sort_entries(entries))
        if not ordered_entries:
            return [], []

        records = [
            {
                "index": idx,
                "timestamp": entry.timestamp.isoformat(timespec="seconds"),
                "track_hint": entry.source,
                "text": entry.text,
            }
            for idx, entry in enumerate(ordered_entries)
        ]

        assignments: dict[int, tuple[str, str | None, float | None]] = {}
        known_speakers: dict[str, str] = {}

        for chunk in _iter_chunks(records, self.chunk_size):
            result = self._attribute_chunk(chunk, known_speakers)
            if not result:
                continue

            for speaker in result.get("speakers", []):
                speaker_id = _to_str(speaker.get("speaker_id"))
                role = _to_str(speaker.get("role"))
                if speaker_id:
                    known_speakers[speaker_id] = role or "待识别"

            for turn in result.get("turns", []):
                try:
                    index = int(turn.get("index"))
                except (TypeError, ValueError):
                    continue
                if index < 0 or index >= len(ordered_entries):
                    continue

                speaker_id = _to_str(turn.get("speaker_id"))
                if not speaker_id:
                    continue

                role = _to_str(turn.get("role"))
                if role == "":
                    role = known_speakers.get(speaker_id, "待识别")
                assignments[index] = (speaker_id, role, _to_float(turn.get("confidence")))
                if speaker_id not in known_speakers:
                    known_speakers[speaker_id] = role or "待识别"

        defaults = self._build_default_speakers(ordered_entries, assignments)
        for idx, entry in enumerate(ordered_entries):
            assigned = assignments.get(idx)
            if assigned:
                speaker_id, role, confidence = assigned
                entry.speaker_id = speaker_id
                entry.role = role or known_speakers.get(speaker_id, "待识别")
                entry.speaker_confidence = confidence
            else:
                speaker_id = defaults[entry.source]
                entry.speaker_id = speaker_id
                entry.role = known_speakers.get(speaker_id, "待识别")
                entry.speaker_confidence = None

        _apply_question_answer_fallback(ordered_entries)
        profiles = _build_profiles(ordered_entries)
        return ordered_entries, profiles

    def _attribute_chunk(
        self,
        chunk: list[dict[str, Any]],
        known_speakers: dict[str, str],
    ) -> dict[str, Any] | None:
        response = self.client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "system",
                    "content": (
                        "你是会议说话人归因器。"
                        "请基于每条文本，为其分配稳定的 speaker_id，并识别角色。"
                        "严格输出 JSON，不要输出 Markdown 或其他解释。"
                        "规则："
                        "1) speaker_id 使用 S1/S2/S3...；尽量复用已知 speaker_id。"
                        "2) role 用简短中文词（如 主持人/产品/研发/客户/销售/待识别）。"
                        "3) turns 必须覆盖本次输入的每一个 index，且每个 index 只出现一次。"
                        "4) track_hint 仅作为弱线索，不要机械地把同一 track 固定成一个 speaker。"
                        "5) 无法判断时，role 填 待识别，confidence 填 0.3~0.5。"
                        "6) 对于问答句，请优先考虑不同 speaker；不要把明显的一问一答归到同一 speaker。"
                        "JSON schema: "
                        '{"speakers":[{"speaker_id":"S1","role":"主持人"}],'
                        '"turns":[{"index":0,"speaker_id":"S1","role":"主持人","confidence":0.86}]}'
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "known_speakers": [
                                {"speaker_id": speaker_id, "role": role}
                                for speaker_id, role in sorted(known_speakers.items())
                            ],
                            "turns": chunk,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        )
        text = _extract_response_text(response)
        if not text:
            return None
        cleaned = _strip_code_fences(text)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict):
            return None
        if not isinstance(parsed.get("speakers", []), list):
            parsed["speakers"] = []
        if not isinstance(parsed.get("turns", []), list):
            parsed["turns"] = []
        return parsed

    def _build_default_speakers(
        self,
        entries: list[TranscriptEntry],
        assignments: dict[int, tuple[str, str | None, float | None]],
    ) -> dict[str, str]:
        used_ids = {assignment[0] for assignment in assignments.values() if assignment[0]}
        numeric_ids = []
        for speaker_id in used_ids:
            match = re.match(r"^S(\d+)$", speaker_id)
            if match:
                numeric_ids.append(int(match.group(1)))
        next_num = (max(numeric_ids) + 1) if numeric_ids else 1

        source_votes: dict[str, Counter[str]] = {}
        for index, assignment in assignments.items():
            source = entries[index].source
            speaker_id = assignment[0]
            if not speaker_id:
                continue
            source_votes.setdefault(source, Counter())[speaker_id] += 1

        defaults: dict[str, str] = {}
        for entry in entries:
            if entry.source in defaults:
                continue
            voted = source_votes.get(entry.source)
            if voted:
                speaker_id = voted.most_common(1)[0][0]
            else:
                speaker_id = f"S{next_num}"
                next_num += 1
            defaults[entry.source] = speaker_id
        return defaults
