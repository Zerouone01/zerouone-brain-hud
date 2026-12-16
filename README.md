# ZEROUONE Brain HUD — Real-Time Multi-Agent Telemetry

> **60 fps real-time observability HUD visualizing active AI agent transcripts (`transcript.jsonl`), 11 specialized domain agents, and live OS background daemons via Server-Sent Events (SSE).**

Built with a zero-dependency Python SSE backend, a dark studio Web UI, and a native macOS Swift wrapper (`build_app.sh`) — usable both as a desktop telemetry monitor and as an OBS Browser Source (`http://127.0.0.1:8795/`).

### Key Features
- **Live SSE Telemetry Stream (`hud_server.py`):** Tails active AI session logs in real time and parses tool calls, subagent handoffs, latency, and active daemon states (`launchd`)
- **60 fps Visual Dashboard (`static/`):** `LIVE`, `REPLAY`, and `SHOWCASE` modes, plus `9:16` vertical framing, `SFX` toggle, and clean HUD mode (`H`)
- **Native macOS App Wrapper (`Sources/` + `build_app.sh`):** One-click `.app` launcher with automatic backend lifecycle management

### Quick Start
```bash
python3 hud_server.py
# Open http://127.0.0.1:8795/ in your browser
# Optional (macOS): ./build_app.sh to build native .app bundle
```
