import json
import tempfile
import unittest
from pathlib import Path

from reqverify.backends.base import Backend
from reqverify.drivers.base import DriverUnavailable
from reqverify.drivers.maestro import MaestroDriver, load_maestro_flow
from reqverify.drivers.playwright import PlaywrightDriver, _import_playwright
from reqverify.drivers.screenshots import compare_to_baseline
from reqverify.records import validate_record


class FakeBackend(Backend):
    name = "fake"

    def __init__(self):
        self.actions = []
        self.last_screenshot = None
        self.visible = ["Welcome to Orders"]

    def capabilities(self):
        return {"screenshot": True, "tree": True, "actions": ["launch", "tap", "type", "screenshot"]}

    def act(self, action):
        self.actions.append(action)
        if action["type"] == "screenshot":
            Path(action["path"]).write_bytes(b"PNG")
            self.last_screenshot = action["path"]
        return {"ok": True}

    def observe(self):
        return {"screenshot": self.last_screenshot, "tree": {"visible_texts": self.visible}}


def _flow(root: Path, body: str) -> Path:
    flow = root / "verification" / "journeys" / "flow.yaml"
    flow.parent.mkdir(parents=True, exist_ok=True)
    flow.write_text(body, encoding="utf-8")
    return flow


class MaestroDriverTest(unittest.TestCase):
    def test_flow_with_tags_screenshots_and_mutation_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _flow(
                root,
                "# @req REQ-ORD-1\n"
                "appId: com.example.orders\n"
                "---\n"
                "- launchApp\n"
                '- tapOn: "Add"\n'
                '- inputText: "buy milk"\n'
                '- assertVisible: "Welcome to Orders"\n'
                "- takeScreenshot: added\n",
            )
            mutation = root / "mutation_log.json"
            mutation.write_text(json.dumps({"count": 0}), encoding="utf-8")
            run_dir = root / "run"
            backend = FakeBackend()
            result = MaestroDriver().execute(
                "verification/journeys/flow.yaml",
                root=root,
                platform="ios-sim",
                config={
                    "surface": "simulator",
                    "driver": "maestro",
                    "backend": "mcp-http",
                    "options": {"mutation_log": "mutation_log.json"},
                },
                variables={},
                run_dir=run_dir,
                workdir=run_dir / "work",
                backend=backend,
            )
            self.assertEqual(result.result, "passed", result.assertions)
            self.assertEqual(result.requirement_ids, ["REQ-ORD-1"])
            kinds = {a["kind"] for a in result.artifacts}
            self.assertTrue({"screenshot_before", "screenshot_after", "screenshot", "mutation_log"} <= kinds)
            for artifact in result.artifacts:
                self.assertTrue((run_dir / artifact["path"]).exists(), artifact)
            self.assertGreaterEqual([a["type"] for a in backend.actions].count("screenshot"), 3)
            # The driver result maps to a valid passed simulator record.
            record = {
                "schema_version": 1,
                "run_id": "sim-1",
                "journey_id": "flow",
                "requirement_ids": result.requirement_ids,
                "layer": "simulator",
                "platform": "ios-sim",
                "result": result.result,
                "assertions": result.assertions,
                "artifacts": result.artifacts,
                "commit": "abc1234",
                "dirty": False,
                "pushed": True,
                "build_id": "b",
                "host": "h",
                "device_id": "d",
                "os_version": "iOS",
                "tool_versions": {},
                "started_at": "2026-01-01T00:00:00Z",
                "ended_at": "2026-01-01T00:00:01Z",
            }
            self.assertEqual(validate_record(record, base_dir=run_dir), [])

    def test_failing_visible_assertion_and_unknown_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _flow(root, 'appId: x\n---\n- assertVisible: "Nope"\n- unknownCommand: 1\n')
            run_dir = root / "run"
            result = MaestroDriver().execute(
                "verification/journeys/flow.yaml",
                root=root,
                platform="ios-sim",
                config={"surface": "simulator", "driver": "maestro"},
                variables={},
                run_dir=run_dir,
                workdir=run_dir / "work",
                backend=FakeBackend(),
            )
            self.assertEqual(result.result, "error")
            failed = [a for a in result.assertions if a["result"] == "failed"]
            self.assertTrue(any(a["name"] == "assertVisible" for a in failed))

    def test_load_maestro_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow = _flow(Path(tmp), "appId: a\n---\n- launchApp\n- tapOn: X\n")
            header, steps = load_maestro_flow(flow)
            self.assertEqual(header["appId"], "a")
            self.assertEqual(steps[0], "launchApp")


