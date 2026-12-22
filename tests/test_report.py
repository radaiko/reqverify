import unittest

from reqverify.discover import discover_all
from reqverify.manifest import Manifest, load_manifest
from reqverify.records import load_records
from reqverify.report import build_report, failing_rows, format_report
from tests.support import FIXTURES


def _req(req_id, text="text"):
    return {"id": req_id, "text": text, "source_path": "spec.md", "line": 1}


def _tag(req_id, test_id="test_x"):
    return {"req": req_id, "test_id": test_id, "file": "tests/test_x.py", "line": 1, "language": "python"}


def _record(req_ids, layer="unit", result="passed", commit="abc1234", dirty=False, pushed=True, run_id="r"):
    return {
        "schema_version": 1,
        "run_id": run_id,
        "journey_id": f"j-{run_id}",
        "requirement_ids": req_ids,
        "layer": layer,
        "platform": "local",
        "result": result,
        "assertions": [{"name": "a", "result": result}],
        "artifacts": [],
        "commit": commit,
        "dirty": dirty,
        "pushed": pushed,
        "build_id": commit,
        "host": "h",
        "device_id": "local",
        "os_version": "Linux",
        "tool_versions": {},
        "started_at": "2026-01-01T00:00:00Z",
        "ended_at": "2026-01-01T00:00:00Z",
    }


def _manifest(journeys, not_applicable=None):
    raw = {"not_applicable": not_applicable or []}
    return Manifest(
        schema_version=1,
        requirements_source="markdown",
        requirements_path="spec.md",
        id_pattern=r"REQ-[A-Z]+-\d+",
        test_roots=["tests"],
        layers=["unit", "simulator", "physical-device", "release", "network-contract"],
        journeys=journeys,
        not_applicable={e["req"]: e["reason"] for e in (not_applicable or [])},
        raw=raw,
    )


class FixtureProjectReportTest(unittest.TestCase):
    def test_statuses_for_fixture_project(self):
        root = FIXTURES / "tier0_project"
        manifest = load_manifest(root / "verification.yaml")
        discovery = discover_all(root, manifest)
        records, invalid = load_records(root / "verification" / "runs")
        self.assertEqual(invalid, [])
        report = build_report(manifest, discovery.requirements, discovery.tags, records)
        by_id = {row["id"]: row for row in report["requirements"]}

        self.assertEqual(by_id["REQ-ORD-01"]["status"], "unit_passed")
        self.assertTrue(by_id["REQ-ORD-01"]["verified"])
        self.assertEqual(by_id["REQ-ORD-01"]["verified_commit"], "abc1234")

        self.assertEqual(by_id["REQ-ORD-02"]["status"], "tagged_not_executed")
        self.assertFalse(by_id["REQ-ORD-02"]["verified"])

        # dirty passing record is provisional and never counts as verified.
        self.assertEqual(by_id["REQ-ORD-03"]["status"], "tagged_not_executed")
        self.assertFalse(by_id["REQ-ORD-03"]["verified"])
        self.assertTrue(by_id["REQ-ORD-03"]["provisional"])

        self.assertEqual(by_id["REQ-ORD-04"]["status"], "untraced")
        self.assertFalse(by_id["REQ-ORD-04"]["verified"])

        self.assertEqual(by_id["REQ-MISSING-01"]["status"], "unclassified")
        self.assertFalse(by_id["REQ-MISSING-01"]["verified"])

        self.assertEqual(report["summary"]["verified"], 1)
        self.assertEqual(len(failing_rows(report)), 5)
        human = format_report(report)
        self.assertIn("REQ-ORD-01", human)
        self.assertIn("unit_passed", human)


