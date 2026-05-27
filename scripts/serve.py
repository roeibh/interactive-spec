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

from __future__ import annotations

import http.server
import json
import os
import socketserver
import sys
import threading
import time
from http import HTTPStatus
from pathlib import Path
from typing import Any, IO

FEEDBACK_DIR = Path.home() / ".claude" / "interactive-spec-feedback"

# 1 MiB is plenty for a JSON feedback bundle. Larger is a misuse / DoS attempt.
MAX_BODY_BYTES = 1 * 1024 * 1024

# Track watched HTML files (path → mtime). Guarded by _watched_lock.
_watched: dict[Path, float] = {}
_watched_lock = threading.Lock()
_first_sweep_done = False  # so an empty served dir at startup doesn't suppress reloads forever

# SSE clients. Each entry is (wfile, lock) so concurrent broadcasts and keepalives
# never interleave bytes on the same socket. Guarded by _sse_clients_lock.
_sse_clients: list[tuple[IO[bytes], threading.Lock]] = []
_sse_clients_lock = threading.Lock()

# Port the server is listening on — set in main(), read by allowed_origins().
_SERVER_PORT: int = 0


def _allowed_origins() -> set[str]:
    """Origins permitted to call /submit-feedback. Anything else is rejected as CSRF."""
    return {
        f"http://localhost:{_SERVER_PORT}",
        f"http://127.0.0.1:{_SERVER_PORT}",
    }


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress default 3-line logs that drown SSE keepalive output.
        sys.stderr.write(f"[serve] {self.command} {self.path}\n")

    def _cors_headers(self) -> None:
        # Static reflection of the current request's Origin if allowed; otherwise no CORS.
        # This is consistent across success and error paths so cross-origin clients see
        # the same shape regardless of outcome.
        origin = self.headers.get("Origin", "")
        if origin in _allowed_origins():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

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
        self._cors_headers()
        self.end_headers()

    # ------------------------------------------------------------------
    # /submit-feedback
    # ------------------------------------------------------------------
    def _handle_submit(self) -> None:
        # CSRF gate: only accept requests whose Origin is the localhost address we bound to.
        # Without this, any tab the dev opens in any browser can POST text/plain JSON to
        # 127.0.0.1:<port> and write attacker-shaped feedback that Claude later consumes.
        origin = self.headers.get("Origin", "")
        if origin not in _allowed_origins():
            self._send_error_json(HTTPStatus.FORBIDDEN, "Origin not allowed; must be same-origin")
            return

        # Require Content-Length. Without it we'd silently accept a no-body request and
        # write a feedback file with slug="feedback" / spec_path="unknown", which is
        # confusing on disk and useful only to attackers / fuzzers.
        cl_raw = self.headers.get("Content-Length")
        if cl_raw is None:
            self._send_error_json(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
            return
        try:
            length = int(cl_raw)
        except ValueError:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid Content-Length header")
            return
        if length <= 0:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Empty body not allowed")
            return
        if length > MAX_BODY_BYTES:
            self._send_error_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                f"Body too large ({length} bytes; max {MAX_BODY_BYTES}).",
            )
            return

        # Read + parse JSON.
        try:
            body = self.rfile.read(length).decode("utf-8")
        except (ConnectionError, UnicodeDecodeError) as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, f"Could not read body: {exc.__class__.__name__}")
            return

        try:
            payload: Any = json.loads(body)
        except json.JSONDecodeError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, f"Invalid JSON: {exc.msg} at line {exc.lineno}")
            return

        if not isinstance(payload, dict):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Payload must be a JSON object")
            return

        raw_session = payload.get("feedback_session")
        session = raw_session if isinstance(raw_session, dict) else {}
        spec_path = str(session.get("spec_path", "unknown"))
        slug = Path(spec_path).stem or "feedback"
        timestamp = int(time.time())
        out_file = FEEDBACK_DIR / f"{slug}-{timestamp}.json"

        # Persist. I/O errors get 500 (server problem), not 400 (client problem).
        try:
            out_file.write_text(json.dumps(payload, indent=2))
        except OSError:
            # Don't echo the OSError verbatim — paths and errno strings leak filesystem info.
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "Failed to persist feedback file")
            return

        # Success.
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(json.dumps({"saved": str(out_file), "slug": slug}).encode())
        sys.stderr.write(f"[serve] feedback saved → {out_file}\n")

    def _send_error_json(self, status: HTTPStatus, message: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(json.dumps({"error": message}).encode())

    # ------------------------------------------------------------------
    # /livereload (SSE)
    # ------------------------------------------------------------------
    def _serve_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self._cors_headers()
        self.end_headers()

        # Per-client write lock — ensures broadcast_reload and keepalive never
        # interleave bytes on the same wfile.
        client_lock = threading.Lock()
        entry = (self.wfile, client_lock)
        with _sse_clients_lock:
            _sse_clients.append(entry)

        try:
            with client_lock:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
            # Keep the connection open — actual reload events are pushed from the watcher thread.
            while True:
                time.sleep(20)
                try:
                    with client_lock:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    break
        finally:
            with _sse_clients_lock:
                if entry in _sse_clients:
                    _sse_clients.remove(entry)


def broadcast_reload(changed_path: Path) -> None:
    """Push a reload event to every connected SSE client."""
    payload = f"data: reload {changed_path.name}\n\n".encode()
    with _sse_clients_lock:
        clients = list(_sse_clients)
    for wfile, client_lock in clients:
        try:
            with client_lock:
                wfile.write(payload)
                wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ValueError):
            pass


