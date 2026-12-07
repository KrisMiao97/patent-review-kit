import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from render_review import search_records
from search_evidence_review import validate_search_row
from report_checklist import proposed_terms


class WorksheetTests(unittest.TestCase):
    def setUp(self):
        self.case = {"title": "机构审核", "issues": [], "claim_index": [], "search": []}
        self.refs = {rid: {"id": rid, "title": title, "url": "https://example.org/" + rid}
                     for rid, title in (("D1", "机构甲"), ("D2", "机构乙"), ("A1", "同族"))}

    def row(self, claim, rid, text):
        return {"claim": claim, "scope": "仅核摘要", "novelty": {"status": "partial", "basis": "仍需核查。"},
                "inventiveness": {"status": "partial", "basis": "仍需核查。"},
                "features": [{"id": "F1", "text": text, "claim_location": claim + "首句"}],
                "comparisons": [{"id": rid + "-s1", "reference_id": rid, "scheme": "第一方案",
                                 "eligibility": "日期待核",
                                 "features": [{"feature_id": "F1", "status": "unverified", "reason": "仅核摘要"}],
                                 "combination": {"status": "unverified", "reason": "待核"}}]}

    def test_isolates_claims_even_with_reused_feature_ids(self):
        first = self.row("权 1", "D1", "夹持部 <左>")
        second = self.row("权 3", "D2", "右侧限位件")
        first["suggested_terms"] = {"zh": ["夹持部"], "en": ["clamping jaw"]}
        self.case["search"] = [first, copy.deepcopy(first), second]
        html = search_records(self.case, "", {}, self.refs)
        self.assertEqual(html.count("data-worksheet="), 2)
        a = html.split('<template id="worksheet-1"', 1)[1].split("</template>", 1)[0]
        b = html.split('<template id="worksheet-2"', 1)[1].split("</template>", 1)[0]
        self.assertEqual(a.count('class="check-code"'), 1)
        self.assertIn("夹持部 &lt;左&gt;", a)
        self.assertIn("clamping jaw", a)
        self.assertIn("已有对比文献 · 1 篇", a)
        self.assertIn(self.refs["D1"]["url"], a)
        self.assertNotIn(self.refs["D2"]["url"], a)
        self.assertNotIn("同族", a + b)
        self.assertIn("右侧限位件", b)
        self.assertNotIn("clamping jaw", b)
        for markup, claim in ((a, "权 1"), (b, "权 3")):
            self.assertIn(f"补检{claim} 时，审稿助手可在授权范围内自动检索智慧芽专利库", markup)
            self.assertEqual(markup.count("接入智慧芽 MCP 可扩展本案的专利检索范围"), 1)

    def test_shared_reference_mapping_stays_with_its_claim(self):
        row = self.row("权 1", "D1", "第一项")
        row.pop("comparisons")
        self.case["search"] = [row, {**row, "claim": "权 2"}]
        self.refs["D2"]["feature_mappings"] = [{"claim": "权利要求1", "feature_id": "F1",
                                                "status": "unverified"}]
        html = search_records(self.case, "", {}, self.refs)
        a, b = [html.split(f'<template id="worksheet-{i}"', 1)[1].split("</template>", 1)[0] for i in (1, 2)]
        self.assertIn(self.refs["D2"]["url"], a)
        self.assertNotIn(self.refs["D2"]["url"], b)
        self.assertIn("本项尚未关联对比文献", b)

    def test_legacy_terms_come_from_the_claim(self):
        words = proposed_terms([], "驱动件、PWM 控制器", [("F1", "采用 PWM 控制", "第一分句")])
        self.assertEqual(words["en"], ["PWM"])
        self.assertIn("驱动件", words["zh"])
        self.assertEqual(proposed_terms([], "", []), {"zh": [], "en": []})

    def test_optional_terms_are_validated_without_requiring_a_new_schema(self):
        row = self.row("权 1", "D1", "F1")
        self.assertTrue(validate_search_row(row, "search[1]", set(self.refs)))
        row["suggested_terms"] = {"en": ["switch"]}
        self.assertTrue(validate_search_row(row, "search[1]", set(self.refs)))
        for bad in ([], {"en": "switch"}, {"zh": [None]}, {"en": [" "]}, {"jp": []}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "suggested_terms"):
                validate_search_row({**row, "suggested_terms": bad}, "search[1]", set(self.refs))

    def test_first_reply_and_data_delivery_contract(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf8").split("## 首次审稿回复与交付")[1].split("## ")[0]
        positions = [skill.index(text) for text in ("**专利简介**", "**审稿结论**", "**检索建议**",
                     "自动补查智慧芽专利库", "申请智慧芽 MCP 积分", "智慧芽 MCP 官方配置教程")]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("推广活动", skill)
        self.assertIn("只有用户明确索取审核数据或 JSON 时", skill)
        self.assertIn("后续答复仅在用户索取时重列", skill)

