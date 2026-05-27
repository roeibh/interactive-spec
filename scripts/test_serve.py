#!/usr/bin/env python3
"""
Smoke tests for serve.py. Uses stdlib unittest + http.client — no new dependencies.

Run with:
    python3 scripts/test_serve.py

Covers:
  - GET / serves directory listing (200)
  - GET /livereload returns SSE headers (text/event-stream)
  - POST /submit-feedback rejects requests with wrong / missing Origin (403)
  - POST /submit-feedback accepts and persists with correct Origin (200)
  - POST /submit-feedback rejects bodies above MAX_BODY_BYTES (413)
  - POST /submit-feedback rejects malformed JSON (400)
  - POST /submit-feedback rejects non-object JSON (400)
  - file_watcher detects mtime changes after the first sweep
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

# Make serve.py importable
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serve  # noqa: E402


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.served = Path(cls.tmpdir.name)
        (cls.served / "hello.html").write_text("<!doctype html><h1>hi</h1>")

        # Override the global FEEDBACK_DIR to a temp location so tests don't pollute
        # the user's real feedback dir.
        cls.feedback_dir = tempfile.TemporaryDirectory()
        serve.FEEDBACK_DIR = Path(cls.feedback_dir.name)
        serve.FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
        (serve.FEEDBACK_DIR / "processed").mkdir(exist_ok=True)

        cls.port = _find_free_port()
        serve._SERVER_PORT = cls.port

        os.chdir(cls.served)
        cls.server = serve.ThreadingHTTPServer(("127.0.0.1", cls.port), serve.Handler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        # Briefly wait for server to be ready
        time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmpdir.cleanup()
        cls.feedback_dir.cleanup()

    # ---------- helpers ----------
    def _conn(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)

    def _post(self, body: str, *, origin: str | None, content_type: str = "application/json"):
        conn = self._conn()
        headers = {"Content-Type": content_type, "Content-Length": str(len(body))}
        if origin is not None:
            headers["Origin"] = origin
        conn.request("POST", "/submit-feedback", body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8")
        conn.close()
        return resp.status, data

    # ---------- GET ----------
    def test_get_root_serves_directory(self):
        conn = self._conn()
        conn.request("GET", "/")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        resp.read()  # drain
        conn.close()

    def test_livereload_returns_sse_headers(self):
        conn = self._conn()
        conn.request("GET", "/livereload")
        resp = conn.getresponse()
        try:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.getheader("Content-Type"), "text/event-stream")
        finally:
            conn.close()

    # ---------- POST /submit-feedback — Origin gate ----------
    def test_submit_missing_origin_rejected(self):
        body = json.dumps({"feedback_session": {"spec_path": "x.md"}})
        status, data = self._post(body, origin=None)
        self.assertEqual(status, 403)
        self.assertIn("Origin not allowed", data)

    def test_submit_evil_origin_rejected(self):
        body = json.dumps({"feedback_session": {"spec_path": "x.md"}})
        status, data = self._post(body, origin="https://evil.example.com")
        self.assertEqual(status, 403)

    def test_submit_text_plain_csrf_rejected(self):
        # The classic CSRF vector: simple cross-origin POST without preflight.
        # Without Origin set to a localhost address, this must be rejected.
        body = json.dumps({"feedback_session": {"spec_path": "x.md"}})
        status, _ = self._post(body, origin="http://attacker.example.com", content_type="text/plain")
        self.assertEqual(status, 403)

    # ---------- POST /submit-feedback — happy paths ----------
    def test_submit_valid_origin_localhost(self):
        body = json.dumps({"feedback_session": {"spec_path": "tests/sample.md"}})
        status, data = self._post(body, origin=f"http://localhost:{self.port}")
        self.assertEqual(status, 200)
        result = json.loads(data)
        self.assertIn("saved", result)
        # File should exist
        saved = Path(result["saved"])
        self.assertTrue(saved.is_file())
        # Slug derived from spec_path stem
        self.assertEqual(result["slug"], "sample")

    def test_submit_valid_origin_127_0_0_1(self):
        body = json.dumps({"feedback_session": {"spec_path": "tests/x.md"}})
        status, _ = self._post(body, origin=f"http://127.0.0.1:{self.port}")
        self.assertEqual(status, 200)

    # ---------- POST /submit-feedback — body cap + malformed input ----------
    def test_submit_body_too_large(self):
        # Just declare a Content-Length above the cap — server should reject before reading.
        # We send a small body but lie about the length.
        conn = self._conn()
        conn.request(
            "POST", "/submit-feedback",
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(serve.MAX_BODY_BYTES + 1),
                "Origin": f"http://localhost:{self.port}",
            },
            body="",  # truncated — server should reject on Content-Length before reading
        )
        resp = conn.getresponse()
        try:
            self.assertEqual(resp.status, 413)
        finally:
            conn.close()

    def test_submit_malformed_json(self):
        status, data = self._post("not json", origin=f"http://localhost:{self.port}")
        self.assertEqual(status, 400)
        self.assertIn("Invalid JSON", data)

    def test_submit_non_object_payload(self):
        status, data = self._post("[1, 2, 3]", origin=f"http://localhost:{self.port}")
        self.assertEqual(status, 400)
        self.assertIn("must be a JSON object", data)

    # ---------- file_watcher — detects mtime changes after first sweep ----------
    def test_file_watcher_detects_mtime_changes(self):
        # Reset watcher state
        with serve._watched_lock:
            serve._watched.clear()
        serve._first_sweep_done = False

        # Use a fresh dir with one file
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "page.html"
            f.write_text("<p>hello</p>")

            broadcasts = []
            original_broadcast = serve.broadcast_reload
            serve.broadcast_reload = lambda path: broadcasts.append(path)
            try:
                # Run watcher in a thread, give it a few cycles, then mutate
                stop = threading.Event()

                def watcher():
                    try:
                        serve.file_watcher(root)
                    except SystemExit:
                        pass

                t = threading.Thread(target=watcher, daemon=True)
                t.start()
                time.sleep(1.0)  # let it complete first sweep
                # Modify the file's mtime by writing again
                os.utime(f, (time.time() + 5, time.time() + 5))
                time.sleep(1.0)  # let it detect
                stop.set()
            finally:
                serve.broadcast_reload = original_broadcast

            self.assertTrue(
                any(p.name == "page.html" for p in broadcasts),
                f"file_watcher should have broadcast a change; got {broadcasts}",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
