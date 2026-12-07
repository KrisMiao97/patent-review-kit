import json
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render_review as report
from schema_helper import skeleton
from search_evidence_review import render_commercial_matrix, validate_reference_origins


class StageOneTests(unittest.TestCase):
    def example(self):
        data = json.loads((ROOT / "examples/template-input.json").read_text(encoding="utf-8"))
        data["source_sha256"] = "a" * 64
        data["search"] = [{
            "claim": "权 1", "scope": "本轮只核部分说明书。", "issues": [],
            "novelty": {"status": "partial", "basis": "待核。"},
            "inventiveness": {"status": "partial", "basis": "待核。"},
            "features": [{"id": "F7", "text": "谐振电路", "claim_location": "权 1"}],
        }]
        data["references"] = [{
            "id": "D1", "title": "对比文件", "url": "https://example.com/patents/D1",
            "note": "摘要和部分说明书", "publication_number": "WO2016049372A1",
            "source_origin": {"kind": "draft_bibliographic", "page": 1, "inid": "56"},
            "read_scope": "partial_description", "feature_mappings": [{
                "claim": "权 1", "feature_id": "F7", "status": "not_found_in_scope",
                "location": "摘要", "reason": "当前节选不够核对拓扑。",
            }],
        }]
        snap = {"source_sha256": data["source_sha256"], "paragraphs": [
            {"page": 1, "text": "(56) 对比文件\nＷＯ 2016 049372 A1"},
            {"page": 1, "text": "(57) 摘要"},
            {"page": 7, "text": "[0056] 另一实施例。"},
            {"page": 7, "text": "[0057] WO2016049372A1。"},
        ]}
        return data, snap

    def test_same_partial_disclosure_in_html_and_markdown(self):
        data, snap = self.example()
        html = report.render(report.validate(data), ROOT / "examples", snapshot=snap)
        md = render_commercial_matrix(data)
        for output in (html, md):
            self.assertIn("在已核部分未找到", output)
            self.assertIn("公报第 1 页 (56) 对比文件", output)
            self.assertIn("核对等效技术关系", output)
        data["references"][0]["feature_mappings"][0]["reason"] = "全文未出现这一拓扑"
        with self.assertRaisesRegex(ValueError, "部分核查"):
            report.validate(data)

    def test_wrong_paragraph_is_rejected(self):
        data, snap = self.example()
        data["references"][0]["source_origin"] = {
            "kind": "draft_paragraph", "page": 7, "paragraph_label": "0056",
        }
        with self.assertRaisesRegex(ValueError, r"\[0056\] 未找到对应公开号"):
            report.render(report.validate(data), ROOT / "examples", snapshot=snap)
        data["references"][0]["source_origin"]["paragraph_label"] = "0057"
        validate_reference_origins(data, snap)
        with self.assertRaisesRegex(ValueError, "须提供 --snapshot"):
            validate_reference_origins(data, None)
        data["source_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "原稿指纹不一致"):
            validate_reference_origins(data, snap)

    def test_publication_must_match_kind_and_named_bibliographic_field(self):
        data, snap = self.example()
        snap["paragraphs"][0]["text"] = "(56) 对比文件\nWO 2016049372 A10\n(57) WO2016049372A1"
        with self.assertRaisesRegex(ValueError, "未找到对应公开号"):
            validate_reference_origins(data, snap)

    def test_strong_terms_warn_without_blocking(self):
        item = {"decision": {"title": "必然无解", "conclusion": "直接连接"},
                "originals": [{"quote": "直接连接，又称串联。"}]}
        with redirect_stderr(StringIO()) as stderr:
            report.advise_strong_conclusions(item, "issues[1]")
        output = stderr.getvalue()
        self.assertIn("必然", output)
        self.assertIn("无解", output)
        self.assertNotIn("直接", output)

    def test_presentation_warnings_and_mixed_arrows(self):
        data = skeleton()
        data["case_intro"] = ["字" * 73]
        data["mechanism_summary"] = {"purpose": "装置", "claim_scope": "机构", "steps": ["先定位", "再锁紧"]}
        issue = data["issues"][0]
        issue["decision"] = {
            "title": "核对部件", "conclusion": "检查条件", "next": "回查原稿",
            "gaps": [{"label": "标" * 15, "text": "字" * 80}], "causal": "条件 -> 手段 → 效果 -> 复核",
        }
        with redirect_stderr(StringIO()) as stderr:
            report.validate(data)
        for name in ("case_intro", "steps", "gaps"):
            self.assertIn(name, stderr.getvalue())
        issue["decision"]["causal"] = "条件 -> -> 效果"
        with self.assertRaisesRegex(ValueError, "2–4"):
            report.validate(data)


if __name__ == "__main__":
    unittest.main()
