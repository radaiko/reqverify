import unittest

from reqverify.manifest import ManifestError, find_manifest, load_manifest
from tests.support import FIXTURES


class ManifestTest(unittest.TestCase):
    def test_loads_valid_manifest(self):
        manifest = load_manifest(FIXTURES / "manifests" / "valid_manifest.yaml")
        self.assertEqual(manifest.requirements_source, "openspec")
        self.assertEqual(manifest.requirements_path, "openspec/specs")
        self.assertEqual(manifest.test_roots, ["src/core/tests", "src/ui/model/tests"])
        self.assertEqual(len(manifest.journeys), 2)
        self.assertEqual(
            manifest.required_layers_for("REQ-ORD-07"),
            ["unit", "ui", "simulator", "emulator"],
        )
        self.assertEqual(
            manifest.required_layers_for("REQ-NTF-05"), ["unit", "simulator", "physical-device"]
        )
        self.assertEqual(manifest.not_applicable, {"REQ-OBS-01": "legacy feature removed"})

    def test_default_id_pattern(self):
        manifest = load_manifest(FIXTURES / "tier0_project" / "verification.yaml")
        self.assertEqual(manifest.id_pattern, r"REQ-[A-Z]+-\d+")

    def test_invalid_manifests_raise(self):
        for name in (
            "invalid_manifest_missing_version.yaml",
            "invalid_manifest_unknown_source.yaml",
            "invalid_manifest_bad_journey.yaml",
        ):
            with self.assertRaises(ManifestError, msg=name):
                load_manifest(FIXTURES / "manifests" / name)

    def test_missing_file_and_find(self):
        with self.assertRaises(ManifestError):
            load_manifest(FIXTURES / "manifests" / "does-not-exist.yaml")
        with self.assertRaises(ManifestError):
            find_manifest(FIXTURES)
        self.assertTrue(find_manifest(FIXTURES / "tier0_project").name == "verification.yaml")


if __name__ == "__main__":
    unittest.main()
