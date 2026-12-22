import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from reqverify.backends.base import BackendUnavailable
from reqverify.backends.device_gateway import DeviceGatewayBackend
from reqverify.drivers.maestro_gateway import MaestroGatewayDriver, _flow_outcome

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class GatewayHandler(BaseHTTPRequestHandler):
    calls: list[tuple[str, dict]] = []
    flow_ok = True
    install_present = True
    ios_style_list = False
    flow_script: list[dict] = []
    package = "dev.radaiko.gourmetclient.cmp"

    def log_message(self, format, *args):  # quiet
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        method = body.get("method")
        params = body.get("params", {})
        if method == "initialize":
            payload = {"jsonrpc": "2.0", "id": body.get("id"), "result": {"protocolVersion": "2025-06-18"}}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Mcp-Session-Id", "sess-1")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())
            return
        if method.startswith("notifications/"):
            self.send_response(202)
            self.end_headers()
            return
        assert method == "tools/call", method
        name = params.get("name")
        args = params.get("arguments", {})
        GatewayHandler.calls.append((name, args))
        result: dict = {"content": []}
        if name == "acquire":
            result["structuredContent"] = {"serial": "node:dev1", "node": "node", "platform": "ios", "kind": "simulator"}
        elif name == "app":
            if args.get("action") == "list":
                if GatewayHandler.ios_style_list:
                    apps = [{"bundle_id": "com.apple.Maps"}]
                    if GatewayHandler.install_present:
                        apps.append({"bundle_id": GatewayHandler.package})
                    result["content"] = [{"type": "text", "text": json.dumps({"device": "x", "apps": apps})}]
                else:
                    apps = "Chrome (com.android.chrome)"
                    if GatewayHandler.install_present:
                        apps += f", SnackPilot ({GatewayHandler.package})"
                    result["structuredContent"] = {"text": f"Found these apps on device: {apps}"}
            else:
                result["structuredContent"] = {"ok": True, "installed": True}
        elif name == "look" and args.get("what") == "screenshot":
            result["content"] = [{"type": "image", "data": base64.b64encode(PNG).decode(), "mimeType": "image/png"}]
            result["structuredContent"] = {"device": "dev1", "format": "png"}
        elif name == "flow":
            ok = GatewayHandler.flow_ok
            payload = {
                "ok": ok,
                "exit_code": 0 if ok else 1,
                "summary": {"steps_total": 1, "steps_failed": 0 if ok else 1, "failing_steps": [] if ok else ["flow"]},
                "output_tail": "[Passed] flow" if ok else '[Failed] flow (Assertion is false: "X" is visible)',
            }
            if GatewayHandler.flow_script:
                payload = GatewayHandler.flow_script.pop(0)
            result["structuredContent"] = payload
            result["content"] = [{"type": "text", "text": json.dumps(payload)}]
        else:
            result["structuredContent"] = {"ok": True}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"jsonrpc": "2.0", "id": body.get("id"), "result": result}).encode())


class GatewayTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), GatewayHandler)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/mcp"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        for var in ("REQVERIFY_GATEWAY_BUILD_ID", "REQVERIFY_GATEWAY_SERIAL", "REQVERIFY_GATEWAY_URL", "REQVERIFY_GATEWAY_TOKEN"):
            os.environ.pop(var, None)
        GatewayHandler.calls = []
        GatewayHandler.flow_ok = True
        GatewayHandler.install_present = True
        GatewayHandler.ios_style_list = False
        GatewayHandler.flow_script = []


class DeviceGatewayBackendTest(GatewayTestCase):
    def test_acquire_install_screenshot_act_and_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = DeviceGatewayBackend(
                platform="ios", kind="simulator", build_id="node:b1", url=self.url, artifact_dir=Path(tmp)
            )
            self.assertEqual(backend.serial, "node:dev1")
            names = [c[0] for c in GatewayHandler.calls]
            self.assertEqual(names[:2], ["acquire", "app"])
            self.assertEqual(GatewayHandler.calls[1][1]["build_id"], "node:b1")
            shot = Path(tmp) / "s.png"
            self.assertTrue(backend.screenshot(shot))
            self.assertEqual(shot.read_bytes(), PNG)
            backend.act({"type": "tap", "x": 10, "y": 20})
            self.assertEqual(GatewayHandler.calls[-1], ("act", {"serial": "node:dev1", "actions": [{"type": "tap", "x": 10, "y": 20}]}))
            backend.close()
            self.assertEqual(GatewayHandler.calls[-1], ("release", {"serial": "node:dev1"}))
            self.assertEqual(self.thread.is_alive(), True)

    def test_given_serial_skips_acquire_and_release(self):
        backend = DeviceGatewayBackend(serial="node:dev2", url=self.url)
        backend.close()
        names = [c[0] for c in GatewayHandler.calls]
        self.assertNotIn("acquire", names)
        self.assertNotIn("release", names)


