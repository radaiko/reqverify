import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from reqverify.backends import make_backend
from reqverify.backends.base import BackendUnavailable
from reqverify.backends.local_adb import LocalAdbBackend
from reqverify.backends.local_simctl import LocalSimctlBackend
from reqverify.backends.mcp_http import McpHttpBackend


class LocalToolchainAbsenceTest(unittest.TestCase):
    def test_simctl_missing_tool_is_clear(self):
        with self.assertRaises(BackendUnavailable) as ctx:
            LocalSimctlBackend(tool="definitely-not-installed-simctl")
        self.assertIn("not found", str(ctx.exception))
        self.assertIn("Xcode", str(ctx.exception))

    def test_adb_missing_tool_is_clear(self):
        with self.assertRaises(BackendUnavailable) as ctx:
            LocalAdbBackend(tool="definitely-not-installed-adb")
        self.assertIn("not found", str(ctx.exception))
        self.assertIn("Android SDK", str(ctx.exception))

    def test_make_backend_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(BackendUnavailable):
                make_backend("nope", {}, Path(tmp))


class _McpHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []
    seen_headers: list[dict] = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        type(self).requests.append(payload)
        type(self).seen_headers.append(dict(self.headers))
        tool = payload["params"]["name"]
        if tool == "tap":
            result = {"ok": True, "tree": {"visible_texts": ["tapped"]}}
        elif tool == "screenshot":
            result = {"screenshot": "/tmp/fake.png"}
        else:
            result = {"echo": payload["params"]["arguments"]}
        body = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


class McpHttpBackendTest(unittest.TestCase):
    def test_missing_url_env_is_clear(self):
        old = os.environ.pop("REQVERIFY_MCP_URL", None)
        try:
            with self.assertRaises(BackendUnavailable) as ctx:
                McpHttpBackend()
            self.assertIn("REQVERIFY_MCP_URL", str(ctx.exception))
        finally:
            if old is not None:
                os.environ["REQVERIFY_MCP_URL"] = old

    def test_call_tool_with_bearer_and_actions(self):
        _McpHandler.requests = []
        _McpHandler.seen_headers = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), _McpHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/mcp"
            backend = McpHttpBackend(url=url, token="test-bearer-token")
            result = backend.act({"type": "tap", "text": "Add"})
            self.assertTrue(result["result"]["ok"])
            self.assertIn("tapped", json.dumps(backend.observe()["tree"]))
            shot = backend.act({"type": "screenshot", "path": "/tmp/x.png"})
            self.assertEqual(shot["screenshot"], "/tmp/fake.png")
            self.assertEqual(_McpHandler.requests[0]["method"], "tools/call")
            self.assertEqual(_McpHandler.requests[0]["params"]["name"], "tap")
            self.assertEqual(_McpHandler.seen_headers[0].get("Authorization"), "Bearer test-bearer-token")
        finally:
            server.shutdown()
            server.server_close()

    def test_env_vars_configure_endpoint(self):
        _McpHandler.requests = []
        _McpHandler.seen_headers = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), _McpHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        old_url = os.environ.get("REQVERIFY_MCP_URL")
        old_tok = os.environ.get("REQVERIFY_MCP_TOKEN")
        os.environ["REQVERIFY_MCP_URL"] = f"http://127.0.0.1:{server.server_address[1]}/mcp"
        os.environ["REQVERIFY_MCP_TOKEN"] = "env-token"
        try:
            backend = McpHttpBackend()
            backend.call_tool("ping", {"x": 1})
            self.assertEqual(_McpHandler.seen_headers[0].get("Authorization"), "Bearer env-token")
        finally:
            if old_url is None:
                os.environ.pop("REQVERIFY_MCP_URL", None)
            else:
                os.environ["REQVERIFY_MCP_URL"] = old_url
            if old_tok is None:
                os.environ.pop("REQVERIFY_MCP_TOKEN", None)
            else:
                os.environ["REQVERIFY_MCP_TOKEN"] = old_tok
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