def file_watcher(root: Path, stop_event: threading.Event | None = None) -> None:
    """Poll the served directory for .html mtime changes. Push reload events on change.

    If ``stop_event`` is provided, the loop exits cleanly when it's set — used by tests
    to avoid daemon-thread leakage past the test boundary. In production main() runs
    the watcher with no stop_event (loops until the process exits).
    """
    global _first_sweep_done
    consecutive_errors = 0
    while True:
        if stop_event is not None and stop_event.is_set():
            return
        time.sleep(0.5)
        try:
            current: dict[Path, float] = {}
            for f in root.rglob("*.html"):
                try:
                    current[f] = f.stat().st_mtime
                except OSError:
                    continue
            with _watched_lock:
                if not _first_sweep_done:
                    _watched.update(current)
                    _first_sweep_done = True
                    continue
                # Subsequent sweeps: compare and broadcast on changes.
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
            consecutive_errors = 0
        except (OSError, ValueError) as exc:
            # Transient FS errors are recoverable. Anything else (programming bugs:
            # AttributeError, TypeError, etc.) propagates — but since the thread is a
            # daemon, it dies silently from main()'s POV. Bail after 10 consecutive
            # errors with a FATAL log so the user has a signal that livereload stopped.
            consecutive_errors += 1
            sys.stderr.write(f"[serve] watcher error ({consecutive_errors}): {exc}\n")
            if consecutive_errors >= 10:
                sys.stderr.write(
                    "[serve] FATAL: watcher giving up after 10 consecutive errors — "
                    "livereload is now dead for this server session\n"
                )
                return


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    global _SERVER_PORT
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
    if not root.is_dir():
        sys.stderr.write(f"Not a directory: {root}\n")
        sys.exit(1)
    os.chdir(root)

    # Filesystem side effects belong in main(), not at import time.
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    (FEEDBACK_DIR / "processed").mkdir(exist_ok=True)

    _SERVER_PORT = port

    threading.Thread(target=file_watcher, args=(root,), daemon=True).start()

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"interactive-spec server")
        print(f"  serving:  {root}")
        print(f"  url:      http://localhost:{port}/")
        print(f"  feedback: {FEEDBACK_DIR}")
        print(f"  livereload: SSE at /livereload")
        print(f"  submit:   POST /submit-feedback  (Origin-gated)")
        print(f"")
        print(f"Open any *.html in the served dir at http://localhost:{port}/<file>.html")
        print(f"Stop with Ctrl-C.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nshutting down")


if __name__ == "__main__":
    main()