class FlowOutcomeTest(unittest.TestCase):
    def test_ok_true_is_passed(self):
        result, assertions, parsed = _flow_outcome({"structuredContent": {"ok": True, "summary": {}}})
        self.assertEqual(result, "passed")
        self.assertEqual(parsed["ok"], True)

    def test_ok_false_is_failed_with_output_tail(self):
        raw = {"structuredContent": {"ok": False, "summary": {"failing_steps": ["flow"]}, "output_tail": "[Failed] flow"}}
        result, assertions, _ = _flow_outcome(raw)
        self.assertEqual(result, "failed")
        self.assertIn("[Failed] flow", assertions[0]["detail"])

    def test_text_block_only_is_parsed(self):
        raw = {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}
        result, _, parsed = _flow_outcome(raw)
        self.assertEqual(result, "passed")
        self.assertEqual(parsed, {"ok": True})

    def test_unrecognised_result_is_error(self):
        result, assertions, _ = _flow_outcome({"structuredContent": {"weird": 1}})
        self.assertEqual(result, "error")
        self.assertEqual(assertions[-1]["result"], "error")


class MaestroGatewayDriverTest(GatewayTestCase):
    FLOW = (
        "# @req REQ-ORD-1\n"
        "# @req REQ-ORD-2\n"
        "appId: com.example.orders\n"
        "---\n"
        "- launchApp\n"
        '- assertVisible: "Welcome"\n'
    )

    def _run(self, root: Path, flow_ok: bool = True):
        GatewayHandler.flow_ok = flow_ok
        flow = root / "verification" / "journeys" / "flow.yaml"
        flow.parent.mkdir(parents=True, exist_ok=True)
        flow.write_text(self.FLOW, encoding="utf-8")
        run_dir = root / "run"
        result = MaestroGatewayDriver().execute(
            "verification/journeys/flow.yaml",
            root=root,
            platform="ios-sim",
            config={
                "surface": "simulator",
                "driver": "maestro-gateway",
                "layer": "simulator",
                "options": {"platform": "ios", "url": self.url},
            },
            variables={},
            run_dir=run_dir,
            workdir=run_dir / "work",
        )
        return result, run_dir

    def test_passing_flow_produces_record_artifacts_and_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, run_dir = self._run(Path(tmp))
            self.assertEqual(result.result, "passed", result.assertions)
            self.assertEqual(result.requirement_ids, ["REQ-ORD-1", "REQ-ORD-2"])
            kinds = {a["kind"] for a in result.artifacts}
            self.assertEqual(kinds, {"screenshot_before", "screenshot_after", "flow_output"})
            for artifact in result.artifacts:
                self.assertTrue((run_dir / artifact["path"]).exists(), artifact)
            self.assertEqual(result.device_id, "node:dev1")
            self.assertEqual(result.host, "node")
            self.assertEqual(result.os_version, "ios-simulator")
            flow_calls = [c for c in GatewayHandler.calls if c[0] == "flow"]
            self.assertEqual(len(flow_calls), 1)
            self.assertIn("@req REQ-ORD-1", flow_calls[0][1]["yaml"])
            # Lease released after the run.
            self.assertEqual(GatewayHandler.calls[-1][0], "release")

    def test_failing_flow_is_failed_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, _ = self._run(Path(tmp), flow_ok=False)
            self.assertEqual(result.result, "failed")
            self.assertIn("Assertion is false", result.assertions[0]["detail"])

    def test_gateway_failure_is_error_with_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow = Path(tmp) / "verification" / "journeys" / "flow.yaml"
            flow.parent.mkdir(parents=True, exist_ok=True)
            flow.write_text(self.FLOW, encoding="utf-8")
            result = MaestroGatewayDriver().execute(
                "verification/journeys/flow.yaml",
                root=Path(tmp),
                platform="ios-sim",
                config={"surface": "simulator", "driver": "maestro-gateway", "options": {"platform": "ios", "url": "http://127.0.0.1:1/mcp"}},
                variables={},
                run_dir=Path(tmp) / "run",
                workdir=Path(tmp) / "run" / "work",
            )
            self.assertEqual(result.result, "error")
            self.assertTrue(result.error)
            self.assertEqual(result.assertions[-1]["name"], "gateway")


