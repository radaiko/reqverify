import re
import tempfile
import unittest
from pathlib import Path

from reqverify.discover import (
    discover_all,
    discover_glob,
    discover_markdown,
    discover_openspec,
    discover_requirements,
    discover_yaml,
    scan_tags,
)
from reqverify.manifest import Manifest, load_manifest
from tests.support import FIXTURES


def _manifest(**kwargs):
    base = {
        "schema_version": 1,
        "requirements_source": "markdown",
        "requirements_path": "requirements.md",
        "id_pattern": r"REQ-[A-Z]+-\d+",
        "test_roots": ["tests"],
        "layers": ["unit"],
        "journeys": [],
    }
    base.update(kwargs)
    return Manifest(**base)


class RequirementAdaptersTest(unittest.TestCase):
    def test_openspec_fixture(self):
        root = FIXTURES / "tier0_project"
        manifest = load_manifest(root / "verification.yaml")
        reqs = discover_requirements(root, manifest)
        ids = [r["id"] for r in reqs]
        self.assertEqual(ids, ["REQ-ORD-01", "REQ-ORD-02", "REQ-ORD-03", "REQ-ORD-04"])
        first = reqs[0]
        self.assertEqual(first["source_path"], "specs/ord/spec.md")
        self.assertEqual(first["line"], 3)
        self.assertIn("Orders placed at or after 09:00 are blocked.", first["text"])
        self.assertIn("Scenario: cutoff", first["text"])

    def test_markdown_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.md").write_text(
                "# REQ-A-1 First thing\nBody of first.\n\n## Other\nnot a req\n\n"
                "## REQ-B-2: Second thing\nBody of second.\n"
            )
            pattern = re.compile(r"REQ-[A-Z]+-\d+")
            reqs = discover_markdown(root / "requirements.md", pattern, root)
            self.assertEqual([r["id"] for r in reqs], ["REQ-A-1", "REQ-B-2"])
            self.assertEqual(reqs[0]["text"], "First thing Body of first.")
            self.assertEqual(reqs[1]["line"], 7)
            self.assertEqual(reqs[1]["text"], "Second thing Body of second.")

    def test_yaml_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "reqs.yaml").write_text(
                "- id: REQ-A-1\n  text: First\n- id: OTHER\n  text: ignored\n- id: REQ-B-2\n  text: Second\n"
            )
            pattern = re.compile(r"REQ-[A-Z]+-\d+")
            reqs = discover_yaml(root / "reqs.yaml", pattern, root)
            self.assertEqual([r["id"] for r in reqs], ["REQ-A-1", "REQ-B-2"])
            self.assertEqual(reqs[0]["text"], "First")
            self.assertEqual(reqs[1]["line"], 5)

    def test_glob_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "a.md").write_text("# REQ-A-1 Alpha\n# nothing\n")
            reqs = discover_glob(root, "docs/*.md", re.compile(r"REQ-[A-Z]+-\d+"))
            self.assertEqual(len(reqs), 1)
            self.assertEqual(reqs[0]["id"], "REQ-A-1")
            self.assertEqual(reqs[0]["source_path"], "docs/a.md")

    def test_openspec_requires_spec_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("### Requirement: REQ-A-1 ignored\n")
            reqs = discover_openspec(root, re.compile(r"REQ-[A-Z]+-\d+"), root)
            self.assertEqual(reqs, [])


