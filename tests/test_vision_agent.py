import json
import os
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from reqverify.backends.base import Backend
from reqverify.drivers.vision_agent import (
    GuardrailError,
    VisionAgentDriver,
    check_action_guardrails,
    check_config_guardrails,
)
from reqverify.records import validate_record
from tests.support import run_cli


def _start_model(scripted: list[dict]):
    """Start a mock OpenAI-compatible endpoint; returns (server, base_url, calls)."""
    calls: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            calls.append({"path": self.path, "body": body, "headers": dict(self.headers)})
            content = scripted.pop(0) if scripted else {"verdict": "inconclusive", "reason": "script exhausted"}
            payload = {"choices": [{"message": {"role": "assistant", "content": json.dumps(content)}}]}
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1", calls


class FakeVisionBackend(Backend):
    name = "fake"

    def __init__(self):
        self.actions = []
        self.screenshot = None

    def capabilities(self):
        return {"screenshot": True, "tree": True, "actions": ["tap"]}

    def observe(self):
        return {"screenshot": None, "tree": {"visible_texts": ["Welcome"]}}

    def act(self, action):
        self.actions.append(action)
        if action.get("type") == "screenshot":
            target = Path(action["path"])
            target.write_bytes(b"PNG")
            self.screenshot = str(target)
        return {"ok": True, "echo": action}


class ScreenshotBackend(FakeVisionBackend):
    def __init__(self, shot: Path):
        super().__init__()
        self.shot = shot
        self.observations = 0

    def observe(self):
        self.observations += 1
        return {"screenshot": str(self.shot), "tree": {"visible_texts": ["Welcome"]}}


def _write_journey(root: Path, checks: list[str], extra: str = "") -> Path:
    path = root / "verification" / "journeys" / "explore.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["checks:"] + [f"  - {json.dumps(c)}" for c in checks]
    path.write_text("\n".join(lines) + "\n" + extra, encoding="utf-8")
    return path


def _cfg(**options):
    cfg = {"surface": "device", "driver": "vision_agent", "layer": "manual", "options": dict(options)}
    if "backend" in options:
        cfg["backend"] = options.pop("backend")
    return cfg


class GuardrailTest(unittest.TestCase):
    def test_refuses_without_sandbox_or_demo(self):
        with self.assertRaises(GuardrailError) as ctx:
            check_config_guardrails({"options": {"allowed_hosts": ["127.0.0.1"]}}, {}, "http://127.0.0.1:9/v1")
        self.assertIn("sandbox", str(ctx.exception))
        # demo mode is an accepted explicit alternative
        check_config_guardrails(
            {"options": {"demo": True, "allowed_hosts": ["127.0.0.1"]}}, {}, "http://127.0.0.1:9/v1"
        )

    def test_refuses_missing_allowlist_and_disallowed_model_host(self):
        with self.assertRaises(GuardrailError):
            check_config_guardrails({"options": {"sandbox": True}}, {}, "http://127.0.0.1:9/v1")
        with self.assertRaises(GuardrailError) as ctx:
            check_config_guardrails(
                {"options": {"sandbox": True, "allowed_hosts": ["localhost"]}},
                {},
                "https://api.example.com/v1",
            )
        self.assertIn("not in allowed_hosts", str(ctx.exception))

    def test_refuses_credential_actions_and_disallowed_action_hosts(self):
        check_action_guardrails({"type": "tap", "text": "Add"}, ["localhost"])
        for bad in (
            {"type": "type", "text": "password=hunter2"},
            {"type": "type", "field": "password", "text": "x"},
            {"type": "tap", "text": "Bearer abc"},
            {"type": "goto", "url": "https://evil.example.com/"},
        ):
            with self.assertRaises(GuardrailError):
                check_action_guardrails(bad, ["localhost"])