class ScreenshotBaselineTest(unittest.TestCase):
    def test_equal_mismatch_and_missing_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            run_dir.mkdir()
            actual = run_dir / "screenshot_after.png"
            actual.write_bytes(b"AAAA")
            # missing baseline writes diff artifact and fails
            assertion, artifact = compare_to_baseline(root, "ios-sim", "flow", actual, run_dir)
            self.assertEqual(assertion["result"], "failed")
            self.assertEqual(artifact["kind"], "screenshot_diff")
            self.assertTrue((run_dir / "screenshot_diff.txt").exists())
            # matching baseline passes without diff artifact
            baseline = root / "verification" / "baselines" / "ios-sim" / "flow.png"
            baseline.parent.mkdir(parents=True)
            baseline.write_bytes(b"AAAA")
            assertion, artifact = compare_to_baseline(root, "ios-sim", "flow", actual, run_dir)
            self.assertEqual(assertion["result"], "passed")
            self.assertIsNone(artifact)
            # mismatch fails and reports diff artifact
            actual.write_bytes(b"BBBB")
            assertion, artifact = compare_to_baseline(root, "ios-sim", "flow", actual, run_dir)
            self.assertEqual(assertion["result"], "failed")
            self.assertEqual(artifact["kind"], "screenshot_diff")
            diff_text = (run_dir / "screenshot_diff.txt").read_text()
            self.assertIn("sha256=", diff_text)


class PlaywrightAbsenceTest(unittest.TestCase):
    def test_missing_optional_dependency_raises_install_hint(self):
        import builtins

        original = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "playwright" or name.startswith("playwright."):
                raise ImportError("no playwright")
            return original(name, *args, **kwargs)

        builtins.__import__ = fake_import
        try:
            with self.assertRaises(DriverUnavailable) as ctx:
                _import_playwright()
            self.assertIn("pip install 'reqverify[browser]'", str(ctx.exception))
            self.assertIn("playwright install chromium", str(ctx.exception))
        finally:
            builtins.__import__ = original

    def test_browser_launch_failure_returns_error_not_traceback(self):
        import sys
        import types

        class _Chromium:
            def launch(self, **kwargs):
                raise RuntimeError("libatk-1.0.so.0: cannot open shared object file")

        class _Pw:
            chromium = _Chromium()

        class _Ctx:
            def __enter__(self):
                return _Pw()

            def __exit__(self, *exc):
                return False

        parent = types.ModuleType("playwright")
        module = types.ModuleType("playwright.sync_api")
        module.sync_playwright = lambda: _Ctx()
        parent.sync_api = module  # type: ignore[attr-defined]
        old_parent = sys.modules.get("playwright")
        old_module = sys.modules.get("playwright.sync_api")
        sys.modules["playwright"] = parent
        sys.modules["playwright.sync_api"] = module
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _flow(root, "path: index.html\nsteps:\n  - assert_visible: hi\n")
                result = PlaywrightDriver().execute(
                    "verification/journeys/flow.yaml",
                    root=root,
                    platform="local",
                    config={},
                    variables={},
                    run_dir=root / "run",
                    workdir=root / "work",
                )
                self.assertEqual(result.result, "error")
                self.assertIn("playwright install chromium", result.error or "")
                self.assertIn("playwright install-deps chromium", result.error or "")
                self.assertIn("libatk", result.assertions[0]["detail"])
        finally:
            if old_parent is None:
                sys.modules.pop("playwright", None)
            else:
                sys.modules["playwright"] = old_parent
            if old_module is None:
                sys.modules.pop("playwright.sync_api", None)
            else:
                sys.modules["playwright.sync_api"] = old_module

    def test_driver_raises_install_hint_when_dependency_missing(self):
        import builtins

        original = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "playwright" or name.startswith("playwright."):
                raise ImportError("no playwright")
            return original(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _flow(root, "path: index.html\nsteps:\n  - assert_visible: hi\n")
            builtins.__import__ = fake_import
            try:
                with self.assertRaises(DriverUnavailable):
                    PlaywrightDriver().execute(
                        "verification/journeys/flow.yaml",
                        root=root,
                        platform="local",
                        config={},
                        variables={},
                        run_dir=root / "run",
                        workdir=root / "work",
                    )
            finally:
                builtins.__import__ = original


if __name__ == "__main__":
    unittest.main()
