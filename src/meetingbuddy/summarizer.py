from __future__ import annotations

from openai import OpenAI

from .transcriber import TranscriptEntry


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


def generate_summary(client: OpenAI, model: str, entries: list[TranscriptEntry]) -> str:
    if not entries:
        return "## 会议总结\n\n本次会议没有可用转录内容。"

    transcript = "\n".join(
        f"[{entry.timestamp.strftime('%H:%M:%S')}] {entry.display_speaker()}: {entry.text}"
        for entry in entries
    )

    response = client.responses.create(
        model=model,
        input=[
            {
                "role": "system",
                "content": (
                    "你是资深会议助手。请基于转录内容生成精炼、可执行的中文会议纪要。"
                    "要求输出 Markdown，并按以下结构输出："
                    "1) 会议主题与结论 2) 关键讨论点 3) 行动项(负责人/截止时间) 4) 风险与待确认问题。"
                ),
            },
            {
                "role": "user",
                "content": transcript,
            },
        ],
    )
    text = _extract_response_text(response)
    if text:
        return text
    return "## 会议总结\n\n总结生成失败：模型未返回可解析文本。"