class VisionLoopTest(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ.pop("REQVERIFY_MODEL_BASE_URL", None)
        os.environ.pop("REQVERIFY_MODEL_API_KEY", None)
        os.environ.pop("REQVERIFY_MODEL", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_scripted_model_action_then_verdict_produces_valid_record(self):
        server, base_url, calls = _start_model(
            [
                {"action": {"type": "tap", "text": "Add"}},
                {
                    "verdict": "passed",
                    "reason": "the welcome screen is visible",
                    "assertions": [{"name": "welcome", "result": "passed", "detail": "seen"}],
                    "artifacts": ["screenshot_after.png"],
                },
            ]
        )
        try:
            os.environ["REQVERIFY_MODEL_BASE_URL"] = base_url
            os.environ["REQVERIFY_MODEL_API_KEY"] = "test-secret-key"
            os.environ["REQVERIFY_MODEL"] = "mock-vision"
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _write_journey(root, ["Welcome screen is visible", "Add action works"])
                run_dir = root / "verification" / "runs" / "vision-run-1"
                backend = FakeVisionBackend()
                result = VisionAgentDriver().execute(
                    "verification/journeys/explore.yaml",
                    root=root,
                    platform="mock-phone",
                    config=_cfg(
                        sandbox=True,
                        allowed_hosts=["127.0.0.1"],
                        max_steps=5,
                    ),
                    variables={
                        "journey_id": "explore",
                        "platform": "mock-phone",
                        "requirement_ids": "REQ-ORD-1",
                    },
                    run_dir=run_dir,
                    workdir=run_dir / "work",
                    backend=backend,
                )
                self.assertEqual(result.result, "passed", result.assertions)
                self.assertEqual(len(backend.actions), 1)
                transcript = (run_dir / "transcript.jsonl").read_text(encoding="utf-8")
                self.assertIn("model_response", transcript)
                self.assertIn("verdict", transcript)
                self.assertNotIn("test-secret-key", transcript)
                self.assertTrue((run_dir / "cited_artifacts.json").exists())
                self.assertEqual(calls[0]["path"], "/v1/chat/completions")
                self.assertEqual(calls[0]["headers"].get("Authorization"), "Bearer test-secret-key")
                self.assertEqual(calls[0]["body"]["model"], "mock-vision")
                record = {
                    "schema_version": 1,
                    "run_id": "vision-run-1",
                    "journey_id": "explore",
                    "requirement_ids": ["REQ-ORD-1"],
                    "layer": "manual",
                    "platform": "mock-phone",
                    "result": result.result,
                    "assertions": result.assertions,
                    "artifacts": result.artifacts,
                    "commit": "abc1234",
                    "dirty": False,
                    "pushed": True,
                    "build_id": "b",
                    "host": "h",
                    "device_id": "d",
                    "os_version": "mock",
                    "tool_versions": {},
                    "started_at": "2026-01-01T00:00:00Z",
                    "ended_at": "2026-01-01T00:00:01Z",
                }
                record_text = json.dumps(record)
                self.assertNotIn("test-secret-key", record_text)
                self.assertEqual(validate_record(record, base_dir=run_dir), [])
        finally:
            server.shutdown()
            server.server_close()

    def test_observation_screenshot_is_sent_as_image_and_refreshed_after_action(self):
        server, base_url, calls = _start_model(
            [
                {"action": {"type": "tap", "text": "Add"}},
                {"verdict": "passed", "reason": "seen", "assertions": [{"name": "a", "result": "passed"}]},
            ]
        )
        try:
            os.environ["REQVERIFY_MODEL_BASE_URL"] = base_url
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _write_journey(root, ["Welcome screen is visible"])
                shot = root / "shot.png"
                shot.write_bytes(b"\x89PNG\r\n\x1a\nfake")
                run_dir = root / "run"
                backend = ScreenshotBackend(shot)
                result = VisionAgentDriver().execute(
                    "verification/journeys/explore.yaml",
                    root=root,
                    platform="mock-phone",
                    config=_cfg(sandbox=True, allowed_hosts=["127.0.0.1"], max_steps=3),
                    variables={"journey_id": "explore"},
                    run_dir=run_dir,
                    workdir=run_dir / "work",
                    backend=backend,
                )
                self.assertEqual(result.result, "passed", result.assertions)
                # one observation up front and one refresh after the action
                self.assertEqual(backend.observations, 2)
                first_user = calls[0]["body"]["messages"][1]["content"]
                self.assertIsInstance(first_user, list)
                self.assertEqual(first_user[1]["type"], "image_url")
                self.assertTrue(first_user[1]["image_url"]["url"].startswith("data:image/png;base64,"))
                second_user = calls[1]["body"]["messages"][3]["content"]
                self.assertIsInstance(second_user, list)
                self.assertIn("action_result", second_user[0]["text"])
                self.assertEqual(second_user[1]["type"], "image_url")
                transcript = (run_dir / "transcript.jsonl").read_text(encoding="utf-8")
                self.assertNotIn("base64,", transcript)
        finally:
            server.shutdown()
            server.server_close()

    def test_step_cap_produces_error_and_transcript(self):
        server, base_url, _ = _start_model(
            [{"action": {"type": "tap", "text": "one"}}, {"action": {"type": "tap", "text": "two"}}]
        )
        try:
            os.environ["REQVERIFY_MODEL_BASE_URL"] = base_url
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _write_journey(root, ["never finishes"])
                run_dir = root / "run"
                result = VisionAgentDriver().execute(
                    "verification/journeys/explore.yaml",
                    root=root,
                    platform="p",
                    config=_cfg(sandbox=True, allowed_hosts=["127.0.0.1"], max_steps=1),
                    variables={"journey_id": "explore"},
                    run_dir=run_dir,
                    workdir=run_dir / "work",
                    backend=FakeVisionBackend(),
                )
                self.assertEqual(result.result, "error")
                self.assertIn("step cap", result.error or "")
                self.assertTrue((run_dir / "transcript.jsonl").exists())
        finally:
            server.shutdown()
            server.server_close()

    def test_owned_backend_is_closed_even_on_guardrail_refusal(self):
        server, base_url, _ = _start_model([{"action": {"type": "type", "text": "password=hunter2"}}])
        closed = {"closed": False}

        class ClosingBackend(FakeVisionBackend):
            def close(self):
                closed["closed"] = True

        backend = ClosingBackend()
        try:
            os.environ["REQVERIFY_MODEL_BASE_URL"] = base_url
            with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch(
                "reqverify.drivers.vision_agent.make_backend", return_value=backend
            ):
                root = Path(tmp)
                _write_journey(root, ["never send credentials"])
                run_dir = root / "run"
                result = VisionAgentDriver().execute(
                    "verification/journeys/explore.yaml",
                    root=root,
                    platform="p",
                    config=_cfg(sandbox=True, allowed_hosts=["127.0.0.1"], max_steps=1)
                    | {"backend": "device-gateway"},
                    variables={"journey_id": "explore"},
                    run_dir=run_dir,
                    workdir=run_dir / "work",
                )
                self.assertEqual(result.result, "error")
                self.assertTrue(closed["closed"])
        finally:
            server.shutdown()
            server.server_close()

    def test_credential_action_aborts_run_and_writes_transcript(self):
        server, base_url, _ = _start_model([{"action": {"type": "type", "text": "password=hunter2"}}])
        try:
            os.environ["REQVERIFY_MODEL_BASE_URL"] = base_url
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _write_journey(root, ["never send credentials"])
                run_dir = root / "run"
                result = VisionAgentDriver().execute(
                    "verification/journeys/explore.yaml",
                    root=root,
                    platform="p",
                    config=_cfg(sandbox=True, allowed_hosts=["127.0.0.1"]),
                    variables={"journey_id": "explore"},
                    run_dir=run_dir,
                    workdir=run_dir / "work",
                    backend=FakeVisionBackend(),
                )
                self.assertEqual(result.result, "error")
                self.assertIn("credential", (result.error or ""))
                transcript = (run_dir / "transcript.jsonl").read_text()
                self.assertIn("guardrail_refusal", transcript)
                self.assertNotIn("hunter2", transcript)
        finally:
            server.shutdown()
            server.server_close()


class ManualChecklistTest(unittest.TestCase):
    def test_manual_fallback_and_signed_checklist_record(self):
        old = os.environ.pop("REQVERIFY_MODEL_BASE_URL", None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "requirements.md").write_text(
                    "# REQ-MAN-1 Manual check\nThe thing works when a human looks at it.\n",
                    encoding="utf-8",
                )
                (root / "verification.yaml").write_text(
                    "schema_version: 1\n"
                    "requirements:\n"
                    "  source: markdown\n"
                    "  path: requirements.md\n"
                    '  id_pattern: "REQ-[A-Z]+-\\\\d+"\n'
                    "test_roots:\n  - tests\n"
                    "layers: [manual]\n"
                    "journeys:\n"
                    "  - id: manual-check\n"
                    '    reqs: ["REQ-MAN-1"]\n'
                    "    required: [manual]\n"
                    "    platforms:\n"
                    "      manual:\n"
                    "        surface: device\n"
                    "        driver: vision_agent\n"
                    "        layer: manual\n"
                    "        flow: verification/journeys/manual-check.yaml\n"
                    "        options:\n"
                    "          sandbox: true\n"
                    '          allowed_hosts: ["127.0.0.1"]\n',
                    encoding="utf-8",
                )
                journey = root / "verification" / "journeys" / "manual-check.yaml"
                journey.parent.mkdir(parents=True)
                journey.write_text('checks:\n  - "Open app and confirm banner"\n', encoding="utf-8")
                run = run_cli(
                    [
                        "run",
                        "--root",
                        str(root),
                        "--commit",
                        "abc1234",
                        "--clean",
                        "--pushed",
                    ],
                    root,
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                checklists = list((root / "verification" / "runs").glob("*/checklist.json"))
                self.assertEqual(len(checklists), 1)
                self.assertTrue(list((root / "verification" / "runs").glob("*/checklist.md")))
                checklist = json.loads(checklists[0].read_text())
                self.assertFalse(checklist["items"][0]["checked"])
                # Unchecked checklist is refused
                bad = run_cli(
                    [
                        "record",
                        "--root",
                        str(root),
                        "--checklist",
                        str(checklists[0]),
                        "--commit",
                        "abc1234",
                        "--clean",
                        "--pushed",
                    ],
                    root,
                )
                self.assertEqual(bad.returncode, 2)
                self.assertIn("not checked", bad.stderr)
                # Sign it and record it
                checklist["items"][0]["checked"] = True
                checklist["signer"] = "tester@example"
                checklist["signed_at"] = "2026-01-01T00:00:00Z"
                signed = root / "signed-checklist.json"
                signed.write_text(json.dumps(checklist), encoding="utf-8")
                rec = run_cli(
                    [
                        "record",
                        "--root",
                        str(root),
                        "--checklist",
                        str(signed),
                        "--commit",
                        "abc1234",
                        "--clean",
                        "--pushed",
                        "--json",
                    ],
                    root,
                )
                self.assertEqual(rec.returncode, 0, rec.stdout + rec.stderr)
                report = json.loads(run_cli(["report", "--root", str(root), "--json"], root).stdout)
                row = report["requirements"][0]
                self.assertEqual(row["status"], "unit_passed")
                self.assertTrue(row["verified"])
                check = run_cli(["check", "--root", str(root)], root)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        finally:
            if old is not None:
                os.environ["REQVERIFY_MODEL_BASE_URL"] = old


if __name__ == "__main__":
    unittest.main()
