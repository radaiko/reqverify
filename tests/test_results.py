import json
import tempfile
import unittest
from pathlib import Path

from reqverify.records import collect_provenance, validate_record
from reqverify.results import (
    ResultsError,
    build_unit_records,
    parse_junit,
    parse_libtest_json,
    parse_results,
)
from tests.support import FIXTURES

PROVENANCE = {
    "commit": "abc1234",
    "dirty": False,
    "pushed": True,
    "build_id": "abc1234",
    "host": "ci",
    "device_id": "local",
    "platform": "local",
    "os_version": "Linux 6.0",
    "tool_versions": {"reqverify": "0.1.0"},
    "started_at": "2026-01-01T10:00:00Z",
    "ended_at": "2026-01-01T10:00:01Z",
}


class JUnitTest(unittest.TestCase):
    def test_parse_fixture_junit(self):
        cases = parse_junit(FIXTURES / "tier0_project" / "results" / "junit.xml")
        self.assertEqual([c["name"] for c in cases], ["test_cutoff_blocks_order", "test_receipt_generated"])
        self.assertTrue(all(c["status"] == "passed" for c in cases))
        self.assertIn("tests.test_orders.test_cutoff_blocks_order", cases[0]["aliases"])

    def test_failures_errors_and_skips(self):
        xml = """<?xml version="1.0"?>
<testsuite>
  <testcase classname="m" name="test_fail"><failure message="x"/></testcase>
  <testcase classname="m" name="test_err"><error message="boom"/></testcase>
  <testcase classname="m" name="test_skip"><skipped/></testcase>
  <testcase classname="m" name="test_ok"/>
</testsuite>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.xml"
            path.write_text(xml)
            cases = parse_junit(path)
        self.assertEqual(
            [c["status"] for c in cases], ["failed", "error", "skipped", "passed"]
        )

    def test_dtd_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.xml"
            path.write_text('<!DOCTYPE foo [<!ENTITY x "y">]><testsuite/>')
            with self.assertRaises(ResultsError):
                parse_junit(path)


class LibtestJsonTest(unittest.TestCase):
    def test_parse_events(self):
        lines = [
            {"type": "suite", "event": "started", "test_count": 3},
            {"type": "test", "event": "started", "name": "tests::test_a"},
            {"type": "test", "event": "ok", "name": "tests::test_a"},
            {"type": "test", "event": "failed", "name": "tests::test_b"},
            {"type": "test", "event": "ignored", "name": "tests::test_c"},
            {"type": "test", "event": "ok", "test_name": "tests::test_d"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.jsonl"
            path.write_text("\n".join(json.dumps(x) for x in lines))
            cases = parse_libtest_json(path)
        self.assertEqual(
            [(c["name"], c["status"]) for c in cases],
            [
                ("tests::test_a", "passed"),
                ("tests::test_b", "failed"),
                ("tests::test_c", "skipped"),
                ("tests::test_d", "passed"),
            ],
        )
        self.assertIn("test_a", cases[0]["aliases"])

    def test_unknown_format(self):
        with self.assertRaises(ResultsError):
            parse_results("x", "tap")


class RecordBuildingTest(unittest.TestCase):
    def test_maps_tags_to_unit_records(self):
        tags = [
            {"req": "REQ-A-1", "test_id": "test_cutoff_blocks_order", "file": "tests/t.py", "line": 1},
            {"req": "REQ-A-2", "test_id": "test_missing", "file": "tests/t.py", "line": 5},
        ]
        records, unmatched = build_unit_records(
            [(FIXTURES / "tier0_project" / "results" / "junit.xml", "junit")],
            tags,
            PROVENANCE,
        )
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["requirement_ids"], ["REQ-A-1"])
        self.assertEqual(record["layer"], "unit")
        self.assertEqual(record["result"], "passed")
        self.assertEqual(record["commit"], "abc1234")
        self.assertEqual(validate_record(record), [])
        self.assertEqual([u["name"] for u in unmatched], ["test_receipt_generated"])

    def test_flow_and_failing_results(self):
        xml = """<testsuite><testcase name="flow_x"><failure/></testcase></testsuite>"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.xml"
            path.write_text(xml)
            tags = [{"req": "REQ-A-1", "test_id": "flow_x", "file": "f.yaml", "line": 1}]
            records, _ = build_unit_records([(path, "junit")], tags, PROVENANCE)
        self.assertEqual(records[0]["result"], "failed")
        self.assertEqual(records[0]["assertions"][0]["result"], "failed")

    def test_collect_provenance_overrides(self):
        prov = collect_provenance(
            Path("."),
            {
                "commit": "ABCDEF1234567",
                "dirty": True,
                "pushed": False,
                "host": "h",
                "build_id": "b",
            },
        )
        self.assertEqual(prov["commit"], "abcdef1234567")
        self.assertTrue(prov["dirty"])
        self.assertFalse(prov["pushed"])
        self.assertEqual(prov["host"], "h")
        self.assertEqual(prov["build_id"], "b")
        self.assertEqual(prov["device_id"], "local")


if __name__ == "__main__":
    unittest.main()
