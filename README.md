# MeetingBuddy (macOS MVP)

在 macOS 会议中，分别采集你的麦克风音轨和对端音轨，进行分段转录，并在结束后输出会议总结。

## 功能
- 双音轨采集：`ME`(麦克风) + `THEM`(对端/系统回采)
- 近实时转录：按 8 秒（默认）音频片段转录并打印到终端
- 说话人区分：默认按音轨硬区分 `LOCAL`(本地麦克风) / `REMOTE`(远端音轨)；也可切换 LLM 模式
- 会后总结：自动生成 Markdown 会议纪要
- 全量产物留存：原始 chunks、`transcript.jsonl`、`transcript.md`、`speakers.json`、`summary.md`

## 环境要求
- macOS
- `ffmpeg`（用于设备枚举与分段录音）
- Python 3.10+
- OpenAI API Key（环境变量 `OPENAI_API_KEY`）
- 建议安装 `BlackHole` 用于采集对端音频

## 安装
```bash
cd /Users/xieziling/Desktop/personal_proj/meetingbuddy
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e .
```

## `.env` 配置
项目根目录已提供 `.env`，包含以下字段：

```dotenv
OPENAI_API_KEY=your_openai_api_key
MEETING_LANGUAGE=zh
MEETING_STORAGE_DIR=/Users/xieziling/Desktop/personal_proj/meetingbuddy/meetings
```

- `OPENAI_API_KEY`: OpenAI API Key
- `MEETING_LANGUAGE`: 转录语言提示（如 `zh`、`en`）
- `MEETING_STORAGE_DIR`: 会议文件存储根目录

每次开始转录后，会在 `MEETING_STORAGE_DIR` 下自动创建：
- `YYYYMMDD_HHMMSS_meeting`

## 配置音频路由（采集对端声音）
1. 安装 BlackHole（常见为 `BlackHole 2ch`）。
2. 打开“音频 MIDI 设置”，创建一个多输出设备（耳机/扬声器 + BlackHole）。
3. 在会议软件中，把“扬声器输出”设置为这个多输出设备。
4. 你的麦克风保持原设备。
5. 运行下述命令查看设备索引：

```bash
meetingbuddy list-devices
```

你通常会看到类似：
- 内置麦克风（给 `--mic-index`）
- BlackHole 2ch（给 `--remote-index`）

## 运行
```bash
export OPENAI_API_KEY="你的key"
meetingbuddy run \
  --mic-index 0 \
  --remote-index 2 \
  --speaker-mode track \
  --diarization-model gpt-4.1-mini
```

按 `Ctrl+C` 停止，会自动完成最后片段处理并生成输出。
如果只想保留原始 `ME/THEM` 标签，可加 `--no-diarization`。
命令行参数会覆盖 `.env` 默认值，例如可用 `--language` 或 `--storage-dir` 临时覆盖。

`--speaker-mode` 说明：
- `track`（默认，推荐）：按音轨硬区分，不会跨轨误判
- `llm`：让模型按文本内容细分说话人，可能更细但不稳定

## 输出目录
默认在 `MEETING_STORAGE_DIR/YYYYMMDD_HHMMSS_meeting/` 下：
- `chunks/mic/*.wav`
- `chunks/remote/*.wav`
- `transcript.jsonl`（带 `speaker_id/role/confidence`）
- `transcript.md`（最终说话人标签版）
- `speakers.json`（说话人画像：角色、turn 数量、来源轨道提示）
- `summary.md`

## 常见问题
- `ffmpeg is not installed`: 先安装 ffmpeg 并确保在 PATH。
- 对端没声音：检查会议软件输出是否真的走到多输出设备；确认 BlackHole 索引传对。
- 转录失败：检查 `OPENAI_API_KEY`、网络、模型名是否可用。
- 分离不准：这是文本级归因，远端多人共用一个回采通道时精度会下降；可尝试缩短 `--segment-seconds` 或使用更强模型。
- 只有一个说话人：检查 `transcript.jsonl` 的 `source` 字段；如果全是 `ME`，说明远端音轨没有成功采集到有效语音。

## 合规提醒
请确保会议录音和转录符合你所在地区与组织的法律/合规要求，并在必要时获得参会者明确同意。
