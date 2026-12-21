import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.support import copy_fixture, run_cli


class DiscoverCliTest(unittest.TestCase):
    def test_discover_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            proc = run_cli(["discover", "--json"], project)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(len(data["requirements"]), 4)
            self.assertTrue(any(t["test_id"] == "order_flow" for t in data["tags"]))
            kinds = {d["kind"] for d in data["diagnostics"]}
            self.assertEqual(kinds, {"dangling_tag", "tag_on_non_test"})

    def test_discover_human(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            proc = run_cli(["discover"], project)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("REQ-ORD-01", proc.stdout)
            self.assertIn("Diagnostics", proc.stdout)


class ReportAndCheckCliTest(unittest.TestCase):
    def test_report_json_exposes_statuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            proc = run_cli(["report", "--json"], project)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            by_id = {r["id"]: r for r in report["requirements"]}
            self.assertEqual(
                {k: by_id[k]["status"] for k in by_id},
                {
                    "REQ-ORD-01": "unit_passed",
                    "REQ-ORD-02": "tagged_not_executed",
                    "REQ-ORD-03": "tagged_not_executed",
                    "REQ-ORD-04": "untraced",
                    "REQ-MISSING-01": "unclassified",
                    "REQ-ORD-99": "unclassified",
                },
            )
            self.assertTrue(by_id["REQ-ORD-01"]["verified"])
            self.assertFalse(by_id["REQ-ORD-03"]["verified"])
            self.assertEqual(report["invalid_records"], [])

    def test_report_human_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            proc = run_cli(["report"], project)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("REQUIREMENT", proc.stdout)
            self.assertIn("PROVISIONAL", proc.stdout)
            self.assertIn("tagged_not_executed", proc.stdout)

    def test_check_fails_with_missing_layers(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            proc = run_cli(["check"], project)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("FAIL", proc.stdout)
            self.assertIn("REQ-ORD-04", proc.stdout)

            proc_json = run_cli(["check", "--json"], project)
            self.assertEqual(proc_json.returncode, 1)
            payload = json.loads(proc_json.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(len(payload["failures"]), 5)


class RecordCliTest(unittest.TestCase):
    def test_record_ingests_junit_and_creates_clean_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            shutil.rmtree(project / "verification" / "runs")
            proc = run_cli(
                [
                    "record",
                    "--input",
                    "results/junit.xml",
                    "--format",
                    "junit",
                    "--commit",
                    "def5678",
                    "--clean",
                    "--pushed",
                    "--host",
                    "test-host",
                    "--json",
                ],
                project,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["records_written"], 2)
            runs = sorted((project / "verification" / "runs").glob("*/record.json"))
            self.assertEqual(len(runs), 2)
            for path in runs:
                record = json.loads(path.read_text())
                self.assertEqual(record["commit"], "def5678")
                self.assertFalse(record["dirty"])
                self.assertTrue(record["pushed"])
                self.assertEqual(record["host"], "test-host")

            report = json.loads(run_cli(["report", "--json"], project).stdout)
            by_id = {r["id"]: r for r in report["requirements"]}
            self.assertEqual(by_id["REQ-ORD-01"]["status"], "unit_passed")
            self.assertTrue(by_id["REQ-ORD-01"]["verified"])
            self.assertEqual(by_id["REQ-ORD-03"]["status"], "unit_passed")
            self.assertTrue(by_id["REQ-ORD-03"]["verified"])
            self.assertEqual(by_id["REQ-ORD-02"]["status"], "tagged_not_executed")

    def test_record_dirty_is_provisional(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = copy_fixture("tier0_project", Path(tmp))
            shutil.rmtree(project / "verification" / "runs")
            proc = run_cli(
                [
                    "record",
                    "--input",
                    "results/junit.xml",
                    "--format",
                    "junit",
                    "--commit",
                    "abc1234",
                    "--dirty",
                    "--pushed",
                    "--host",
                    "test-host",
                ],
                project,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(run_cli(["report", "--json"], project).stdout)
            by_id = {r["id"]: r for r in report["requirements"]}
            self.assertEqual(by_id["REQ-ORD-01"]["status"], "tagged_not_executed")
            self.assertFalse(by_id["REQ-ORD-01"]["verified"])
            self.assertTrue(by_id["REQ-ORD-01"]["provisional"])

    def test_record_libtest(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            project.mkdir()
            (project / "verification.yaml").write_text(
                "schema_version: 1\n"
                "requirements:\n"
                "  source: markdown\n"
                "  path: requirements.md\n"
                "test_roots: [tests]\n"
                "layers: [unit]\n"
                "journeys:\n"
                "  - id: j\n"
                "    reqs: [REQ-A-1]\n"
                "    required: [unit]\n"
            )
            (project / "requirements.md").write_text("# REQ-A-1 Does the thing\n")
            (project / "tests").mkdir()
            (project / "tests" / "lib.rs").write_text("// @req REQ-A-1\n#[test]\nfn test_thing() {}\n")
            results = project / "libtest.jsonl"
            results.write_text(json.dumps({"type": "test", "event": "ok", "name": "crate::test_thing"}) + "\n")
            proc = run_cli(
                [
                    "record",
                    "--input",
                    "libtest.jsonl",
                    "--format",
                    "libtest",
                    "--commit",
                    "abc1234",
                    "--clean",
                    "--pushed",
                    "--json",
                ],
                project,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["records_written"], 1)
            check = run_cli(["check", "--root", str(project)], project)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            self.assertIn("OK", check.stdout)

    def test_check_passes_when_all_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            project.mkdir()
            (project / "verification.yaml").write_text(
                "schema_version: 1\n"
                "requirements:\n"
                "  source: markdown\n"
                "  path: requirements.md\n"
                "test_roots: [tests]\n"
                "journeys:\n"
                "  - id: j\n"
                "    reqs: [REQ-A-1]\n"
                "    required: [unit]\n"
            )
            (project / "requirements.md").write_text("# REQ-A-1 Works\n")
            (project / "tests").mkdir()
            (project / "tests" / "test_a.py").write_text("# @req REQ-A-1\ndef test_works():\n    pass\n")
            (project / "results.xml").write_text('<testsuite><testcase classname="t" name="test_works"/></testsuite>')
            run_cli(
                [
                    "record",
                    "--input",
                    "results.xml",
                    "--format",
                    "junit",
                    "--commit",
                    "abc1234",
                    "--clean",
                    "--pushed",
                ],
                project,
            )
            check = run_cli(["check", "--json"], project)
            self.assertEqual(check.returncode, 0, check.stdout + check.stdout)
            self.assertTrue(json.loads(check.stdout)["ok"])


class ExampleCliTodoTest(unittest.TestCase):
    def test_example_runs_end_to_end_with_one_verified_one_failed(self):
        import shutil

        from tests.support import ROOT

        source = ROOT / "examples" / "cli-todo"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "cli-todo"
            shutil.copytree(source, project, ignore=shutil.ignore_patterns("runs", "__pycache__"))
            run = run_cli(
                [
                    "run",
                    "--root",
                    str(project),
                    "--commit",
                    "abc1234",
                    "--clean",
                    "--pushed",
                    "--host",
                    "example",
                    "--json",
                ],
                project,
            )
            self.assertEqual(run.returncode, 1, run.stderr + run.stdout)
            runs = json.loads(run.stdout)["runs"]
            self.assertEqual(
                {r["journey_id"]: r["result"] for r in runs}, {"add-task": "passed", "complete-task": "failed"}
            )
            report = json.loads(run_cli(["report", "--root", str(project), "--json"], project).stdout)
            by_id = {r["id"]: r for r in report["requirements"]}
            self.assertEqual(by_id["REQ-TODO-1"]["status"], "unit_passed")
            self.assertTrue(by_id["REQ-TODO-1"]["verified"])
            self.assertEqual(by_id["REQ-TODO-2"]["status"], "failed")
            self.assertFalse(by_id["REQ-TODO-2"]["verified"])


class StaticSitePlaywrightHintTest(unittest.TestCase):
    def test_static_site_without_playwright_fails_with_install_hint(self):
        import os
        import shutil
        import subprocess
        import sys

        from tests.support import ROOT, SRC

        # Run in a subprocess whose import of playwright is blocked, mirroring a
        # machine without the optional browser extra.
        code = (
            "import builtins, runpy, sys\n"
            "orig = builtins.__import__\n"
            "def blocked(name, globals=None, locals=None, fromlist=(), level=0):\n"
            "    if level == 0 and (name == 'playwright' or name.startswith('playwright.')):\n"
            "        raise ImportError('blocked for test')\n"
            "    return orig(name, globals, locals, fromlist, level)\n"
            "builtins.__import__ = blocked\n"
            "sys.argv = ['reqverify', 'run', '--root', sys.argv[1], '--commit', 'abc1234', '--clean', '--pushed']\n"
            "from reqverify.cli import main\n"
            "sys.exit(main())\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "static-site"
            shutil.copytree(ROOT / "examples" / "static-site", project)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(SRC)
            proc = subprocess.run(
                [sys.executable, "-c", code, str(project)],
                capture_output=True,
                text=True,
                env=env,
                check=False,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("playwright is not installed", proc.stderr)
            self.assertIn("reqverify[browser]", proc.stderr)
            self.assertIn("playwright install chromium", proc.stderr)


class StubCommandsTest(unittest.TestCase):
    def test_init_scaffolds_and_run_needs_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = run_cli(["init", "--root", str(root), "--json"], root)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["requirement_id"], "REQ-DEMO-1")
            self.assertTrue((root / "verification.yaml").exists())
            self.assertTrue((root / "requirements.md").exists())
            self.assertTrue((root / "verification" / "journeys" / "example.yaml").exists())
            # init refuses to overwrite an existing manifest
            again = run_cli(["init", "--root", str(root)], root)
            self.assertEqual(again.returncode, 2)
            # scaffolded journey runs and verifies the example requirement
            run = run_cli(
                [
                    "run",
                    "--root",
                    str(root),
                    "--commit",
                    "abc1234",
                    "--clean",
                    "--pushed",
                    "--json",
                ],
                root,
            )
            self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
            check = run_cli(["check", "--root", str(root)], root)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_run_without_manifest_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_cli(["run", "--root", tmp], Path(tmp))
            self.assertEqual(proc.returncode, 2)

    def test_missing_manifest_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_cli(["report"], Path(tmp))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("error", proc.stderr)


if __name__ == "__main__":
    unittest.main()
