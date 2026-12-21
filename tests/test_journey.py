import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from reqverify.backends.command import CommandBackend
from reqverify.backends.http import HttpBackend, host_allowed
from reqverify.journey import (
    JourneyError,
    execute_journey,
    interpolate,
    load_journey,
)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence test server
        pass

    def do_GET(self):
        if self.path == "/health":
            body = json.dumps({"status": "ok", "items": [{"id": 1}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")
        else:
            self.send_response(500)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(length).decode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"echo": json.loads(payload)}).encode())


class VariableAndLoaderTest(unittest.TestCase):
    def test_interpolate_and_undefined(self):
        self.assertEqual(interpolate("hi {{name}}", {"name": "bob"}), "hi bob")
        with self.assertRaises(JourneyError):
            interpolate("{{missing}}", {})

    def test_load_journey_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "j.yaml"
            path.write_text("- just a list\n")
            with self.assertRaises(JourneyError):
                load_journey(path)
            with self.assertRaises(JourneyError):
                load_journey(Path(tmp) / "missing.yaml")


class JourneyExecutionTest(unittest.TestCase):
    def _exec(self, journey, workdir, http=None):
        backend = CommandBackend(cwd=workdir)
        return execute_journey(
            journey,
            workdir=workdir,
            command_backend=backend,
            http_backend=http,
            variables={"workdir": str(workdir)},
        )

    def test_run_read_file_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            journey = {
                "variables": {},
                "steps": [
                    {"run": "printf 'hello' > out.txt", "assert_exit": 0, "assert_stdout": {"equals": ""}},
                    {"read_file": "out.txt", "assert_file_contains": "hell"},
                    {"run": "printf 'second'"},
                    {"assert_stdout": "second"},
                    {"assert_exit": 0},
                ],
                "cleanup": [{"run": "printf 'cleaned' > cleaned.txt"}],
            }
            execution = self._exec(journey, workdir)
            self.assertEqual(execution.result, "passed", execution.assertions)
            self.assertTrue((workdir / "cleaned.txt").exists())
            self.assertIn("second", "".join(execution.logs))

    def test_failing_assertions_and_cleanup_still_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            journey = {
                "steps": [
                    {"run": "printf 'actual'; exit 3", "assert_exit": 0, "assert_stdout": "expected"},
                    {"read_file": "missing.txt", "assert_file_contains": "x"},
                ],
                "cleanup": [{"run": "printf 'c' > cleaned.txt"}],
            }
            execution = self._exec(journey, workdir)
            self.assertEqual(execution.result, "failed")
            failed = [a for a in execution.assertions if a["result"] == "failed"]
            self.assertGreaterEqual(len(failed), 3)
            self.assertTrue((workdir / "cleaned.txt").exists())

    def test_step_error_produces_error_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            journey = {"steps": [{"assert_exit": 0}]}
            execution = self._exec(journey, tmp)
            self.assertEqual(execution.result, "error")
            self.assertIn("preceding run", execution.error)

    def test_http_request_step_and_json_path(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            http = HttpBackend(base_url=base)
            with tempfile.TemporaryDirectory() as tmp:
                journey = {
                    "steps": [
                        {
                            "request": {"method": "GET", "url": "/health"},
                            "assert_status": 200,
                            "assert_json_path": [
                                {"path": "status", "equals": "ok"},
                                {"path": "items.0.id", "equals": 1},
                            ],
                        },
                        {"request": {"method": "GET", "url": "/missing"}, "assert_status": 404},
                        {
                            "request": {
                                "method": "POST",
                                "url": base + "/echo",
                                "json": {"a": 1},
                            },
                            "assert_status": 201,
                            "assert_json_path": {"path": "echo.a", "equals": 1},
                        },
                        {
                            "request": {"method": "GET", "url": "/health"},
                            "assert_body_contains": '"status": "ok"',
                        },
                    ]
                }
                execution = self._exec(journey, tmp, http=http)
                self.assertEqual(execution.result, "passed", execution.assertions)
        finally:
            server.shutdown()
            server.server_close()

    def test_external_host_refused_by_default(self):
        self.assertTrue(host_allowed("http://localhost:8000/x"))
        self.assertTrue(host_allowed("http://127.0.0.1/x"))
        self.assertFalse(host_allowed("https://example.com/x"))
        self.assertTrue(host_allowed("https://example.com/x", allow_external=True))
        http = HttpBackend()
        with self.assertRaises(PermissionError):
            http.act({"type": "request", "method": "GET", "url": "https://example.com/"})


if __name__ == "__main__":
    unittest.main()
