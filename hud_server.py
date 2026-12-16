#!/usr/bin/env python3
"""Real-time SSE telemetry server for ZEROUONE Brain HUD (127.0.0.1:8795).

Tails the most recently active local Antigravity `transcript.jsonl` strictly READ-ONLY
and monitors live EasyLife / DJ processes on macOS.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HOST = "127.0.0.1"
DEFAULT_PORT = 8795
ROOT_DIR = (Path.home() / "Автоматизация/agent-hud")
STATIC_INDEX = ROOT_DIR / "static/index.html"
BRAIN_DIR = Path.home() / ".gemini/antigravity/brain"

_SECRET_RE = re.compile(
    r"(?i)(sk-[a-z0-9_-]{12,}|bearer\s+[a-z0-9._-]{12,}|(?:api[_-]?key|token|password|secret)\s*[=:]\s*['\"]?[^\s'\"]{6,})"
)

AGENT_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("avto", ("автоматизатор", "launchd", "cron", "crm_orders", "serato-cues", "serato-prep", "dj-copilot", "agent-hud", "vinted")),
    ("design", ("дизайнер", "emil-design-eng", "generative_ui", "index.html", "brief/", "swift", "main.swift", "css")),
    ("montazh", ("монтажер", "hyperframes", "remotion", "ffmpeg", "ghost-editor", "reels", "mp4")),
    ("motion", ("моушн-режиссер", "motion-design", "gsap", "webgl", "canvas", "hud")),
    ("copy", ("копирайтер", "humanizer", "brand-voice", "пост")),
    ("market", ("маркетолог", "ecc-marketing", "оффер", "воронка")),
    ("sales", ("продажник", "аутрич", "заявк", "crm")),
    ("research", ("ресерчер", "last30days", "search_web", "youtube", "психолог")),
    ("script", ("сценарист", "сценарий")),
    ("tech", ("техспец", "mcp", "rea", "bot", "telegram", "nginx", "ssl")),
    ("assist", ("ассистент", "_сессии", "claude.md", "задачи", "сесси")),
]

AUDIO_HINTS = ("serato", "demucs", "beatgrid", "dj-copilot", "serato-cues", "ffmpeg", "lufs", "logic", "fl studio", "mp3", "m4a", "camelot", "master.sqlite")


def _clean_text(text: str, max_len: int = 84) -> str:
    s = _SECRET_RE.sub("[REDACTED]", text or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[: max_len - 1] + "…" if len(s) > max_len else s


def _strip_quotes(val: Any) -> str:
    s = str(val or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        try:
            return json.loads(s)
        except Exception:
            return s[1:-1]
    return s


def _detect_agent(haystack: str) -> str | None:
    low = haystack.lower()
    for aid, kws in AGENT_KEYWORDS:
        if any(k in low for k in kws):
            return aid
    return None


def _iso_to_hhmmss(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%H:%M:%S")
    except Exception:
        return datetime.now().strftime("%H:%M:%S")


def _parse_int(val: Any) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


def parse_transcript_line(raw: str, conv_id: str) -> list[dict[str, Any]]:
    try:
        obj = json.loads(raw)
    except ValueError:
        return []

    ev_type = obj.get("type", "")
    step = _parse_int(obj.get("step_index", 0))
    ts_iso = str(obj.get("created_at") or datetime.now(timezone.utc).isoformat())
    hhmmss = _iso_to_hhmmss(ts_iso)
    in_tok = _parse_int(obj.get("input_tokens"))
    out_tok = _parse_int(obj.get("output_tokens"))
    cache_tok = _parse_int(obj.get("cache_read_tokens"))
    events: list[dict[str, Any]] = []

    if ev_type == "USER_INPUT":
        content = str(obj.get("content", ""))
        m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.S)
        req = _clean_text(m.group(1) if m else content, 76)
        if req:
            events.append({
                "id": f"{conv_id}:{step}:u",
                "step": step,
                "ts": hhmmss,
                "kind": "user",
                "from": "user",
                "to": "core",
                "organ": "user",
                "agent": _detect_agent(req),
                "label": f"USER → {req}",
                "detail": "Запрос принят ядром",
                "tokens": 0,
                "intensity": 1.0,
            })
        return events

    if ev_type == "PLANNER_RESPONSE":
        tool_calls = obj.get("tool_calls") or []
        content = str(obj.get("content", ""))
        tok_total = in_tok + out_tok

        if not tool_calls:
            snippet = _clean_text(re.sub(r"[#*`>]", "", content), 78)
            events.append({
                "id": f"{conv_id}:{step}:think",
                "step": step,
                "ts": hhmmss,
                "kind": "reply",
                "from": "core",
                "to": "user",
                "organ": "core",
                "agent": _detect_agent(content[:300]),
                "label": snippet or "Синтез ответа",
                "detail": f"+{out_tok:,} tok" if out_tok else "Ответ готов",
                "tokens": tok_total,
                "intensity": 0.92,
            })
            return events

        for idx, tc in enumerate(tool_calls):
            name = str(tc.get("name", "tool"))
            args = tc.get("args") or {}
            blob = f"{name} {json.dumps(args, ensure_ascii=False)[:400]}"
            agent = _detect_agent(blob)

            if name == "update_focus":
                focus = _clean_text(_strip_quotes(args.get("focus", "")), 68)
                events.append({
                    "id": f"{conv_id}:{step}:f{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "focus",
                    "from": "core",
                    "to": "core",
                    "organ": "core",
                    "agent": agent,
                    "label": focus or "Обновление фокуса",
                    "detail": "FOCUS",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.55,
                })
                continue

            if name in ("update_steps", "ask_question"):
                events.append({
                    "id": f"{conv_id}:{step}:p{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "plan",
                    "from": "core",
                    "to": "user" if name == "ask_question" else "agents",
                    "organ": "user" if name == "ask_question" else "agents",
                    "agent": agent or "assist",
                    "label": "Уточнение у пользователя" if name == "ask_question" else "Обновление плана шагов",
                    "detail": name,
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.6,
                })
                continue

            if name == "run_command":
                summary = _strip_quotes(args.get("toolSummary", ""))
                cmd = _strip_quotes(args.get("CommandLine", ""))
                is_audio = any(h in f"{summary} {cmd}".lower() for h in AUDIO_HINTS)
                organ = "audio" if is_audio else "shell"
                lbl = _clean_text(summary or cmd.splitlines()[0] if cmd else "Terminal command", 74)
                events.append({
                    "id": f"{conv_id}:{step}:c{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "tool",
                    "from": "core",
                    "to": organ,
                    "organ": organ,
                    "agent": agent,
                    "label": f"EXEC · {lbl}",
                    "detail": "AUDIO/DSP" if is_audio else "SHELL",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.95,
                })
            elif name in ("read_file", "write_file", "edit_file"):
                path_s = _strip_quotes(args.get("Path", ""))
                fname = Path(path_s).name if path_s else "file"
                is_audio = any(h in path_s.lower() for h in AUDIO_HINTS)
                organ = "audio" if is_audio and name != "read_file" else "files"
                verb = {"read_file": "READ", "write_file": "WRITE", "edit_file": "PATCH"}[name]
                events.append({
                    "id": f"{conv_id}:{step}:io{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "tool",
                    "from": "core",
                    "to": organ,
                    "organ": organ,
                    "agent": agent,
                    "label": f"{verb} · {fname}",
                    "detail": path_s.split("/")[-2] if "/" in path_s else "FS",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.8 if name != "read_file" else 0.65,
                })
            elif name == "search_web":
                q = _clean_text(_strip_quotes(args.get("query", "")), 70)
                events.append({
                    "id": f"{conv_id}:{step}:w{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "tool",
                    "from": "core",
                    "to": "web",
                    "organ": "web",
                    "agent": agent or "research",
                    "label": f"WEB · {q}",
                    "detail": "SEARCH",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.85,
                })
            elif name == "call_mcp_tool":
                srv = _strip_quotes(args.get("ServerName", "mcp"))
                tool = _strip_quotes(args.get("ToolName", "call"))
                events.append({
                    "id": f"{conv_id}:{step}:m{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "tool",
                    "from": "core",
                    "to": "mcp",
                    "organ": "mcp",
                    "agent": agent or "tech",
                    "label": f"MCP [{srv}] · {tool}",
                    "detail": "MCP",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.9,
                })
            elif name in ("invoke_subagent", "send_message"):
                role = _strip_quotes(args.get("Role") or args.get("TypeName") or "Subagent")
                events.append({
                    "id": f"{conv_id}:{step}:s{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "tool",
                    "from": "core",
                    "to": "agents",
                    "organ": "agents",
                    "agent": agent or "assist",
                    "label": f"AGENT · {_clean_text(role, 56)}",
                    "detail": "DELEGATE",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.95,
                })
            else:
                events.append({
                    "id": f"{conv_id}:{step}:o{idx}",
                    "step": step,
                    "ts": hhmmss,
                    "kind": "tool",
                    "from": "core",
                    "to": "shell",
                    "organ": "shell",
                    "agent": agent,
                    "label": f"TOOL · {name}",
                    "detail": "OP",
                    "tokens": tok_total if idx == 0 else 0,
                    "intensity": 0.7,
                })
        return events

    if ev_type == "GENERIC":
        content = str(obj.get("content", ""))
        ok = "exited with code 0" in content or "OK" in content[:120] or "Created file" in content or "Made " in content or "Applied " in content
        err = "exited with code 1" in content or "error:" in content.lower()[:200]
        if ok or err:
            events.append({
                "id": f"{conv_id}:{step}:res",
                "step": step,
                "ts": hhmmss,
                "kind": "error" if err else "result",
                "from": "shell",
                "to": "core",
                "organ": "daemons" if err else "core",
                "agent": None,
                "label": "Сигнал ошибки — автокоррекция" if err else "Результат подтверждён → ядро",
                "detail": "ERR" if err else "OK",
                "tokens": 0,
                "intensity": 0.78 if err else 0.48,
            })
        return events

    return []


def probe_system_telemetry() -> dict[str, Any]:
    """Read lightweight macOS process status + CPU load for EasyLife & DJ daemons."""
    daemons = {
        "serato": False,
        "copilot": False,
        "crm": False,
        "vinted": False,
        "gpu_ai": False,
    }
    cpu_pct = 0.0
    try:
        out = subprocess.check_output(["ps", "-Ao", "pcpu=,command="], text=True, stderr=subprocess.DEVNULL)
        total_cpu = 0.0
        for line in out.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) < 2:
                continue
            try:
                c = float(parts[0])
            except ValueError:
                c = 0.0
            total_cpu += c
            cmd = parts[1]
            low = cmd.lower()
            if "serato dj pro.app" in low:
                daemons["serato"] = True
            elif "zerouone copilot" in low or "copilot_server.py" in low:
                daemons["copilot"] = True
            elif "crm_orders.py" in low:
                daemons["crm"] = True
            elif "vinted_pl" in low:
                daemons["vinted"] = True
            elif any(k in low for k in ("demucs", "serato_prep", "ffmpeg", "mlx_whisper", "remotion")):
                daemons["gpu_ai"] = True
        cores = os.cpu_count() or 12
        cpu_pct = round(min(100.0, total_cpu / cores), 1)
    except Exception:
        pass
    return {"daemons": daemons, "cpu_pct": cpu_pct, "ts": time.time()}


class TelemetryHub:
    """Watches the hottest Antigravity `transcript.jsonl` and broadcasts SSE frames."""

    def __init__(self, parent_pid: int | None = None) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._clients: list[queue.Queue[str]] = []
        self._parent_pid = parent_pid
        self.active_conv: str = ""
        self.active_path: Path | None = None
        self._file_pos: int = 0
        self.recent_events: list[dict[str, Any]] = []
        self.replay_events: list[dict[str, Any]] = []
        self.current_focus: str = "NEURAL LINK ACTIVE"
        self.total_steps: int = 0
        self.total_tokens: int = 0
        self.total_tools: int = 0
        self.sys_state: dict[str, Any] = probe_system_telemetry()
        self._last_sys_poll: float = time.time()
        self._last_glob_scan: float = time.time()

        self._attach_latest_transcript(initial=True)
        threading.Thread(target=self._watch_loop, name="hud-watcher", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _find_hottest_transcript(self) -> tuple[str, Path] | None:
        if not BRAIN_DIR.is_dir():
            return None
        best: tuple[float, str, Path] | None = None
        for tp in BRAIN_DIR.glob("*/.system_generated/logs/transcript.jsonl"):
            try:
                mt = tp.stat().st_mtime
            except OSError:
                continue
            conv_id = tp.parents[2].name
            if best is None or mt > best[0]:
                best = (mt, conv_id, tp)
        return (best[1], best[2]) if best else None

    def _attach_latest_transcript(self, initial: bool = False) -> None:
        found = self._find_hottest_transcript()
        if not found:
            return
        conv_id, tp = found
        if tp == self.active_path and not initial:
            return
        raw_bytes = tp.read_bytes()
        lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
        parsed_all: list[dict[str, Any]] = []
        tot_tokens = 0
        tot_tools = 0
        last_focus = "NEURAL LINK ACTIVE"
        for line in lines:
            try:
                obj = json.loads(line)
                tot_tokens += _parse_int(obj.get("input_tokens")) + _parse_int(obj.get("output_tokens"))
                if obj.get("tool_calls"):
                    tot_tools += len(obj["tool_calls"])
            except ValueError:
                pass
            evs = parse_transcript_line(line, conv_id)
            for ev in evs:
                if ev["kind"] == "focus":
                    last_focus = ev["label"]
                parsed_all.append(ev)

        rich_replay = [e for e in parsed_all if e["kind"] in ("user", "tool", "reply", "focus", "plan")][-90:]
        with self._lock:
            self.active_conv = conv_id
            self.active_path = tp
            self._file_pos = len(raw_bytes)
            self.total_steps = len(lines)
            self.total_tokens = tot_tokens
            self.total_tools = tot_tools
            self.current_focus = last_focus
            self.recent_events = parsed_all[-28:]
            self.replay_events = rich_replay

    def _broadcast(self, event_name: str, payload: dict[str, Any]) -> None:
        msg = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._lock:
            dead = []
            for q in self._clients:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._clients.remove(q)

    def _poll_tail(self) -> None:
        now = time.time()
        if self.active_path is None or (now - self._last_glob_scan >= 5.0):
            self._last_glob_scan = now
            found = self._find_hottest_transcript()
            if not found:
                return
            conv_id, tp = found
        else:
            conv_id, tp = self.active_conv, self.active_path
        if tp != self.active_path:
            self._attach_latest_transcript(initial=False)
            self._broadcast("bootstrap", self.bootstrap_payload())
            return
        try:
            sz = tp.stat().st_size
        except OSError:
            return
        if sz < self._file_pos:
            self._attach_latest_transcript(initial=True)
            return
        if sz == self._file_pos:
            return
        with tp.open("rb") as fh:
            fh.seek(self._file_pos)
            chunk = fh.read(sz - self._file_pos)
            self._file_pos = fh.tell()

        last_organ = "shell"
        for line in chunk.decode("utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                tok_delta = _parse_int(obj.get("input_tokens")) + _parse_int(obj.get("output_tokens"))
                tool_delta = len(obj.get("tool_calls") or [])
            except ValueError:
                tok_delta = tool_delta = 0
            evs = parse_transcript_line(line, conv_id)
            with self._lock:
                self.total_steps += 1
                self.total_tokens += tok_delta
                self.total_tools += tool_delta
            for ev in evs:
                if ev["kind"] == "tool":
                    last_organ = ev["organ"]
                elif ev["kind"] in ("result", "error"):
                    ev["from"] = last_organ
                if ev["kind"] == "focus":
                    with self._lock:
                        self.current_focus = ev["label"]
                with self._lock:
                    self.recent_events.append(ev)
                    self.recent_events = self.recent_events[-36:]
                    if ev["kind"] in ("user", "tool", "reply", "focus", "plan"):
                        self.replay_events.append(ev)
                        self.replay_events = self.replay_events[-90:]
                    ev["stats"] = {
                        "steps": self.total_steps,
                        "tools": self.total_tools,
                        "tokens": self.total_tokens,
                        "focus": self.current_focus,
                    }
                self._broadcast("pulse", ev)

    def _parent_alive(self) -> bool:
        if not self._parent_pid:
            return True
        try:
            os.kill(self._parent_pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def _watch_loop(self) -> None:
        last_ping = time.time()
        while not self._stop.is_set():
            if not self._parent_alive():
                self._stop.set()
                os.kill(os.getpid(), signal.SIGTERM)
                return
            with self._lock:
                has_clients = bool(self._clients)
            if not has_clients:
                if self._stop.wait(1.0):
                    break
                continue
            try:
                self._poll_tail()
            except Exception:
                pass
            now = time.time()
            if now - self._last_sys_poll >= 6.0:
                self._last_sys_poll = now
                self.sys_state = probe_system_telemetry()
                self._broadcast("sys", self.sys_state)
            if now - last_ping >= 15.0:
                last_ping = now
                self._broadcast("ping", {"t": int(now)})
            if self._stop.wait(0.4):
                break

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=120)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def bootstrap_payload(self) -> dict[str, Any]:
        with self._lock:
            return {
                "conv_id": self.active_conv[:8],
                "focus": self.current_focus,
                "steps": self.total_steps,
                "tools": self.total_tools,
                "tokens": self.total_tokens,
                "sys": self.sys_state,
                "recent": self.recent_events[-12:],
                "replay": self.replay_events,
            }


def make_handler(hub: TelemetryHub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path in ("/", "/index.html"):
                html = STATIC_INDEX.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)
                return

            if self.path.startswith("/api/bootstrap"):
                body = json.dumps(hub.bootstrap_payload(), ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

            if self.path.startswith("/events"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = hub.subscribe()
                try:
                    init_msg = f"event: bootstrap\ndata: {json.dumps(hub.bootstrap_payload(), ensure_ascii=False)}\n\n"
                    self.wfile.write(init_msg.encode("utf-8"))
                    self.wfile.flush()
                    while not hub._stop.is_set():
                        try:
                            msg = q.get(timeout=5.0)
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            continue
                        self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    hub.unsubscribe(q)
                return

            self.send_response(404)
            self.end_headers()

    return Handler


def main() -> int:
    ap = argparse.ArgumentParser(description="ZEROUONE Brain HUD SSE telemetry server.")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--parent-pid", type=int, default=None)
    args = ap.parse_args()

    hub = TelemetryHub(parent_pid=args.parent_pid)
    server = ThreadingHTTPServer((HOST, args.port), make_handler(hub))
    server.daemon_threads = True

    def _shutdown(_sig: int, _frame: Any) -> None:
        hub.stop()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    print(f"ZEROUONE Brain HUD live at http://{HOST}:{args.port}", flush=True)
    try:
        server.serve_forever()
    finally:
        hub.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
