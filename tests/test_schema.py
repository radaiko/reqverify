import json
import unittest
from pathlib import Path

from reqverify import yaml_lite
from reqverify.records import is_provisional, validate_record
from reqverify.schema import load_schema, schema_dir, validate
from tests.support import FIXTURES, ROOT


class SchemasPublishedTest(unittest.TestCase):
    def test_packaged_schemas_match_top_level_contract(self):
        top = ROOT / "schemas"
        pkg = Path(schema_dir())
        for name in ("verification.schema.json", "run-record.schema.json"):
            self.assertEqual(
                (top / name).read_text(),
                (pkg / name).read_text(),
                f"{name} in src/reqverify/schemas is out of sync with schemas/",
            )

    def test_schemas_declare_version_one(self):
        for name in ("verification", "run-record"):
            schema = load_schema(name)
            self.assertEqual(schema["properties"]["schema_version"]["const"], 1)


class ValidatorTest(unittest.TestCase):
    def test_types_required_and_const(self):
        schema = {
            "type": "object",
            "required": ["a"],
            "additionalProperties": False,
            "properties": {
                "a": {"const": 1},
                "b": {"type": "array", "items": {"type": "string"}, "minItems": 1, "uniqueItems": True},
                "c": {"type": "string", "pattern": "^x+$"},
            },
        }
        self.assertEqual(validate({"a": 1, "b": ["y"], "c": "xxx"}, schema), [])
        errors = validate({"a": 2, "b": [], "c": "y", "d": 1}, schema)
        joined = "\n".join(errors)
        self.assertIn("const", joined)
        self.assertIn("at least 1", joined)
        self.assertIn("additional property", joined)
        self.assertIn("pattern", joined)

    def test_enum_and_type_mismatch_boolean_vs_integer(self):
        schema = {"type": "object", "properties": {"n": {"type": "integer"}, "e": {"enum": ["x", "y"]}}}
        self.assertEqual(validate({"n": 3, "e": "x"}, schema), [])
        errors = validate({"n": True, "e": "z"}, schema)
        self.assertEqual(len(errors), 2)

    def test_duplicate_items(self):
        schema = {"type": "array", "uniqueItems": True, "items": {"type": "string"}}
        self.assertTrue(validate(["a", "a"], schema))
        self.assertEqual(validate(["a", "b"], schema), [])


class ManifestSchemaFixturesTest(unittest.TestCase):
    def _validate_manifest_file(self, name):
        data = yaml_lite.parse((FIXTURES / "manifests" / name).read_text())
        return validate(data, load_schema("verification"))

    def test_valid_manifest(self):
        self.assertEqual(self._validate_manifest_file("valid_manifest.yaml"), [])

    def test_missing_version(self):
        errors = self._validate_manifest_file("invalid_manifest_missing_version.yaml")
        self.assertTrue(any("schema_version" in e for e in errors), errors)

    def test_unknown_source(self):
        errors = self._validate_manifest_file("invalid_manifest_unknown_source.yaml")
        self.assertTrue(any("not in" in e for e in errors), errors)

    def test_bad_journey(self):
        errors = self._validate_manifest_file("invalid_manifest_bad_journey.yaml")
        self.assertTrue(any("required" in e for e in errors), errors)


class RecordSchemaFixturesTest(unittest.TestCase):
    def _record(self, name):
        return json.loads((FIXTURES / "records" / name).read_text())

    def test_valid_unit_record(self):
        self.assertEqual(validate_record(self._record("valid_unit.json")), [])
        self.assertFalse(is_provisional(self._record("valid_unit.json")))

    def test_valid_ui_record_with_screenshots(self):
        record = self._record("valid_ui.json")
        base = FIXTURES / "records"
        self.assertEqual(validate_record(record, base_dir=base), [])

    def test_dirty_and_unpushed_are_provisional(self):
        dirty = self._record("dirty_unit.json")
        self.assertEqual(validate_record(dirty), [])
        self.assertTrue(is_provisional(dirty))
        unpushed = self._record("unpushed_unit.json")
        self.assertEqual(validate_record(unpushed), [])
        self.assertTrue(is_provisional(unpushed))

    def test_missing_provenance_rejected(self):
        errors = validate_record(self._record("invalid_missing_provenance.json"))
        joined = "\n".join(errors)
        for field in ("commit", "build_id", "host", "device_id"):
            self.assertIn(field, joined)

    def test_secret_record_rejected(self):
        errors = validate_record(self._record("secret_record.json"))
        self.assertTrue(any("secret-shaped" in e for e in errors), errors)

    def test_missing_screenshot_artifacts_rejected(self):
        errors = validate_record(self._record("missing_screenshot_ui.json"))
        self.assertTrue(any("screenshot_before" in e for e in errors), errors)
        self.assertTrue(any("screenshot_after" in e for e in errors), errors)

    def test_missing_artifact_file_rejected(self):
        record = self._record("valid_ui.json")
        record["artifacts"][0]["path"] = "artifacts/nope.png"
        errors = validate_record(record, base_dir=FIXTURES / "records")
        self.assertTrue(any("artifact file not found" in e for e in errors), errors)

    def test_secret_key_rejected(self):
        record = self._record("valid_unit.json")
        record["metadata"] = {"access_token": "abc"}
        errors = validate_record(record)
        self.assertTrue(any("secret-bearing key" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
