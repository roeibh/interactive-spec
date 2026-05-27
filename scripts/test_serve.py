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
        # Reset watcher state for isolation
        with serve._watched_lock:
            serve._watched.clear()
        serve._first_sweep_done = False

        # Use a fresh dir with one file
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "page.html"
            f.write_text("<p>hello</p>")

            broadcasts: list = []
            original_broadcast = serve.broadcast_reload
            serve.broadcast_reload = lambda path: broadcasts.append(path)
            stop_event = threading.Event()
            t = threading.Thread(
                target=serve.file_watcher,
                args=(root,),
                kwargs={"stop_event": stop_event},
                daemon=True,
            )
            try:
                t.start()
                time.sleep(1.0)  # let it complete first sweep
                # Modify the file's mtime by 5s into the future so the change is detectable
                # regardless of FS mtime resolution.
                future = time.time() + 5
                os.utime(f, (future, future))
                time.sleep(1.0)  # let it detect
            finally:
                stop_event.set()
                t.join(timeout=2.0)
                serve.broadcast_reload = original_broadcast

            self.assertFalse(t.is_alive(), "file_watcher should have exited after stop_event")
            self.assertTrue(
                any(p.name == "page.html" for p in broadcasts),
                f"file_watcher should have broadcast a change; got {broadcasts}",
            )

    # ---------- SSE per-client write lock — concurrent broadcast doesn't interleave ----------
    def test_sse_clients_use_per_client_lock(self):
        """
        Iter 1 introduced a per-client write lock so broadcast_reload and SSE keepalives
        can't interleave bytes on the same wfile. This test asserts the data structure
        invariant: every registered SSE client is a (wfile, threading.Lock) tuple, and
        broadcast_reload acquires that lock before writing.

        Regression check: a refactor that drops the lock (or swaps it for a single global
        lock) would change the tuple shape or skip the lock acquisition — and this test
        catches that without needing to drive real concurrent socket traffic.
        """
        # Build a fake client entry manually
        recorded_writes: list = []
        write_lock_acquired = threading.Event()

        class FakeWFile:
            def write(self, data):
                # If the lock isn't held when this is called, the test will FAIL because
                # we wrap the assertion in a Lock.acquire() in the test thread.
                recorded_writes.append(data)
            def flush(self):
                pass

        wfile = FakeWFile()
        client_lock = threading.Lock()

        # Add to _sse_clients and broadcast
        with serve._sse_clients_lock:
            serve._sse_clients.append((wfile, client_lock))
        try:
            # Verify shape: each entry is a 2-tuple where [1] is a Lock-like object
            with serve._sse_clients_lock:
                for entry in serve._sse_clients:
                    self.assertEqual(len(entry), 2, "SSE client entry should be (wfile, lock)")
                    self.assertTrue(
                        hasattr(entry[1], "acquire") and hasattr(entry[1], "release"),
                        "Second element of SSE client entry should be a Lock",
                    )

            # Broadcast should acquire the per-client lock during write. We verify by
            # holding the lock from another thread and confirming broadcast_reload blocks
            # on it (= the write didn't happen until we released).
            from pathlib import Path as P
            client_lock.acquire()
            broadcasts_started = threading.Event()
            broadcast_done = threading.Event()

            def do_broadcast():
                broadcasts_started.set()
                serve.broadcast_reload(P("ignored.html"))
                broadcast_done.set()

            t = threading.Thread(target=do_broadcast, daemon=True)
            t.start()
            broadcasts_started.wait(timeout=1.0)
            # The broadcast should be blocked waiting on client_lock — no writes yet.
            time.sleep(0.1)
            self.assertEqual(
                len(recorded_writes), 0,
                "broadcast_reload should be blocked on client_lock — but it wrote anyway",
            )
            # Release the lock; broadcast can now complete.
            client_lock.release()
            self.assertTrue(broadcast_done.wait(timeout=1.0), "broadcast_reload did not complete")
            self.assertEqual(len(recorded_writes), 1, "exactly one write expected after lock release")
        finally:
            with serve._sse_clients_lock:
                serve._sse_clients[:] = [
                    e for e in serve._sse_clients if e[0] is not wfile
                ]


if __name__ == "__main__":
    unittest.main(verbosity=2)
