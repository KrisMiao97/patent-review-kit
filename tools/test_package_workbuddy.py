"""Regression tests for WorkBuddy import ZIP layout and metadata."""

import json
from pathlib import Path
import re
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from package_workbuddy import workbuddy_skill


ROOT = Path(__file__).resolve().parents[1]
PACKAGER = ROOT / "tools" / "package_workbuddy.py"
HEADER_DELIMITER = re.compile(rb"(?m)^---\r?$")
HEADER_SCALAR = re.compile(rb"(?m)^([a-z_]+):[ \t]*([^\r\n]+)")


class WorkBuddyPackageTests(unittest.TestCase):
    def test_cli_builds_a_two_level_runtime_archive(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "workbuddy.zip"
            result = run([sys.executable, "-B", "-X", "utf8", str(PACKAGER), str(output)],
                         check=True, capture_output=True)
            self.assertIn(b"files", result.stdout)
            with ZipFile(output) as package:
                self.assertIsNone(package.testzip())
                entries = package.namelist()
                self.assertTrue(all(len(name.split("/")) <= 2 and not name.endswith("/") for name in entries))
                self.assertEqual(len(entries), len({name.casefold() for name in entries}))
                self.assertIn("SKILL.md", entries)
                self.assertIn("tests/browser_review.cjs", entries)
                self.assertFalse(any(name.startswith("evals/") for name in entries))
                for name in ("seedling-box-draft.md", "seedling-box-review.json", "figure-1.png"):
                    self.assertIn(f"examples/{name}", entries)
                _, header, body = HEADER_DELIMITER.split(package.read("SKILL.md"), maxsplit=2)
            _, source_header, source_body = HEADER_DELIMITER.split(
                (ROOT / "patent-draft-review" / "SKILL.md").read_bytes(), maxsplit=2)
            fields = dict(HEADER_SCALAR.findall(header))
            self.assertEqual(len(HEADER_SCALAR.findall(header)), len(fields))
            self.assertEqual(set(fields), {b"name", b"description", b"version", b"display_name", b"display_name_en",
                                           b"description_zh", b"description_en", b"author"})
            original = dict(HEADER_SCALAR.findall(source_header))
            self.assertEqual(fields[b"name"], original[b"name"])
            self.assertEqual(fields[b"description"], original[b"description"])
            source_version = re.search(rb'(?m)^  version: "([^"]+)"\r?$', source_header)[1].decode("utf8")
            self.assertEqual(json.loads(fields[b"version"]), source_version)
            self.assertEqual(json.loads(fields[b"display_name"]), "专利审稿")
            self.assertEqual(json.loads(fields[b"display_name_en"]), "Patent Draft Review")
            self.assertEqual(json.loads(fields[b"author"]), "KrisMiao97")
            self.assertTrue(json.loads(fields[b"description_zh"]))
            self.assertTrue(json.loads(fields[b"description_en"]))
            self.assertEqual(body, source_body)

    def test_cli_rejects_an_unmapped_nested_resource_before_creating_zip(self):
        self.assert_build_rejected({"assets/extra/nested.txt": "test resource"}, "assets/extra/nested.txt")

    def test_cli_rejects_invalid_source_frontmatter_before_creating_zip(self):
        initial = '---\nname: sample\ndescription: Test skill\n'
        cases = (
            (initial, "闭合的 YAML frontmatter"),
            (initial + "---\n", "唯一有效的版本号"),
            (initial + 'metadata:\n  version: "v0.6.6"\n---\n', "唯一有效的版本号"),
            (initial + 'metadata:\n  version: "0.6.6"\n  version: "0.6.6"\n---\n', "唯一有效的版本号"),
            (initial + 'version: "0.6.6"\nmetadata:\n  version: "0.6.6"\n---\n', "打包器生成的字段"),
            (initial + 'name: repeated\nmetadata:\n  version: "0.6.6"\n---\n', "重复的顶层字段"),
        )
        for source, error in cases:
            with self.subTest(error=error, source=source):
                self.assert_build_rejected({"SKILL.md": source}, error)

    def test_export_preserves_crlf_and_metadata_examples_in_body(self):
        header = b'---\r\nname: sample\r\ndescription: A draft\r\nmetadata:\r\n  version: "1.2.3"\r\n'
        body = b'\r\nmetadata:\r\n  version: "9.9.9"\r\n'
        data = workbuddy_skill(b"\xef\xbb\xbf" + header + b"---\r\n" + body)
        self.assertTrue(data.startswith(b"---\r\n"))
        _, actual_header, actual_body = HEADER_DELIMITER.split(data, maxsplit=2)
        self.assertIn(b'version: "1.2.3"\r\n', actual_header)
        self.assertEqual(actual_body, b"\n" + body)

    def assert_build_rejected(self, additions, error):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            packager = folder / "tools" / PACKAGER.name
            packager.parent.mkdir()
            packager.write_bytes(PACKAGER.read_bytes())
            skill = folder / "patent-draft-review"
            resources = {
                "SKILL.md": '---\nname: sample\ndescription: Test skill\nmetadata:\n  version: "0.6.6"\n---\n',
                "DESIGN.md": "test resource",
                "tests/browser_review.cjs": "test resource",
                **additions,
            }
            for relative, content in resources.items():
                path = skill / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf8")
            output = folder / "workbuddy.zip"
            result = run([sys.executable, "-B", "-X", "utf8", str(packager), str(output)],
                         capture_output=True, text=True, encoding="utf8")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn(error, result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
