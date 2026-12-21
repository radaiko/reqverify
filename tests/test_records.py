import copy
import json
import tempfile
import unittest
from pathlib import Path

from reqverify.records import (
    RecordError,
    check_record,
    is_provisional,
    load_records,
    secret_errors,
    validate_record,
    write_record,
)
from tests.support import FIXTURES


def _unit_record(run_id="r1"):
    return json.loads((FIXTURES / "records" / "valid_unit.json").read_text()) | {"run_id": run_id}


class SecretDetectionTest(unittest.TestCase):
    def test_nested_secret_keys_and_values(self):
        self.assertTrue(secret_errors({"headers": {"Cookie": "a=b"}}))
        self.assertTrue(secret_errors({"x": "password=hunter2"}))
        self.assertTrue(secret_errors({"x": "Set-Cookie: sid=1"}))
        self.assertTrue(secret_errors({"x": "Bearer abcdefghijklmnop"}))
        self.assertTrue(secret_errors({"x": "-----BEGIN RSA PRIVATE KEY-----"}))
        self.assertEqual(secret_errors({"x": "plain text", "count": "5"}), [])

    def test_record_with_secret_key_fails(self):
        record = _unit_record()
        record["tool_versions"]["api_key"] = "k"
        errors = validate_record(record)
        self.assertTrue(any("secret-bearing key" in e for e in errors), errors)


class RecordPersistenceTest(unittest.TestCase):
    def test_write_is_immutable_and_loadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            record = _unit_record("run-1")
            path = write_record(record, runs)
            self.assertEqual(path, runs / "run-1" / "record.json")
            valid, invalid = load_records(runs)
            self.assertEqual(len(valid), 1)
            self.assertEqual(invalid, [])
            with self.assertRaises(RecordError):
                write_record(record, runs)

    def test_write_rejects_invalid_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = _unit_record("bad-1")
            record["dirty"] = "yes"
            with self.assertRaises(RecordError):
                write_record(record, Path(tmp) / "runs")
            self.assertFalse((Path(tmp) / "runs" / "bad-1").exists())

    def test_load_records_separates_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            good = runs / "good"
            good.mkdir()
            (good / "record.json").write_text(json.dumps(_unit_record("good")))
            bad = runs / "bad"
            bad.mkdir()
            (bad / "record.json").write_text('{"schema_version": 1}')
            broken = runs / "broken"
            broken.mkdir()
            (broken / "broken.json").write_text("{not json")
            valid, invalid = load_records(runs)
            self.assertEqual(len(valid), 1)
            self.assertEqual({Path(e["path"]).parent.name for e in invalid}, {"bad"})

    def test_screenshot_artifact_must_exist_for_written_record(self):
        record = json.loads((FIXTURES / "records" / "valid_ui.json").read_text())
        record["run_id"] = "ui-run-1"
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            run_dir = runs / "ui-run-1"
            with self.assertRaises(RecordError):
                write_record(record, runs)
            # With artifacts present in the record directory it succeeds.
            (run_dir / "artifacts").mkdir(parents=True)
            for name in ("before.png", "after.png"):
                (run_dir / "artifacts" / name).write_bytes(b"x")
            path = write_record(record, runs)
            self.assertTrue(path.exists())


class ProvisionalTest(unittest.TestCase):
    def test_check_and_provisional(self):
        record = _unit_record()
        check_record(record)
        for field, value in (("dirty", True), ("pushed", False)):
            changed = copy.deepcopy(record)
            changed[field] = value
            self.assertTrue(is_provisional(changed))
        self.assertFalse(is_provisional(record))


if __name__ == "__main__":
    unittest.main()
