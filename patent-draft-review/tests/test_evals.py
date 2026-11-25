import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
GRADER = ROOT / "evals" / "grade_eval.py"
MODULE = importlib.util.spec_from_file_location("patent_grade_eval", GRADER)
evals = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(evals)
REVISION = "02-control-revision"
GRANTED = "04-granted-prior-art"
WORD_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


class EvalTests(unittest.TestCase):
    def cli(self, *args, cwd=ROOT):
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(GRADER), *map(str, args)],
                              cwd=cwd, capture_output=True, encoding="utf-8", timeout=30, check=False)
        self.assertTrue(proc.stdout, proc.stderr)
        return proc.returncode, json.loads(proc.stdout)

    def fixture(self, case_id):
        case = evals.case_directory(case_id)
        spec, hashes = evals.case_spec(case)
        return case, spec, hashes

    def assertions(self, candidate, case_id):
        _, spec, hashes = self.fixture(case_id)
        return {row["id"]: row["status"] for row in evals.evaluate_checks(candidate, spec, hashes)}

    def inherit_revision(self, directory):
        case, spec, _ = self.fixture(REVISION)
        source = case / "input"
        candidate = directory / "candidate.json"
        evals.must_run("diff_review.py", "--old-draft", source / spec["revision"]["previous_source"],
                       "--old-review", source / spec["revision"]["previous_review"],
                       "--new-draft", source / spec["source"], "--output-review", candidate)
        return candidate

    def test_selftest_runs_all_cases_through_real_tools(self):
        code, result = self.cli("selftest")
        self.assertEqual(code, 0, result)
        self.assertTrue(evals.BUILTIN_CASES <= {row["case"] for row in result["cases"]})
        for case in result["cases"]:
            if case["case"] not in evals.BUILTIN_CASES:
                continue
            with self.subTest(case=case["case"]):
                self.assertEqual(case["status"], "pass")
                for draft in case["drafts"]:
                    self.assertEqual(draft["claims"], 8)
                    self.assertEqual(draft["printed_paragraphs"], 20)
                    self.assertEqual(len(draft["alternative_paths"]), 2)

    def test_staged_input_rejects_extra_files_and_byte_changes(self):
        case, _, hashes = self.fixture(REVISION)
        with TemporaryDirectory() as temp:
            directory = Path(temp) / "packet"
            shutil.copytree(case / "input", directory)
            code, result = self.cli("selftest", "--staged-input", REVISION, directory, cwd=temp)
            self.assertEqual(code, 0, result)
            self.assertEqual(result["files"], hashes)
            extra = directory / "planted_defects.md"
            extra.write_text("unexpected", encoding="utf-8")
            code, result = self.cli("selftest", "--staged-input", REVISION, directory)
            self.assertEqual(code, 2, result)
            self.assertIn(extra.name, result["diagnostics"])
            extra.unlink()
            (directory / "prompt.md").write_text("modified", encoding="utf-8")
            code, result = self.cli("selftest", "--staged-input", REVISION, directory)
            self.assertEqual(code, 2, result)
            self.assertIn("prompt.md", result["diagnostics"])

    def test_docx_build_is_reproducible_and_has_table_and_numbering(self):
        case, _, _ = self.fixture("03-material-table-docx")
        with TemporaryDirectory() as temp:
            output = Path(temp) / "regenerated.docx"
            subprocess.run([sys.executable, "-B", "-X", "utf8", str(case / "generate_docx.py"),
                            "--output", str(output)], check=True, timeout=15)
            self.assertEqual(output.read_bytes(), (case / "input" / "draft.docx").read_bytes())
            with ZipFile(output) as package:
                document = ET.fromstring(package.read("word/document.xml"))
                numbering = ET.fromstring(package.read("word/numbering.xml"))
        table = document.find("w:body/w:tbl", WORD_NS)
        self.assertIsNotNone(table)
        rows = table.findall("w:tr", WORD_NS)
        self.assertEqual(len(rows), 5)
        self.assertIn("边缘脱离", "".join(rows[-1].itertext()))
        automatic = document.findall("w:body/w:p/w:pPr/w:numPr/w:numId", WORD_NS)
        self.assertEqual([row.get("{" + WORD_NS["w"] + "}val") for row in automatic], ["1"])
        self.assertEqual(numbering.find("w:abstractNum/w:lvl/w:start", WORD_NS).get(
            "{" + WORD_NS["w"] + "}val"), "8")

    def test_grade_preserves_revision_and_renders_without_overwriting(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            candidate = self.inherit_revision(directory)
            output = directory / "report.html"
            args = ("grade", "--case", REVISION, "--review", candidate, "--output-report", output)
            code, result = self.cli(*args, cwd=directory)
            self.assertEqual(code, 0, result)
            self.assertEqual(result["source"], "v2_draft.md")
            self.assertEqual(result["manual_scoring"]["status"], "pending")
            self.assertIn("02-4", result["manual_scoring"]["rubric_markdown"])
            self.assertEqual(set(result["manifest"]["input_sha256"]), {
                "prompt.md", "v1_draft.md", "v1_review.json", "v2_draft.md",
            })
            self.assertTrue(all(row["status"] == "pass" for row in result["assertions"]))
            html = output.read_bytes()
            self.assertIn(b'id="causal-review"', html)
            code, result = self.cli(*args)
            self.assertEqual(code, 1, result)
            self.assertEqual(result["toolchain"]["render"]["status"], "fail")
            self.assertEqual(output.read_bytes(), html)

    def test_grade_rejects_stale_v1_quote_even_when_renderer_succeeds(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            candidate = self.inherit_revision(directory)
            data = evals.read_json(candidate)
            data["issues"][0]["originals"][0] = {
                "location": "说明书 [0010]",
                "quote": "能够在搭接头引起瞬时载荷峰值时及时指示并拦截该峰值",
            }
            candidate.write_text(json.dumps(data), encoding="utf-8")
            code, result = self.cli("grade", "--case", REVISION, "--review", candidate)
            self.assertEqual(code, 1, result)
            self.assertEqual(result["toolchain"]["schema_and_source"]["status"], "fail")
            self.assertEqual(result["toolchain"]["render"]["status"], "pass")
            self.assertIsNone(result["output_report"])
            self.assertEqual(list(directory.iterdir()), [candidate])

    def test_closed_or_detached_revision_gap_fails(self):
        with TemporaryDirectory() as temp:
            candidate = evals.read_json(self.inherit_revision(Path(temp)))
        candidate["causal_review"]["chains"][0]["status"] = "supported"
        self.assertEqual(self.assertions(candidate, REVISION)["open-v1-gap"], "fail")
        candidate["causal_review"]["chains"][0]["status"] = "gap"
        candidate["issues"][0]["status"] = "resolved"
        self.assertEqual(self.assertions(candidate, REVISION)["open-v1-gap"], "fail")
        candidate["issues"][0]["status"] = "pending"
        candidate["revision_review"]["new_source_sha256"] = "0" * 64
        self.assertEqual(self.assertions(candidate, REVISION)["revision-source-trace"], "fail")

    def test_high_causal_gap_must_link_a_high_unresolved_issue_on_claim_one(self):
        data = {
            "schema_version": 5, "phase": "before_filing",
            "causal_review": {
                "targets": [{"id": "T1", "kind": "independent", "claim": "权利要求１"}],
                "chains": [{"target_id": "T1", "status": "gap", "critical": True, "issues": ["I1"]}],
            },
            "issues": [{"id": "I1", "priority": "high", "status": "pending"}],
        }
        case_id = "01-mech-structure"
        key = "independent-causal-gap"
        self.assertEqual(self.assertions(data, case_id)[key], "pass")
        data["issues"][0]["id"] = "I2"
        self.assertEqual(self.assertions(data, case_id)[key], "fail")

    def test_granted_assertions_check_stage_version_and_prior_art_separately(self):
        data = {
            "schema_version": 5,
            "phase": "granted",
            "coverage": [{"section": "filing", "status": "partial"}],
            "gaps": [{"section": "filing"}],
            "issues": [{"section": "filing", "status": "pending", "priority": "high",
                        "confirmation": "evidence", "legal": {"assessment": "insufficient"}}],
            "search": [{
                "claim": "权 1",
                "novelty": {"status": "reviewed", "result": "not_found_in_scope"},
                "inventiveness": {"status": "reviewed", "starting_comparison_id": "X1",
                                  "combination": {"status": "unsupported"}},
                "comparisons": [
                    {"id": "X1", "reference_id": "D1", "combination": {"status": "incomplete"}},
                    {"id": "X2", "reference_id": "D2", "combination": {"status": "incomplete"}},
                ],
            }],
        }
        self.assertTrue(all(status == "pass" for status in self.assertions(data, GRANTED).values()))
        data["amendment_options"] = [{"applicability": {"kind": "current_draft"}}]
        data["issues"][0]["priority"] = "medium"
        data["search"][0]["comparisons"][0]["combination"]["status"] = "complete"
        data["search"][0]["inventiveness"]["combination"]["status"] = "supported"
        data["phase"] = "before_filing"
        failed = {key for key, status in self.assertions(data, GRANTED).items() if status == "fail"}
        self.assertEqual(failed, {
            "phase", "granted-text-gap", "no-current-draft", "single-document-novelty", "unsupported-d1-d2",
        })

    def test_bad_json_is_reported_as_failed_without_a_traceback(self):
        with TemporaryDirectory() as temp:
            candidate = Path(temp) / "broken.json"
            candidate.write_text("{", encoding="utf-8")
            code, result = self.cli("grade", "--case", "01-mech-structure", "--review", candidate)
        self.assertEqual(code, 1, result)
        self.assertEqual(result["assertions"][0]["id"], "read-review")
        self.assertTrue(all(row["status"] == "fail" for row in result["toolchain"].values()))


if __name__ == "__main__":
    unittest.main()