class AndroidHardeningTest(GatewayTestCase):
    def test_install_noop_is_detected_and_lease_released(self):
        GatewayHandler.install_present = False
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(BackendUnavailable) as ctx:
                DeviceGatewayBackend(
                    platform="android",
                    build_id="android-vm:b1",
                    bundle_id=GatewayHandler.package,
                    url=self.url,
                    artifact_dir=Path(tmp),
                )
            self.assertIn("did not take effect", str(ctx.exception))
            self.assertIn(GatewayHandler.package, str(ctx.exception))
            self.assertEqual(GatewayHandler.calls[-1][0], "release")

    def test_install_verified_true_when_package_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = DeviceGatewayBackend(
                platform="android",
                build_id="android-vm:b1",
                bundle_id=GatewayHandler.package,
                url=self.url,
                artifact_dir=Path(tmp),
            )
            self.assertTrue(backend.install_verified)
            names = [c[0] for c in GatewayHandler.calls]
            self.assertIn("acquire", names)
            app_calls = [c[1].get("action") for c in GatewayHandler.calls if c[0] == "app"]
            self.assertEqual(app_calls, ["install", "list"])
            backend.close()

    def test_install_verified_with_ios_style_app_list_content(self):
        GatewayHandler.ios_style_list = True
        with tempfile.TemporaryDirectory() as tmp:
            backend = DeviceGatewayBackend(
                platform="ios",
                build_id="mac:b1",
                bundle_id=GatewayHandler.package,
                url=self.url,
                artifact_dir=Path(tmp),
            )
            self.assertTrue(backend.install_verified)
            backend.close()

    def test_startup_timeout_is_an_environment_error_not_a_product_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            GatewayHandler.flow_script = [
                {
                    "ok": False,
                    "exit_code": 1,
                    "summary": {"failing_steps": ["flow"]},
                    "output_tail": "Maestro Android driver did not start up in time",
                }
            ]
            flow = Path(tmp) / "verification" / "journeys" / "flow.yaml"
            flow.parent.mkdir(parents=True, exist_ok=True)
            flow.write_text(MaestroGatewayDriverTest.FLOW, encoding="utf-8")
            result = MaestroGatewayDriver().execute(
                "verification/journeys/flow.yaml",
                root=Path(tmp),
                platform="android-emu",
                config={
                    "surface": "emulator",
                    "driver": "maestro-gateway",
                    "layer": "emulator",
                    "options": {"platform": "android", "url": self.url, "retries": 0},
                },
                variables={},
                run_dir=Path(tmp) / "run",
                workdir=Path(tmp) / "run" / "work",
            )
            self.assertEqual(result.result, "error")
            self.assertEqual(result.assertions[-1]["name"], "environment")
            self.assertIn("did not start up in time", result.assertions[-1]["detail"])

    def test_startup_timeout_is_retried_then_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            GatewayHandler.flow_script = [
                {
                    "ok": False,
                    "exit_code": 1,
                    "summary": {"failing_steps": ["flow"]},
                    "output_tail": "Maestro Android driver did not start up in time",
                },
                {"ok": True, "exit_code": 0, "summary": {"steps_total": 1, "steps_failed": 0}, "output_tail": "[Passed] flow"},
            ]
            flow = Path(tmp) / "verification" / "journeys" / "flow.yaml"
            flow.parent.mkdir(parents=True, exist_ok=True)
            flow.write_text(MaestroGatewayDriverTest.FLOW, encoding="utf-8")
            result = MaestroGatewayDriver().execute(
                "verification/journeys/flow.yaml",
                root=Path(tmp),
                platform="android-emu",
                config={
                    "surface": "emulator",
                    "driver": "maestro-gateway",
                    "layer": "emulator",
                    "options": {"platform": "android", "url": self.url, "retries": 1, "retry_delay": 0},
                },
                variables={},
                run_dir=Path(tmp) / "run",
                workdir=Path(tmp) / "run" / "work",
            )
            self.assertEqual(result.result, "passed", result.assertions)
            flow_calls = [c for c in GatewayHandler.calls if c[0] == "flow"]
            self.assertEqual(len(flow_calls), 2)

    def test_preflight_failure_aborts_before_the_real_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            GatewayHandler.flow_script = [
                {
                    "ok": False,
                    "exit_code": 1,
                    "summary": {"failing_steps": ["flow"]},
                    "output_tail": "[Failed] flow (Package dev.radaiko.gourmetclient.cmp is not installed)",
                }
            ]
            flow = Path(tmp) / "verification" / "journeys" / "flow.yaml"
            flow.parent.mkdir(parents=True, exist_ok=True)
            flow.write_text(MaestroGatewayDriverTest.FLOW, encoding="utf-8")
            result = MaestroGatewayDriver().execute(
                "verification/journeys/flow.yaml",
                root=Path(tmp),
                platform="android-emu",
                config={
                    "surface": "emulator",
                    "driver": "maestro-gateway",
                    "layer": "emulator",
                    "options": {"platform": "android", "url": self.url, "preflight": True},
                },
                variables={},
                run_dir=Path(tmp) / "run",
                workdir=Path(tmp) / "run" / "work",
            )
            self.assertEqual(result.result, "error")
            self.assertEqual(result.assertions[-1]["name"], "preflight")
            flow_calls = [c for c in GatewayHandler.calls if c[0] == "flow"]
            self.assertEqual(len(flow_calls), 1)
            self.assertIn("launchApp", flow_calls[0][1]["yaml"])
            self.assertNotIn("assertVisible", flow_calls[0][1]["yaml"])


if __name__ == "__main__":
    unittest.main()