class StatusBranchTest(unittest.TestCase):
    def _report(self, journeys, requirements, tags, records, not_applicable=None, target_commit=None):
        manifest = _manifest(journeys, not_applicable)
        return build_report(manifest, requirements, tags, records, target_commit=target_commit), manifest

    def test_missing_required_layer_not_verified(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit", "simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [_record(["REQ-A-1"], "unit")],
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "unit_passed")
        self.assertFalse(row["verified"])
        self.assertEqual(row["missing_layers"], ["simulator"])

    def test_all_required_layers_same_commit_verified(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit", "simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [_record(["REQ-A-1"], "unit", run_id="r1"), _record(["REQ-A-1"], "simulator", run_id="r2")],
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "simulator_emulator_passed")
        self.assertTrue(row["verified"])
        self.assertEqual(row["verified_commit"], "abc1234")

    def test_layers_on_different_commits_not_verified(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit", "simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [
                _record(["REQ-A-1"], "unit", commit="aaa1111", run_id="r1"),
                _record(["REQ-A-1"], "simulator", commit="bbb2222", run_id="r2"),
            ],
        )
        row = report["requirements"][0]
        self.assertFalse(row["verified"])
        self.assertIsNone(row["verified_commit"])

    def test_target_commit_ignores_stale_other_commit_passes(self):
        records = [
            _record(["REQ-A-1"], "unit", commit="aaa1111", run_id="r1"),
            _record(["REQ-A-1"], "simulator", commit="aaa1111", run_id="r2"),
            _record(["REQ-A-1"], "unit", commit="bbb2222", run_id="r3"),
        ]
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit", "simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            records,
            target_commit="bbb2222",
        )
        row = report["requirements"][0]
        self.assertEqual(report["target_commit"], "bbb2222")
        self.assertFalse(row["verified"])
        self.assertEqual(row["passed_layers"], ["unit"])
        self.assertEqual(row["missing_layers"], ["simulator"])

    def test_newest_common_commit_is_reported(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit", "simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [
                _record(["REQ-A-1"], "unit", commit="aaa1111", run_id="r1"),
                _record(["REQ-A-1"], "simulator", commit="aaa1111", run_id="r2"),
                _record(["REQ-A-1"], "unit", commit="bbb2222", run_id="r3"),
                _record(["REQ-A-1"], "simulator", commit="bbb2222", run_id="r4"),
            ],
        )
        row = report["requirements"][0]
        self.assertTrue(row["verified"])
        self.assertEqual(row["verified_commit"], "bbb2222")

    def test_provisional_never_verified(self):
        for kwargs in ({"dirty": True}, {"pushed": False}):
            report, _ = self._report(
                [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit"]}],
                [_req("REQ-A-1")],
                [_tag("REQ-A-1")],
                [_record(["REQ-A-1"], "unit", **kwargs)],
            )
            row = report["requirements"][0]
            self.assertFalse(row["verified"])
            self.assertEqual(row["status"], "tagged_not_executed")
            self.assertTrue(row["provisional"])

    def test_error_record_is_environment_blocked_not_failed(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit", "simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [
                _record(["REQ-A-1"], "unit", result="passed", run_id="r1", commit="abc1234"),
                _record(["REQ-A-1"], "simulator", result="error", run_id="r2", commit="abc1234"),
            ],
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "error")
        self.assertFalse(row["verified"])
        self.assertEqual(row["error_layers"], ["simulator"])
        self.assertEqual(row["failed_layers"], [])

    def test_later_pass_same_layer_and_commit_supersedes_error(self):
        passed = _record(["REQ-A-1"], "simulator", result="passed", run_id="r1", commit="abc1234")
        passed["ended_at"] = "2026-01-01T00:05:00Z"
        errored = _record(["REQ-A-1"], "simulator", result="error", run_id="r2", commit="abc1234")
        errored["ended_at"] = "2026-01-01T00:01:00Z"
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [passed, errored],
        )
        row = report["requirements"][0]
        self.assertTrue(row["verified"])
        self.assertEqual(row["error_layers"], [])

    def test_error_newer_than_pass_blocks_verification(self):
        passed = _record(["REQ-A-1"], "simulator", result="passed", run_id="r1", commit="abc1234")
        passed["ended_at"] = "2026-01-01T00:01:00Z"
        errored = _record(["REQ-A-1"], "simulator", result="error", run_id="r2", commit="abc1234")
        errored["ended_at"] = "2026-01-01T00:05:00Z"
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["simulator"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [passed, errored],
        )
        row = report["requirements"][0]
        self.assertFalse(row["verified"])
        self.assertEqual(row["error_layers"], ["simulator"])

    def test_failed_record(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [_record(["REQ-A-1"], "unit", result="failed")],
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "failed")
        self.assertFalse(row["verified"])
        self.assertEqual(row["failed_layers"], ["unit"])

    def test_pass_and_fail_same_layer_is_failed(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [
                _record(["REQ-A-1"], "unit", run_id="r1"),
                _record(["REQ-A-1"], "unit", result="failed", run_id="r2"),
            ],
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "failed")
        self.assertFalse(row["verified"])

    def test_layer_only_counts_when_declared_required(self):
        report, _ = self._report(
            [{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit"]}],
            [_req("REQ-A-1")],
            [_tag("REQ-A-1")],
            [_record(["REQ-A-1"], "simulator")],
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "tagged_not_executed")
        self.assertFalse(row["verified"])

    def test_tags_without_manifest_entry_unclassified(self):
        report, _ = self._report([], [_req("REQ-A-1")], [_tag("REQ-A-1")], [])
        self.assertEqual(report["requirements"][0]["status"], "unclassified")

    def test_no_tags_no_entry_untraced(self):
        report, _ = self._report([], [_req("REQ-A-1")], [], [])
        self.assertEqual(report["requirements"][0]["status"], "untraced")

    def test_entry_without_tags_or_records_tagged_not_executed(self):
        report, _ = self._report([{"id": "j", "reqs": ["REQ-A-1"], "required": ["unit"]}], [_req("REQ-A-1")], [], [])
        self.assertEqual(report["requirements"][0]["status"], "tagged_not_executed")

    def test_not_applicable_excluded_from_scope(self):
        report, _ = self._report(
            [], [_req("REQ-A-1")], [], [], not_applicable=[{"req": "REQ-A-1", "reason": "removed"}]
        )
        row = report["requirements"][0]
        self.assertEqual(row["status"], "not_applicable")
        self.assertFalse(row["in_scope"])
        self.assertFalse(row["verified"])
        self.assertEqual(failing_rows(report), [])

    def test_unknown_referenced_requirement_unclassified(self):
        report, _ = self._report([{"id": "j", "reqs": ["REQ-MISSING-1"], "required": ["unit"]}], [], [], [])
        row = report["requirements"][0]
        self.assertEqual(row["id"], "REQ-MISSING-1")
        self.assertEqual(row["status"], "unclassified")
        self.assertTrue(row["in_scope"])

    def test_layer_tokens(self):
        cases = [
            ("physical-device", "physical_device_passed"),
            ("release", "release_passed"),
            ("network-contract", "network_contract_passed"),
            ("ui", "simulator_emulator_passed"),
            ("emulator", "simulator_emulator_passed"),
        ]
        for layer, token in cases:
            report, _ = self._report(
                [{"id": "j", "reqs": ["REQ-A-1"], "required": [layer]}],
                [_req("REQ-A-1")],
                [_tag("REQ-A-1")],
                [_record(["REQ-A-1"], layer)],
            )
            self.assertEqual(report["requirements"][0]["status"], token, layer)
            self.assertTrue(report["requirements"][0]["verified"], layer)


if __name__ == "__main__":
    unittest.main()
