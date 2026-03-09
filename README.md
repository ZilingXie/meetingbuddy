# MeetingBuddy

MeetingBuddy records your local microphone and remote meeting audio on macOS, transcribes both streams, attributes speakers, and generates a meeting summary.

## Features
- Dual-track capture: local mic (`ME`) and remote/loopback audio (`THEM`)
- Near real-time transcription (chunk-based)
- Speaker attribution modes:
  - `track` (recommended): hard split by local vs remote track
  - `llm`: text-based speaker attribution
- Auto summary generation in Markdown
- Session artifacts: raw chunks, transcript, speakers, summary
- Desktop GUI app with:
  - saved OpenAI key
  - mic track selection
  - call language selection (`auto`, `zh`, `en`, ...)
  - output folder selection
  - speaker mode selection
  - start/stop controls

## Requirements
- macOS
- `ffmpeg` (required)
- Python 3.10+
- Tk-enabled Python for GUI packaging (for Homebrew Python 3.14: `python-tk@3.14`)
- OpenAI API key
- Optional but recommended: BlackHole for remote audio loopback

## Build A Standalone macOS App

Run these commands after cloning:

```bash
git clone <YOUR_REPO_URL>
cd meetingbuddy

# Ensure ffmpeg is installed
command -v ffmpeg >/dev/null || brew install ffmpeg

# Ensure Tk is available for packaging (Homebrew Python 3.14)
brew install python-tk@3.14

# Build app bundle + zip
./scripts/build_mac_app.sh

# Launch the app
open release/MeetingBuddy.app
```

Build outputs:
- `release/MeetingBuddy.app`
- `release/MeetingBuddy.zip`

## Verify ffmpeg

```bash
ffmpeg -version
```

If this fails:

```bash
brew install ffmpeg
```

If the app still cannot find ffmpeg, set:

```bash
export FFMPEG_BIN=/opt/homebrew/bin/ffmpeg
```

## Runtime Configuration

Create a `.env` file in the project root:

```dotenv
OPENAI_API_KEY=your_openai_api_key
MEETING_LANGUAGE=zh
MEETING_STORAGE_DIR=/absolute/path/to/meetings
MEETING_SPEAKER_MODE=track
```

Notes:
- `OPENAI_API_KEY`: required
- `MEETING_LANGUAGE`: transcription hint (`zh`, `en`, etc.)
- `MEETING_STORAGE_DIR`: output root
- `MEETING_SPEAKER_MODE`: `track` or `llm`

Each run creates a folder like:
- `YYYYMMDD_HHMMSS_meeting`

## Run From Source (Optional)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e .
meetingbuddy-app
```

CLI mode:

```bash
meetingbuddy list-devices
meetingbuddy run --mic-index 0 --remote-index 1 --speaker-mode track
```

## Remote Audio Setup (BlackHole)
1. Install BlackHole (for example, `BlackHole 2ch`).
2. Open Audio MIDI Setup and create a Multi-Output Device (speakers/headphones + BlackHole).
3. Set your meeting app speaker output to that Multi-Output Device.
4. Keep your microphone as your real mic device.

## Output Structure

Under `MEETING_STORAGE_DIR/YYYYMMDD_HHMMSS_meeting/`:
- `chunks/mic/*.wav`
- `chunks/remote/*.wav`
- `transcript.jsonl`
- `transcript.md`
- `speakers.json`
- `summary.md`

## Troubleshooting
- `ffmpeg is not installed or not in PATH`:
  - install: `brew install ffmpeg`
  - verify: `ffmpeg -version`
  - fallback: set `FFMPEG_BIN=/opt/homebrew/bin/ffmpeg`
- Only one speaker appears:
  - check `transcript.jsonl` `source` field
  - if all entries are `ME`, remote audio routing is not working
- No remote voice captured:
  - verify meeting app output device and BlackHole routing

## Compliance
Recording/transcription may require explicit consent depending on your laws and company policy. Ensure compliance before using this tool.
