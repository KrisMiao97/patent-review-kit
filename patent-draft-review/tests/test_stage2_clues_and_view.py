import copy
from html.parser import HTMLParser
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from extract_draft import extract
from review_clues import build_clues
from source_review_view import source_review_view


class SourceIndex(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.groups = []
        self.rows = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "data-source-group" in attrs:
            self.groups.append(attrs["data-source-group"])
        if "data-source-issue" in attrs:
            self.rows.append(attrs["data-source-issue"])


class StageTwoCluesAndView(unittest.TestCase):
    def test_referent_attribute_allowed_but_missing_object_detected_on_single_chain(self):
        text = """权利要求书
1. 一种驱动装置，包括全桥逆变器以及与该全桥逆变器连接的定子。
2. 根据权利要求1所述的驱动装置，其中，输出频率等于所述全桥逆变器的切换频率。
3. 根据权利要求2所述的驱动装置，其中，所述缓冲器包括限位块。
4. 根据权利要求2所述的驱动装置，其中，频率取决于所述缓冲器的弹性系数。
说明书
[0001] 一种驱动装置。
"""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "draft.txt"
            source.write_text(text, encoding="utf8")
            snap = extract(source)
        clues = build_clues(snap, b"test")["wording_clues"]
        missing = {row["term"]: row["affected"] for row in clues if row["code"] == "antecedent_text_unmatched"}
        self.assertNotIn("全桥逆变器", missing)
        self.assertNotIn("切换频率", missing)
        self.assertEqual({row["claim"] for row in missing["缓冲器"]}, {3, 4})
        scope = next(row for row in clues if row["code"] == "referent_scope_check")
        self.assertIn("切换频率", scope["affected"][0]["reason"])

    def test_same_records_are_sorted_and_granted_restricts_draft_text(self):
        def issue(id, section, place, priority="high"):
            return {"id": id, "section": section, "priority": priority, "title": "核对",
                    "originals": [{"location": place, "quote": "待核原文"}],
                    "edits": [{"text": "仅供初稿的候选改文", "applicability": {"kind": "future_draft"}}]}
        data = {"phase": "pre_filing", "figures": [], "issues": [
            issue("D-10", "drawings", "图 10"), issue("C-2", "claims", "权 2"),
            issue("A-1", "abstract", "摘要", "low"), issue("C-10", "claims", "权 10"),
            issue("S-11", "description", "说明书[0011]"), issue("S-2", "description", "[0002]"),
            issue("D-1A", "drawings", "图1(a)"), issue("D-1", "drawings", "图 1"),
        ]}
        original = copy.deepcopy(data["issues"])
        html = source_review_view(data)
        self.assertIn("仅供初稿的候选改文", html)
        self.assertNotIn("source-editorial", html)
        self.assertEqual(SourceIndex(html).rows, ["A-1", "C-2", "C-10", "S-2", "S-11", "D-1", "D-1A", "D-10"])
        data["phase"] = "granted"
        granted = source_review_view(data)
        self.assertNotIn("仅供初稿的候选改文", granted)
        self.assertIn('<details class="source-review-editorial" id="source-editorial">', granted)
        self.assertEqual(SourceIndex(granted).rows[-1], "A-1")
        self.assertEqual(data["issues"], original)