class TagScannerTest(unittest.TestCase):
    def _write_project(self, root: Path):
        tests = root / "tests"
        tests.mkdir()
        (tests / "sample.rs").write_text(
            "// @req REQ-A-1\n#[test]\nfn test_rust_works() {}\n\n"
            "// @req REQ-A-2\nfn helper() {}\n"
        )
        (tests / "test_app.py").write_text(
            "# @req REQ-A-1\n"
            "# @req REQ-Z-9\n"
            "def test_python_works():\n    pass\n\n"
            "# @req REQ-A-3\nCONSTANT = 1\n"
        )
        (tests / "AppTest.kt").write_text("// @req REQ-A-1\n@Test\nfun testKotlinWorks() {}\n")
        (tests / "AppTests.swift").write_text("// @req REQ-A-1\nfunc testSwiftWorks() {}\n")
        (tests / "test_shell.sh").write_text(
            "# @req REQ-A-1\ntest_shell_works() {\n  true\n}\n"
        )
        flows = tests / "flows"
        flows.mkdir()
        (flows / "login.yaml").write_text("# @req REQ-A-2\nappId: com.example\n")
        ignored = tests / "target"
        ignored.mkdir()
        (ignored / "generated.rs").write_text("// @req REQ-A-1\n#[test]\nfn test_ignored() {}\n")
        build = tests / "node_modules" / "pkg"
        build.mkdir(parents=True)
        (build / "test.js").write_text("// @req REQ-A-1\n")
        # A tag in a string literal must not count.
        (tests / "strings.py").write_text('TEXT = "# @req REQ-A-2"\n')

    def test_scans_all_languages_and_ignores_build_trees(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_project(root)
            manifest = _manifest()
            tags, diagnostics = scan_tags(root, manifest, {"REQ-A-1", "REQ-A-2", "REQ-A-3"})

            by_file = {}
            for tag in tags:
                by_file.setdefault(tag["file"], []).append(tag)
            self.assertEqual(by_file["tests/sample.rs"][0]["test_id"], "test_rust_works")
            self.assertEqual(by_file["tests/sample.rs"][0]["req"], "REQ-A-1")
            py = {(t["req"], t["test_id"]) for t in by_file["tests/test_app.py"]}
            self.assertIn(("REQ-A-1", "test_python_works"), py)
            self.assertIn(("REQ-Z-9", "test_python_works"), py)
            self.assertEqual(by_file["tests/AppTest.kt"][0]["test_id"], "testKotlinWorks")
            self.assertEqual(by_file["tests/AppTests.swift"][0]["test_id"], "testSwiftWorks")
            self.assertEqual(by_file["tests/test_shell.sh"][0]["test_id"], "test_shell_works")
            self.assertEqual(by_file["tests/flows/login.yaml"][0]["test_id"], "login")

            files_with_tags = {t["file"] for t in tags}
            self.assertNotIn("tests/target/generated.rs", files_with_tags)
            self.assertNotIn("tests/node_modules/pkg/test.js", files_with_tags)
            self.assertNotIn("tests/strings.py", files_with_tags)

            kinds = {(d["kind"], d["req"]) for d in diagnostics}
            self.assertIn(("tag_on_non_test", "REQ-A-2"), kinds)  # tag above rust helper()
            self.assertIn(("tag_on_non_test", "REQ-A-3"), kinds)  # tag above constant
            self.assertIn(("dangling_tag", "REQ-Z-9"), kinds)

    def test_discover_all_combines_requirements_tags_diagnostics(self):
        root = FIXTURES / "tier0_project"
        manifest = load_manifest(root / "verification.yaml")
        discovery = discover_all(root, manifest)
        self.assertEqual(len(discovery.requirements), 4)
        test_ids = {(t["req"], t["test_id"]) for t in discovery.tags}
        self.assertIn(("REQ-ORD-01", "test_cutoff_blocks_order"), test_ids)
        self.assertIn(("REQ-ORD-02", "order_flow"), test_ids)
        self.assertIn(("REQ-ORD-99", "test_dangling_ref"), test_ids)
        diag_kinds = {(d["kind"], d["req"]) for d in discovery.diagnostics}
        self.assertIn(("dangling_tag", "REQ-ORD-99"), diag_kinds)
        self.assertIn(("tag_on_non_test", "REQ-ORD-01"), diag_kinds)


if __name__ == "__main__":
    unittest.main()
