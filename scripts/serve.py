#!/usr/bin/env python3
"""
Lightweight server for interactive-spec HTML artifacts.

Capabilities:
  1. Serves the spec directory over HTTP (so HTML opens at http://localhost:8765/foo.html
     instead of file:// — which is what makes the rest possible).
  2. Livereload via SSE: when any .html in the served directory changes on disk, all
     connected browsers receive a `reload` event and refresh themselves.
  3. POST /submit-feedback: receives the feedback JSON the HTML's Submit button sends,
     persists it to ~/.claude/interactive-spec-feedback/<spec-slug>-<timestamp>.json,
     and returns the saved path. The user then types "submitted" in Claude Code and
     the skill picks it up.

Usage:
  python3 serve.py <directory> [port]

Defaults: directory=. , port=8765
"""

import http.server
import json
import os
import socketserver
import sys
import threading
import time
from http import HTTPStatus
from pathlib import Path

FEEDBACK_DIR = Path.home() / ".claude" / "interactive-spec-feedback"
FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
(FEEDBACK_DIR / "processed").mkdir(exist_ok=True)

# Track watched HTML files (path → mtime)
_watched: dict[Path, float] = {}
_watched_lock = threading.Lock()

# SSE clients (each is a wfile we can write keep-alive + reload events to)
_sse_clients: list = []
_sse_clients_lock = threading.Lock()


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        # Quieter log — just one line per request, on stderr
        sys.stderr.write(f"[serve] {self.command} {self.path}\n")

    def do_GET(self):
        if self.path == "/livereload":
            self._serve_sse()
            return
        return super().do_GET()

    def do_POST(self):
        if self.path == "/submit-feedback":
            self._handle_submit()
            return
        self.send_response(HTTPStatus.NOT_FOUND)
        self.end_headers()

    def _handle_submit(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8") if length else "{}"
            payload = json.loads(body)
            session = payload.get("feedback_session", {})
            spec_path = session.get("spec_path", "unknown")
            slug = Path(spec_path).stem or "feedback"
            timestamp = int(time.time())
            out_file = FEEDBACK_DIR / f"{slug}-{timestamp}.json"
            out_file.write_text(json.dumps(payload, indent=2))
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"saved": str(out_file), "slug": slug}).encode())
            sys.stderr.write(f"[serve] feedback saved → {out_file}\n")
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            self.send_response(HTTPStatus.BAD_REQUEST)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(exc)}).encode())

    def _serve_sse(self):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        with _sse_clients_lock:
            _sse_clients.append(self.wfile)
        try:
            # Send initial hello
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            # Keep the connection open — actual reload events are pushed from the watcher thread.
            while True:
                time.sleep(20)
                try:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    break
        finally:
            with _sse_clients_lock:
                if self.wfile in _sse_clients:
                    _sse_clients.remove(self.wfile)


def broadcast_reload(changed_path: Path):
    """Push a reload event to every connected SSE client."""
    payload = f"data: reload {changed_path.name}\n\n".encode()
    with _sse_clients_lock:
        clients = list(_sse_clients)
    for client in clients:
        try:
            client.write(payload)
            client.flush()
        except (BrokenPipeError, ConnectionResetError, ValueError):
            pass


def file_watcher(root: Path):
    """Poll the served directory for .html mtime changes. Push reload events on change."""
    while True:
        time.sleep(0.5)
        try:
            current: dict[Path, float] = {}
            for f in root.rglob("*.html"):
                try:
                    current[f] = f.stat().st_mtime
                except OSError:
                    continue
            with _watched_lock:
                # First sweep: just record
                if not _watched:
                    _watched.update(current)
                    continue
                # Subsequent sweeps: compare
                for path, mtime in current.items():
                    prev = _watched.get(path)
                    if prev is None or mtime != prev:
                        _watched[path] = mtime
                        if prev is not None:
                            broadcast_reload(path)
                # Drop files that no longer exist
                for path in list(_watched.keys()):
                    if path not in current:
                        _watched.pop(path, None)
        except Exception as exc:
            sys.stderr.write(f"[serve] watcher error: {exc}\n")


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
    if not root.is_dir():
        sys.stderr.write(f"Not a directory: {root}\n")
        sys.exit(1)
    os.chdir(root)

    threading.Thread(target=file_watcher, args=(root,), daemon=True).start()

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"interactive-spec server")
        print(f"  serving:  {root}")
        print(f"  url:      http://localhost:{port}/")
        print(f"  feedback: {FEEDBACK_DIR}")
        print(f"  livereload: SSE at /livereload")
        print(f"  submit:   POST /submit-feedback")
        print(f"")
        print(f"Open any *.html in the served dir at http://localhost:{port}/<file>.html")
        print(f"Stop with Ctrl-C.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nshutting down")


if __name__ == "__main__":
    main()
