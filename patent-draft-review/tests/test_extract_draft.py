"""Tests for draft snapshot extraction and the Word paragraph contract."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from extract_draft import extract, load_snapshot, prefill
from render_review import validate


def draft_command(*arguments):
    return subprocess.run(
        [sys.executable, "-S", "-X", "utf8", "-B", str(ROOT / "scripts/extract_draft.py"), *map(str, arguments)],
        text=True, encoding="utf-8", capture_output=True,
    )


class ExtractDraftTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "draft.md"

    def write_draft(self, text, *, name=None):
        path = self.folder / name if name else self.source
        path.write_bytes(text.encode("utf-8"))
        return extract(path)

    def test_markdown_counts_published_numbers_separately_from_index(self):
        snapshot = self.write_draft("# 标题\n\n## 权利要求书\n\n１． 一种壳体。\n"
                                    "２． 根据权利要求１所述的壳体。\n\n## 说明书\n"
                                    "［００１２］ 第一句。\n接续该段。")
        self.assertEqual(snapshot["source_sha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())
        rows = snapshot["paragraphs"]
        self.assertEqual([row["paragraph"] for row in rows], list(range(1, 7)))
        self.assertEqual(rows[-1]["label"], "0012")
        self.assertEqual(rows[-1]["text"], "［００１２］ 第一句。\n接续该段。")
        self.assertEqual([claim["paragraphs"] for claim in snapshot["claims"]], [[3], [4]])
        self.assertTrue(snapshot["claims"][0]["text"].startswith("１．"))

    def test_chinese_english_and_transitive_alternative_paths(self):
        draft = self.write_draft(
            "权利要求书\n1. 一种壳体。\n"
            "权利要求2：根据权利要求1所述的壳体，其中设盖。\n"
            "3. 根据权利要求1或2所述的壳体，其中设挡片。\n"
            "Claim 4: The housing according to any one of claims 1 to 3, further comprising a ring.\n"
            "5. 根据权利要求1至3任一项所述的壳体。\n"
            "权利要求6\n一种新的夹具。\n", name="draft.txt")
        claims = draft["claims"]
        self.assertEqual([r["claim_type"] for r in claims],
                         ["independent", "dependent", "dependent", "dependent", "dependent", "independent"])
        self.assertEqual([r["number"] for r in claims], [1, 2, 3, 4, 5, 6])
        self.assertEqual(claims[2]["branches"], [[1], [2]])
        self.assertEqual(claims[2]["paths"], [[3, 1], [3, 2, 1]])
        self.assertEqual(claims[3]["direct_references"], [1, 2, 3])
        self.assertEqual(claims[3]["paths"], [[4, 1], [4, 2, 1], [4, 3, 1], [4, 3, 2, 1]])
        self.assertEqual(claims[4]["paths"], [[5, 1], [5, 2, 1], [5, 3, 1], [5, 3, 2, 1]])
        self.assertEqual(draft["parse_warnings"], [])

    def test_ambiguity_preserves_candidates_and_does_not_guess_paths(self):
        snapshot = self.write_draft("## 权利要求书\n1. 一种壳体。\n1. 一种转盘。\n"
                                    "2. 根据权利要求1和3所述的装置。\n3. 根据权利要求3所述的装置。\n"
                                    "4. 根据权利要求99所述的装置。\n\n一种自动编号的装置。\n"
                                    "5. 根据任一项前述权利要求所述的装置。\n")
        self.assertEqual([row["number"] for row in snapshot["claims"]], [1, 1, 2, 3, 4, None, 5])
        self.assertTrue(all(not item["paths"] for item in snapshot["claims"]))
        codes = {row["code"] for row in snapshot["parse_warnings"]}
        self.assertTrue({"claim_number_duplicate", "claim_number_unknown", "claim_reference_uncertain",
                         "claim_path_unresolved"} <= codes, snapshot["parse_warnings"])
        self.assertIsNone(snapshot["claims"][-1]["claim_type"])

    def test_parenthesized_claims_and_unspecified_english_dependency(self):
        snapshot = self.write_draft("Claims\n(1) A housing.\n"
                                    "(2) The housing of any preceding claims, further comprising a panel.\n")
        self.assertEqual([row["number"] for row in snapshot["claims"]], [1, 2])
        self.assertIsNone(snapshot["claims"][1]["claim_type"])
        self.assertIn("claim_reference_uncertain", [row["code"] for row in snapshot["parse_warnings"]])

    def test_legend_variants_deduplicate_and_report_conflicts(self):
        snapshot = self.write_draft(
            "## 权利要求书\n1. 一种壳体。\n\n## 说明书\n"
            "[0001] 10-壳体；20：卡扣；传感器30；防尘垫（40）。\n\n"
            "[0002] 壳体10与盖体 10。照度低于40 lx。\n\n## 附图说明\n图1为装置示意图。\n")
        pairs = {(row["mark"], row["name"]): row["paragraphs"] for row in snapshot["figure_legend_candidates"]}
        self.assertTrue({("10", "壳体"), ("20", "卡扣"), ("30", "传感器"), ("40", "防尘垫"),
                         ("10", "盖体")} <= pairs.keys(), pairs)
        self.assertEqual(len(pairs["10", "壳体"]), 2)
        self.assertNotIn(("1", "图"), pairs)
        self.assertTrue(any(warning["code"] == "legend_name_conflict" and "10" in warning["message"]
                            for warning in snapshot["parse_warnings"]))
        self.assertTrue(all(row["mark"] != "10" for row in prefill(snapshot)["figure_audit"]["legend"]))

    def test_prefill_is_valid_and_anchors_are_candidate_only(self):
        snapshot = self.write_draft("## 权利要求书\n1. 一种壳体。\n2. 根据权利要求1所述的壳体。\n"
                                    "## 附图说明\n10-壳体\n")
        data = prefill(snapshot)
        self.assertEqual(validate(data), data)
        self.assertEqual(data["source_sha256"], snapshot["source_sha256"])
        self.assertFalse(data["draft_extract"]["verified"])
        self.assertEqual([row["claim_type"] for row in data["claim_index"]], ["independent", "dependent"])
        self.assertEqual([row["path"] for row in data["causal_review"]["targets"]], ["1", "2 → 1"])
        self.assertTrue(all(row["status"] == "gap" for row in data["causal_review"]["chains"]))
        self.assertIn("待与附图", data["figure_audit"]["legend"][0]["not_located_reason"])

    def test_cli_exclusive_pair_and_snapshot_consistency(self):
        self.write_draft("权利要求书\n1. 一种壳体。\n")
        snapshot, candidate = self.folder / "source.json", self.folder / "prefill.json"
        candidate.write_text("existing", encoding="utf-8")
        bad = draft_command(self.source, "--snapshot", snapshot, "--prefill", candidate)
        self.assertEqual(bad.returncode, 2, bad.stderr)
        self.assertFalse(snapshot.exists())
        self.assertEqual(candidate.read_text(encoding="utf-8"), "existing")
        candidate.unlink()
        result = draft_command(self.source, "--snapshot", snapshot, "--prefill", candidate)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(load_snapshot(snapshot), extract(self.source))
        forged = json.loads(snapshot.read_text(encoding="utf-8"))
        forged["claims"][0]["text"] += "伪造"
        snapshot.write_text(json.dumps(forged), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "与段落文本不一致"):
            load_snapshot(snapshot)

    @unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx is only used as a test oracle")
    def test_word_physical_paragraphs_and_exact_exporter_text(self):
        from docx import Document
        from docx.enum.text import WD_BREAK
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from export_review import locate

        source = self.folder / "draft.docx"
        doc = Document()
        doc.add_heading("权利要求书")
        first = doc.add_paragraph("1. 一种壳体")
        first.add_run("，包括\t壳")
        first.add_run()._r.append(OxmlElement("w:noBreakHyphen"))
        first.add_run().add_break(WD_BREAK.PAGE)
        first.add_run().add_break()
        first.add_run("底部。")
        url = OxmlElement("w:hyperlink")
        url.set(qn("w:anchor"), "Label")
        linked_run = OxmlElement("w:r")
        linked_text = OxmlElement("w:t")
        linked_text.text = "链接文字"
        linked_run.append(linked_text)
        url.append(linked_run)
        first._p.append(url)
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "不计表格内段落"
        doc.add_paragraph("")
        second = doc.add_paragraph("2. 根据权利要求1所述的壳体。")
        second.add_run()._r.append(OxmlElement("w:ptab"))
        wrapped = OxmlElement("w:sdt")
        hidden = OxmlElement("w:sdtContent")
        hidden.append(OxmlElement("w:p"))
        wrapped.append(hidden)
        doc.element.body.insert(-1, wrapped)
        doc.add_paragraph("说明书")
        doc.add_paragraph("[0012] 10-壳体。")
        doc.save(source)
        baseline = Document(source).paragraphs
        snapshot = extract(source)
        self.assertEqual([r["text"] for r in snapshot["paragraphs"]], [p.text for p in baseline])
        self.assertEqual([r["paragraph"] for r in snapshot["paragraphs"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(snapshot["paragraphs"][2]["text"], "")
        self.assertEqual(snapshot["claims"][1]["paragraphs"], [4])
        self.assertEqual(locate(baseline, 4, "根据权利要求1", "位置核对"), (3, 10))
        self.assertIn("docx_non_body", {warning["code"] for warning in snapshot["parse_warnings"]})

    def test_headingless_docx_keeps_segments_until_the_standalone_title(self):
        from xml.etree import ElementTree as ET
        from zipfile import ZipFile
        from extract_draft import W

        path = self.folder / "sample.docx"
        root = ET.Element(W + "document")
        word_body = ET.SubElement(root, W + "body")
        lines = [
            "1. 一种定位夹具，包括夹座；",
            "所述夹座上设有弹片，",
            "且设有测量端。",
            "",
            "2. 根据权利要求1所述的定位夹具，",
            "所述弹片朝夹孔弯折。",
            "",
            "",
            "定位夹具结构",
            "技术领域",
            "[0001] 本文件介绍一类检验工装。",
        ]
        for text in lines:
            run = ET.SubElement(ET.SubElement(word_body, W + "p"), W + "r")
            ET.SubElement(run, W + "t").text = text
        with ZipFile(path, "w") as package:
            package.writestr("word/document.xml", ET.tostring(root))
        snapshot = extract(path)
        first, second = snapshot["claims"]
        self.assertEqual(first["paragraphs"], [1, 2, 3])
        self.assertEqual(first["text"], "\n".join(lines[:3]))
        self.assertEqual(first["body"], "\n".join([lines[0][3:], *lines[1:3]]))
        self.assertEqual(first["segments"], [{"paragraph": i, "text": lines[i - 1]} for i in (1, 2, 3)])
        self.assertEqual(second["paragraphs"], [5, 6])
        self.assertEqual(second["paths"], [[2, 1]])
        self.assertEqual([w["paragraph"] for w in snapshot["parse_warnings"] if w["code"] == "heading_missing"], [1, 5])
        self.assertEqual(len(snapshot["paragraphs"]), len(lines))

    def test_inferred_claim_stream_stops_at_markdown_or_printed_section_start(self):
        for boundary in ("### 装配记录", "[0001] 本段说明制造流程。", "说明书", "【检查记录】"):
            with self.subTest(boundary=boundary):
                snapshot = self.write_draft("1. 一种检验工装；\n\n所述工装设有测量端。\n\n"
                                            + boundary + "\n\n2. 一种装配说明用的编号段。\n")
                self.assertEqual([r["number"] for r in snapshot["claims"]], [1])
                self.assertTrue(snapshot["claims"][0]["text"].endswith("测量端。"))
                self.assertNotIn(boundary, snapshot["claims"][0]["text"])

    def test_drawing_headings_and_predicate_definitions_keep_their_source(self):
        for title in ("说明书附图", "附图及说明"):
            with self.subTest(title=title):
                snapshot = self.write_draft("说明书\n[0021] 附图标记如下。10为壳体，11是夹板，"
                                            "12表示横杆，13代表滑轨。\n\n"
                                            "说明书摘要\n摘要正文。\n\n" + title + "\n图1为结构示意图。\n")
                fields = {(x["mark"], x["name"], tuple(x["paragraphs"])) for x in snapshot["figure_legend_candidates"]}
                self.assertEqual(fields, {("10", "壳体", (2,)), ("11", "夹板", (2,)),
                                          ("12", "横杆", (2,)), ("13", "滑轨", (2,))})
                self.assertEqual(snapshot["paragraphs"][-1]["section"], "drawings")

    def test_part_citations_drop_prose_and_figure_numbers_but_keep_qualifiers(self):
        snapshot = self.write_draft("说明书\n10为壳体，6为弹簧，11为夹板的边缘。\n\n"
                                    "定位销设于壳体10，弹簧6将滑件拉回。"
                                    "在图6中，销装于壳体10。参见图 6和7。"
                                    "如图6所示，可沿边缘11观察。供料孔在左壳体10。")
        by_mark = {}
        for row in snapshot["figure_legend_candidates"]:
            by_mark.setdefault(row["mark"], set()).add(row["name"])
        self.assertEqual(by_mark, {"6": {"弹簧"}, "10": {"壳体", "左壳体"}, "11": {"夹板的边缘"}})
        conflict = [w["message"] for w in snapshot["parse_warnings"] if w["code"] == "legend_name_conflict"]
        self.assertEqual(len(conflict), 1)
        self.assertIn("标号 10", conflict[0])

    def test_distinct_explicit_names_still_trigger_a_legend_conflict(self):
        snapshot = self.write_draft("说明书\n7为第一夹板，7表示第二夹板。\n\n"
                                    "如图7所示，限位杆固接于第一夹板7。")
        self.assertEqual({r["name"] for r in snapshot["figure_legend_candidates"]}, {"第一夹板", "第二夹板"})
        self.assertEqual([w["code"] for w in snapshot["parse_warnings"] if w["code"] == "legend_name_conflict"],
                         ["legend_name_conflict"])

    def test_legacy_snapshot_is_checked_before_rederiving(self):
        from extract_draft import derive, json_bytes, mark_paragraphs

        current = self.write_draft("1. 一种检验工装；\n\n所述工装设有测量端。\n\n"
                                   "说明书摘要\n提要。\n\n说明书附图\n10为壳体。\n")
        parts = [(row["text"], row.get("auto_numbered", False)) for row in current["paragraphs"]]
        previous_sections = mark_paragraphs(parts, legacy=True)
        claims, legend, warnings = derive(previous_sections, legacy=True)
        self.assertEqual(claims[0]["paragraphs"], [1])
        self.assertEqual(legend, [])
        previous = {**current, "paragraphs": previous_sections, "claims": claims, "figure_legend_candidates": legend,
                    "parse_warnings": warnings}
        path = self.folder / "historical.json"
        path.write_bytes(json_bytes(previous))
        self.assertEqual(load_snapshot(path), current)
        previous["claims"][0]["text"] += "人为改动"
        path.write_bytes(json_bytes(previous))
        with self.assertRaisesRegex(ValueError, "与段落文本不一致"):
            load_snapshot(path)
