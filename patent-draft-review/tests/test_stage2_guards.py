import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from draft_quotes import DraftIndex, check_review_quotes, locations
from render_review import validate
import test_figure_priority_review as figure_fixture


class StageTwoGuardTests(unittest.TestCase):
    def setUp(self):
        self.snap = {"source_sha256": "a" * 64, "claims": [], "paragraphs": [
            {"paragraph": 1, "label": "0012", "text": "电感器 L5 串联，电容为 100 nF。桥臂接地"},
            {"paragraph": 2, "label": "0013", "text": "回路闭合，固定支架沿轴向移动。"},
        ]}
        self.index = DraftIndex(self.snap)

    def test_quote_rejects_mutation_omission_splice_wrong_version_and_wrong_anchor(self):
        examples = [
            ("电感器 L5 并联，电容为 100 nF。", "[0012]", "未连续命中"),
            ("电感 L5 串联，电容为 100 nF。", "[0012]", "未连续命中"),
            ("桥臂接地回路闭合", "[0012] [0013]", "未连续命中"),
            ("固定支架，沿径向移动。", "[0013]", "未连续命中"),
            ("电感器 L5 串联，电容为 100 nF。", "[0013]", "定位不符"),
            ("电感器 L5 串联；电容为 100 nF。", "[0012]", "未连续命中"),
            ("电感器 L5 串联，电容为 10 0 nF。", "[0012]", "未连续命中"),
        ]
        for quote, location, expected in examples:
            with self.subTest(quote=quote, location=location):
                self.assertIn(expected, self.index.diagnose(quote, locations(location)))
        review = {"source_sha256": "b" * 64, "issues": [{"originals": [
            {"quote": "电感器 L5 串联，电容为 100 nF。", "location": "[0012]"}
        ]}]}
        self.assertTrue(any("指纹" in item for item in check_review_quotes(review, self.snap)[0]))

    def test_figure_rejects_mismatch_unknown_omission_and_unlinked_suspect(self):
        baseline = figure_fixture.FigurePriorityReviewTests().inputs()
        for case, expected in (("mismatch", "不能标一致"), ("unknown", "未登记"),
                               ("omission", "未找到对应图的原因"), ("unlinked", "须关联一条意见")):
            data = copy.deepcopy(baseline)
            mark = data["figure_audit"]["views"][0]["marks"][1]
            if case == "mismatch":
                mark.update(mark="L7", legend_mark="111")
            if case == "unknown":
                mark["legend_mark"] = "L42"
            if case == "omission":
                data["figure_audit"]["legend"].append({"mark": "L9", "name": "线圈", "source": "[0035]"})
            if case == "unlinked":
                mark.update(status="suspect", note="引线待核")
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, expected):
                validate(data)

    def test_typographic_drift_keeps_literal_text_and_anchors(self):
        warnings = []
        quote = "电感器L5串联,电容为100nF。"
        self.assertIsNone(self.index.diagnose(quote, locations("[0012]"), warnings=warnings))
        self.assertIn("全半角标点", warnings[0])
        self.assertIsNotNone(self.index.diagnose(quote, locations("[0013]")))
        self.assertIsNotNone(self.index.diagnose(quote.replace("100", "10"), locations("[0012]")))
        self.assertIn("未连续命中", self.index.diagnose("00nF", locations("[0012]")))
        self.assertEqual(self.snap["paragraphs"][0]["text"], "电感器 L5 串联，电容为 100 nF。桥臂接地")

    def test_only_registered_identical_mark_can_be_inferred(self):
        data = figure_fixture.FigurePriorityReviewTests().inputs()
        mark = data["figure_audit"]["views"][1]["marks"][0]
        del mark["legend_mark"]
        validate(data)
        mark["mark"] = "L7"
        with self.assertRaisesRegex(ValueError, "不能标一致"):
            validate(data)
