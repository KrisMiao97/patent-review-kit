"""Exercise the actual Word export path when python-docx is available."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))


@unittest.skipUnless(importlib.util.find_spec('docx'), 'python-docx is required for Word export tests')
class WordExportTests(unittest.TestCase):
    def setUp(self):
        from docx import Document
        self.Document = Document
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.source = self.directory / 'source.docx'
        self.plan = self.directory / 'plan.json'
        self.annotated = self.directory / 'annotated.docx'
        self.clean = self.directory / 'clean.docx'
        self.original = '1. 一种种苗箱，包括箱体及控制器。'
        document = Document()
        document.add_heading('权利要求书', level=1)
        document.add_paragraph(self.original)
        document.add_paragraph('3. 根据权利要求1所述的种苗箱，其还包括箱门。')
        self.original_text = [paragraph.text for paragraph in document.paragraphs]
        document.save(self.source)
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def export(self, paragraphs):
        from export_review import write_pair
        plan = {'source_sha256':self.digest, 'issues':[{
            'id':'D-01', 'problem':'新增候选2。', 'reference_fix':'采用两段候选文字。', 'status':'adopted',
            'anchor':{'paragraph':2,'quote':self.original},
            'edits':[{'paragraph':2,'before':self.original,'insert_after':paragraphs}]}]}
        self.plan.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        return write_pair(self.source, self.plan, self.annotated, self.clean)

    def test_multiline_element_reports_paragraph_split_and_leaves_no_outputs(self):
        with self.assertRaisesRegex(ValueError, r'insert_after\[0\].*按 Word 段落拆'):
            self.export(['2. 根据权利要求1所述的种苗箱。\r\n所述箱体设有照度传感器。'])
        self.assertFalse(self.clean.exists())
        self.assertFalse(self.annotated.exists())
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), self.digest)

    def test_split_paragraphs_preserve_order_and_match_in_both_word_files(self):
        paragraphs = ['2. 根据权利要求1所述的种苗箱，其特征在于：', '所述箱体设有照度传感器。']
        self.assertEqual(self.export(paragraphs), (1, 1))
        expected = self.original_text[:2] + paragraphs + self.original_text[2:]
        clean, annotated = self.Document(self.clean), self.Document(self.annotated)
        self.assertEqual([p.text for p in clean.paragraphs], expected)
        self.assertEqual([p.text for p in annotated.paragraphs], expected)
        self.assertEqual(len(clean.comments), 0)
        self.assertEqual(len(annotated.comments), 1)


    def write_plan(self, document, issues):
        document.save(self.source)
        self.plan.write_text(json.dumps({
            "source_sha256": hashlib.sha256(self.source.read_bytes()).hexdigest(),
            "issues": issues,
        }, ensure_ascii=False), encoding="utf-8")

    def issue(self, issue_id, number, quote, edits, *, status="adopted"):
        return {"id": issue_id, "problem": "核对并修正文字。",
                "reference_fix": "确认后修改。", "status": status,
                "anchor": {"paragraph": number, "quote": quote}, "edits": edits}

    def edit(self, number, before, after):
        return {"paragraph": number, "before": before, "after": after}

    def command(self, *flags):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-B", str(ROOT / "scripts/export_review.py"),
             str(self.source), str(self.plan), *map(str, flags)],
            capture_output=True, text=True, encoding="utf-8",
        )

    def snapshot(self):
        return {path.name: (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
                for path in self.directory.iterdir()}

    def bookmark(self, paragraph, kind, identifier="7"):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        node = OxmlElement("w:bookmark" + kind)
        node.set(qn("w:id"), identifier)
        if kind == "Start":
            node.set(qn("w:name"), "Test" + identifier)
        paragraph._p.append(node)
        return node

    def field(self, paragraph, kind):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        marker = OxmlElement("w:fldChar")
        marker.set(qn("w:fldCharType"), kind)
        paragraph.add_run()._r.append(marker)

    def test_bookends_and_unrelated_bookmark_keep_order_and_run_format(self):
        from docx.oxml.ns import qn
        from export_review import write_pair
        document = self.Document()
        p = document.add_paragraph()
        self.bookmark(p, "Start")
        p.add_run("前缀")
        p.add_run("旧零件").bold = True
        p.add_run("接头").italic = True
        self.bookmark(p, "End")
        self.bookmark(p, "Start", "8")
        self.bookmark(p, "End", "8")
        p.add_run("后缀")
        self.write_plan(document, [self.issue("R-1", 1, "旧零件接头", [self.edit(1, "旧零件接头", "新装置")])])
        before = self.snapshot()
        result = self.command("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(write_pair(self.source, self.plan, self.annotated, self.clean), (1, 1))
        tags = {qn("w:bookmarkStart"), qn("w:bookmarkEnd")}
        expected = [(node.tag, dict(node.attrib)) for node in p._p if node.tag in tags]
        for output in (self.clean, self.annotated):
            exported = self.Document(output)
            result = exported.paragraphs[0]
            self.assertEqual(result.text, "前缀新装置后缀")
            self.assertEqual([(node.tag, dict(node.attrib)) for node in result._p if node.tag in tags], expected)
            self.assertTrue(result.runs[1].bold)
            self.assertTrue(result.runs[2].italic)
            self.assertEqual(len(exported.comments), int(output == self.annotated))
            if output == self.annotated:
                for tag in ("w:commentRangeStart", "w:commentRangeEnd", "w:commentReference"):
                    self.assertEqual([node.get(qn("w:id")) for node in result._p.iter(qn(tag))], ["0"])

    def test_precheck_reports_independent_location_overlap_and_complex_nodes(self):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        document = self.Document()
        document.add_paragraph("甲乙丙丁戊")
        document.add_paragraph("重复重复")
        p = document.add_paragraph("普通文字")
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("w:anchor"), "Test7")
        p._p.append(hyperlink)
        p = document.add_paragraph("前段")
        self.bookmark(p, "Start")
        p.add_run("书签内")
        self.bookmark(p, "End")
        p = document.add_paragraph("域前")
        self.field(p, "begin")
        self.field(p, "separate")
        p = document.add_paragraph("跨段域结果")
        p = document.add_paragraph("域结束")
        self.field(p, "end")
        p = document.add_paragraph("结果段")
        simple = OxmlElement("w:fldSimple")
        simple.set(qn("w:instr"), " PAGE ")
        p._p.append(simple)
        document.add_paragraph("删空")
        issues = [
            self.issue("R-1", 19, "无此段", [self.edit(2, "重复", "单次"), self.edit(1, "无此句", "改")]),
            self.issue("R-2", 1, "甲", [
                self.edit(1, "甲乙丙", "甲"), self.edit(1, "乙丙丁", "丁"),
                {"paragraph": 1, "before": "甲", "insert_after": ["新增甲"]},
                {"paragraph": 1, "before": "丁", "insert_after": ["新增乙"]},
            ]),
            self.issue("R-3", 3, "普通文字", [self.edit(3, "普通", "改后")]),
            self.issue("R-4", 4, "前段书签内", [self.edit(4, "段书签", "跨过边界")]),
            self.issue("R-5", 6, "跨段域结果", [self.edit(6, "域结果", "改后")]),
            self.issue("R-6", 8, "结果段", [self.edit(8, "结果", "改后")]),
            self.issue("R-7", 9, "删空", [self.edit(9, "删空", "")]),
        ]
        self.write_plan(document, issues)
        before = self.snapshot()
        result = self.command("--check", "--annotated", self.annotated, "--clean", self.clean)
        self.assertEqual(result.returncode, 2, result.stderr)
        for message in ("正文段号超出", "出现多次", "原文片段不在", "多项插入", "重叠",
                        "第 3 段含超链接", "第 4 段的修改跨越书签边界",
                        "第 6 段含域代码或跨段域", "第 8 段含域代码", "没有可挂载批注"):
            self.assertIn(message, result.stderr)
        self.assertEqual(self.snapshot(), before)
        actual = self.command("--annotated", self.annotated, "--clean", self.clean)
        self.assertEqual(actual.returncode, 2, actual.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_unpaired_or_nested_bookmarks_and_zero_width_field_stay_blocked(self):
        document = self.Document()
        p = document.add_paragraph()
        self.bookmark(p, "Start")
        p.add_run("跨段开始")
        p = document.add_paragraph("跨段结束")
        self.bookmark(p, "End")
        p = document.add_paragraph()
        self.bookmark(p, "Start", "8")
        self.bookmark(p, "Start", "9")
        p.add_run("嵌套书签")
        self.bookmark(p, "End", "9")
        self.bookmark(p, "End", "8")
        p = document.add_paragraph("零宽指令")
        self.field(p, "separate")
        self.write_plan(document, [self.issue(f"R-{i}", i, p.text, [self.edit(i, p.text, "替换")])
                                   for i, p in enumerate(document.paragraphs, 1)])
        result = self.command("--check")
        self.assertEqual(result.returncode, 2, result.stderr)
        for message in ("第 1 段含跨段", "第 2 段含跨段", "第 3 段含不支持的书签", "第 4 段含域代码"):
            self.assertIn(message, result.stderr)

    def test_precheck_and_export_share_source_integrity_gates(self):
        from docx.oxml import OxmlElement
        document = self.Document()
        document.add_paragraph("原稿文字")
        document.settings.element.append(OxmlElement("w:trackRevisions"))
        self.write_plan(document, [])
        outputs = ("--annotated", self.annotated, "--clean", self.clean)
        for flags in (("--check",), outputs):
            result = self.command(*flags)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("开启了跟踪修订", result.stderr)
        self.plan.write_text(json.dumps({"source_sha256": "0" * 64, "issues": []}), encoding="utf-8")
        for flags in (("--check",), outputs):
            result = self.command(*flags)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("版本不一致", result.stderr)
        self.assertFalse(self.clean.exists())
        self.assertFalse(self.annotated.exists())


    def test_disjoint_replacements_share_original_run_coordinates(self):
        document = self.Document()
        document.add_paragraph("左段中间右段")
        self.write_plan(document, [self.issue("R-1", 1, "中间", [
            self.edit(1, "左段", "左"),
            self.edit(1, "右段", "右\t新增"),
        ])])
        result = self.command("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.command("--annotated", self.annotated, "--clean", self.clean)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.Document(self.clean).paragraphs[0].text, "左中间右\t新增")
