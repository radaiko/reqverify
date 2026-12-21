import unittest

from reqverify import yaml_lite
from tests.support import FIXTURES


class YamlLiteTest(unittest.TestCase):
    def test_parses_manifest_fixture(self):
        data = yaml_lite.parse((FIXTURES / "manifests" / "valid_manifest.yaml").read_text())
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["requirements"]["source"], "openspec")
        self.assertEqual(data["requirements"]["id_pattern"], r"REQ-[A-Z]+-\d+")
        self.assertEqual(data["layers"][-1], "network-contract")
        journey = data["journeys"][0]
        self.assertEqual(journey["id"], "cutoff-order-blocked")
        self.assertEqual(journey["reqs"], ["REQ-ORD-07"])
        self.assertEqual(journey["required"], ["unit", "ui", "simulator", "emulator"])
        self.assertEqual(journey["platforms"]["ios-sim"]["surface"], "simulator")
        self.assertEqual(journey["platforms"]["android-emu"]["backend"], "local-adb")
        self.assertEqual(journey["asserts"][1], {"mutation_log": {"count": 0}})
        self.assertEqual(data["not_applicable"][0]["req"], "REQ-OBS-01")

    def test_scalars_comments_and_quoting(self):
        text = """
# leading comment
name: "a # not comment"
plain: hello world  # trailing comment
single: 'it''s fine'
flag: true
nothing: null
tilde: ~
count: 42
ratio: 1.5
inline: {a: 1, b: [x, "y z"]}
"""
        data = yaml_lite.parse(text)
        self.assertEqual(data["name"], "a # not comment")
        self.assertEqual(data["plain"], "hello world")
        self.assertEqual(data["single"], "it's fine")
        self.assertIs(data["flag"], True)
        self.assertIsNone(data["nothing"])
        self.assertIsNone(data["tilde"])
        self.assertEqual(data["count"], 42)
        self.assertEqual(data["ratio"], 1.5)
        self.assertEqual(data["inline"], {"a": 1, "b": ["x", "y z"]})

    def test_block_scalar(self):
        data = yaml_lite.parse("text: |\n  line one\n  line two\nnext: 1\n")
        self.assertEqual(data["text"], "line one\nline two\n")
        self.assertEqual(data["next"], 1)

    def test_nested_sequence_of_mappings(self):
        data = yaml_lite.parse(
            "items:\n  - id: a\n    values:\n      - 1\n      - 2\n  - id: b\n    empty:\n"
        )
        self.assertEqual(
            data,
            {"items": [{"id": "a", "values": [1, 2]}, {"id": "b", "empty": None}]},
        )

    def test_errors(self):
        with self.assertRaises(yaml_lite.YamlError):
            yaml_lite.parse("a: [1, 2\n")
        with self.assertRaises(yaml_lite.YamlError):
            yaml_lite.parse("a: 1\n\tb: 2\n")
        with self.assertRaises(yaml_lite.YamlError):
            yaml_lite.parse("a: 1\n  b: 2\n")

    def test_duplicate_key_rejected(self):
        with self.assertRaises(yaml_lite.YamlError):
            yaml_lite.parse("a: 1\na: 2\n")

    def test_parse_multi(self):
        docs = yaml_lite.parse_multi("a: 1\n---\nb: 2\n")
        self.assertEqual(docs, [{"a": 1}, {"b": 2}])


if __name__ == "__main__":
    unittest.main()
