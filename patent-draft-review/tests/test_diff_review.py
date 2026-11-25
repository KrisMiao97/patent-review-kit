"""Check evidence-triggered revision impact and safe inheritance."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from diff_review import Revision, inherit
from extract_draft import extract, json_bytes
from render_review import validate


SEED = ROOT / "examples/seedling-box"


class DiffReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old_path, self.new_path = self.root / "old.md", self.root / "new.md"
        self.old_text = (SEED / "draft.md").read_text(encoding="utf-8")
        self.old_path.write_text(self.old_text, encoding="utf-8")
        self.new_path.write_text(self.old_text, encoding="utf-8")
        self.review = json.loads((SEED / "review.json").read_text(encoding="utf-8"))
        self.old_review = self.root / "review.json"
        self.old_review.write_bytes(json_bytes(self.review))

    def command(self, *options, old=None):
        return subprocess.run(
            [sys.executable, "-S", "-X", "utf8", "-B", str(ROOT / "scripts/diff_review.py"),
             "--old-draft", str(old or self.old_path), "--old-review", str(self.old_review),
             "--new-draft", str(self.new_path), *map(str, options)], text=True, encoding="utf-8",
            capture_output=True,
        )

    def revision(self, new):
        self.new_path.write_text(new, encoding="utf-8")
        return Revision(extract(self.old_path), extract(self.new_path), self.review)

    def test_identical_bytes_exit_zero_and_leave_review_untouched(self):
        original = self.old_review.read_bytes()
        report = self.root / "recheck.md"
        draft = self.root / "inherited.json"
        result = self.command("--report", report, "--output-review", draft)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("指纹相同，无变化", result.stdout)
        self.assertIn("无变化", report.read_text(encoding="utf-8"))
        self.assertFalse(draft.exists())
        self.assertEqual(self.old_review.read_bytes(), original)
        self.assertEqual(json.loads(original)["causal_review"]["chains"][0]["status"], "gap")

    def test_independent_change_recurses_through_two_dependencies(self):
        text = self.old_text.replace("\n## 说明书", "\n3. 根据权利要求2所述的装置，其中设有底座。\n\n## 说明书")
        self.old_path.write_text(text, encoding="utf-8")
        issue = deepcopy(self.review["issues"][0])
        issue.update(id="EX-02", section="claims", status="resolved",
                     originals=[{"location": "权3", "quote": "其中设有底座。"}])
        self.review["issues"].append(issue)
        new = text.replace("包括箱体、设置于", "包括带门箱体、设置于", 1)
        revision = self.revision(new)
        impacts, inherited = revision.records()
        self.assertEqual(revision.changes[1]["status"], "修改")
        self.assertEqual(sorted(revision.claims), [1, 2, 3])
        self.assertFalse(2 in revision.changes)
        self.assertIn("引用链涉及变动的权 1", impacts["issues"]["EX-02"])
        self.assertNotIn("EX-02", inherited["issues"])

    def test_cyclic_and_self_references_stay_pending_and_terminate(self):
        text = self.old_text.replace("2. 根据权利要求 1", "2. 根据权利要求 3")
        text = text.replace("\n## 说明书", "\n3. 根据权利要求2所述的装置，其中设有底座。\n"
                            "4. 根据权利要求4所述的装置。\n\n## 说明书")
        self.old_path.write_text(text, encoding="utf-8")
        revision = self.revision(text.replace("顶壁内侧", "门体内侧", 1))
        self.assertIn("引用链涉及变动的权 2", revision.claims[3])
        for number in (2, 3, 4):
            self.assertTrue(any("路径尚未确认" in r for r in revision.claims[number]), revision.claims)
        self.assertTrue(any(w["code"] == "claim_path_unresolved" for w in revision.old["parse_warnings"]))

    def test_description_change_rechecks_issue_chain_and_amendment_source(self):
        examples = ROOT / "examples"
        option = json.loads((examples / "amendment-input.json").read_text(encoding="utf-8"))["amendment_options"][0]
        option["issues"] = []
        source = next(row for row in option["sources"] if row["kind"] == "description")
        source.update(location="说明书 [0018]", quote="照度低于 40 lx 时开启补光灯。")
        self.review["amendment_options"] = [option]
        unchanged = deepcopy(self.review["issues"][0])
        unchanged.update(id="EX-02", status="resolved", section="description", originals=[
            {"location": "说明书 [0019]", "quote": "补光灯开启时从托盘上方向下照明。"},
        ])
        self.review["issues"].append(unchanged)
        self.old_review.write_bytes(json_bytes(self.review))
        before = self.old_review.read_bytes()
        self.new_path.write_text(self.old_text.replace("照度低于 40 lx", "照度低于 35 lx"), encoding="utf-8")
        report, inherited = self.root / "recheck.md", self.root / "new.json"
        result = self.command("--report", report, "--output-review", inherited)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = report.read_text(encoding="utf-8")
        for piece in ("## 变动摘要", "## 本轮必复核项", "## 未受影响可继承项", "说明书 [0018]", "EX-01", option["id"]):
            self.assertIn(piece, text)
        data = json.loads(inherited.read_text(encoding="utf-8"))
        self.assertEqual(validate(data), data)
        self.assertEqual(data["issues"][0]["status"], "pending")
        self.assertEqual(data["issues"][0]["recheck"]["status"], "pending")
        self.assertEqual(data["issues"][1], unchanged)
        self.assertIn("EX-02", data["revision_review"]["inheritable"]["issues"])
        self.assertEqual(data["causal_review"]["chains"][0]["status"], "gap")
        self.assertEqual(data["causal_review"]["chains"][0]["recheck"]["status"], "pending")
        self.assertEqual(data["amendment_options"][0]["recheck"]["status"], "pending")
        self.assertEqual(data["revision_review"]["old_source_sha256"], extract(self.old_path)["source_sha256"])
        self.assertEqual(data["source_sha256"], extract(self.new_path)["source_sha256"])
        self.assertEqual(self.old_review.read_bytes(), before)

    def test_unrelated_edit_never_closes_preexisting_causal_gap(self):
        revision = self.revision(self.old_text.replace("样稿供练习使用。", "这是一版虚构练习稿。"))
        impacts, inheritable = revision.records()
        self.assertEqual(revision.changes, {})
        self.assertEqual(impacts["issues"], {})
        self.assertIn("EX-01", inheritable["issues"])
        previous = self.review["causal_review"]["chains"][0]
        reasons = impacts["causal_review.chains"][previous["id"]]
        self.assertTrue(any("原因果链为未决状态" in reason for reason in reasons))
        result = inherit(revision, impacts, inheritable, False)
        self.assertEqual(result["causal_review"]["chains"][0]["status"], "gap")
        self.assertEqual(result["causal_review"]["chains"][0]["gaps"], previous["gaps"])

    def test_renumber_is_a_risk_and_absolute_shifts_are_not_inherited(self):
        old = self.old_text
        old_index = next(row["paragraph"] for row in extract(self.old_path)["paragraphs"] if row.get("label") == "0018")
        self.review["issues"][0]["originals"][0]["location"] = f"第{old_index}段"
        revision = self.revision(old.replace("2. 根据权利要求", "3. 根据权利要求", 1)
                                     .replace("[0017]", "[0016] 新插入的一段。\n\n[0017]", 1))
        self.assertEqual(revision.renumber, [(2, 3)])
        self.assertEqual(revision.changes[2]["status"], "删除")
        self.assertEqual(revision.changes[3]["status"], "新增")
        checks, _ = revision.records()
        self.assertTrue(any("移动" in reason for reason in checks["issues"]["EX-01"]))
        self.assertTrue(any("定位不符" in reason for reason in checks["issues"]["EX-01"]))

    def test_bound_old_review_rejects_wrong_digest_without_outputs(self):
        self.review["source_sha256"] = "a" * 64
        self.old_review.write_bytes(json_bytes(self.review))
        self.new_path.write_text(self.old_text + "\n新增文字。", encoding="utf-8")
        report, output = self.root / "summary.md", self.root / "new.json"
        result = self.command("--report", report, "--output-review", output)
        self.assertEqual(result.returncode, 2)
        self.assertIn("source_sha256 与旧稿不一致", result.stderr)
        self.assertFalse(report.exists())
        self.assertFalse(output.exists())

    def test_snapshot_reuse_and_outputs_are_exclusive(self):
        snapshot = self.root / "old.json"
        snapshot.write_bytes(json_bytes(extract(self.old_path)))
        self.new_path.write_text(self.old_text.replace("照度低于 40 lx", "照度低于 35 lx"), encoding="utf-8")
        result = self.command(old=snapshot)
        self.assertIn("快照记录比较", result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        existing = self.root / "existing.json"
        existing.write_text("keep", encoding="utf-8")
        report = self.root / "summary.md"
        result = self.command("--report", report, "--output-review", existing, old=snapshot)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(report.exists())
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep")

    def test_renumbering_ignores_leading_reference_numbers_and_punctuation(self):
        from diff_review import claim_changes
        from extract_draft import derive, mark_paragraphs

        def snapshot(*lines):
            paragraphs = mark_paragraphs([("权利要求书", False), *((line, False) for line in lines)])
            claims, _, _ = derive(paragraphs)
            return {"claims": claims}

        old = snapshot("1. 一种装配夹具，包括主框。",
                       "2. 根据权利要求1所述的装配夹具，其特征在于：主框设有双导轨。")
        new = snapshot("1. 一种装配夹具，包括主框。", "2. 一种附加支座，包括卡托。",
                       "3. 根据权利要求2所述的装配夹具，其特征在于，主框设有双导轨。")
        changes, risks = claim_changes(old, new)
        self.assertEqual(risks, [(2, 3)])
        self.assertNotIn("fuzzy_renumber", changes[2])
        self.assertEqual(changes[2]["status"], "修改")
        self.assertEqual(changes[3]["status"], "新增")

    def test_english_local_revision_is_a_fuzzy_hint_not_an_exact_match(self):
        from diff_review import claim_changes
        from extract_draft import derive, mark_paragraphs

        def snapshot(top, child, noun):
            lines = [("Claims", False), (f"{top}. A sensor carrier.", False),
                     (f"{child}. The carrier according to claim {top}, further comprising a rectangular {noun} "
                      "retained between two adjustable brackets on a common support.", False)]
            claims, _, _ = derive(mark_paragraphs(lines))
            return {"claims": claims}

        changes, risks = claim_changes(snapshot(1, 2, "module"), snapshot(3, 4, "insert"))
        self.assertIn((2, 4), risks)
        self.assertEqual(changes[2]["fuzzy_renumber"], [4])

    def test_signature_retains_measurement_and_reference_topology(self):
        from diff_review import renumber_signature

        def signature(text):
            return renumber_signature({"body": text, "claim_type": "dependent"})

        base = signature("根据权利要求1或2所述的夹具，挡块高度为1.5 mm。")
        self.assertEqual(base, signature("根据权利要求5或6所述的夹具；挡块高度为1.5 mm。"))
        self.assertNotEqual(base, signature("根据权利要求5或6所述的夹具；挡块高度为15 mm。"))
        self.assertNotEqual(base, signature("根据权利要求5至6所述的夹具；挡块高度为1.5 mm。"))

    def test_claim_reflow_does_not_trigger_false_upstream_cascade(self):
        from diff_review import affected_claims, claim_changes
        from extract_draft import derive, mark_paragraphs

        def snapshot(lines):
            claims, _, _ = derive(mark_paragraphs([(line, False) for line in lines]))
            return {"claims": claims}

        old = snapshot(["1. 一种测量夹具，包括托座，", "所述托座具有导轨。",
                        "2. 根据权利要求1所述的夹具，", "所述导轨一端开放。", "说明书"])
        new = snapshot(["权利要求书", "1. 一种测量夹具，包括托座，所述托座具有导轨。",
                        "2. 根据权利要求1所述的夹具，所述导轨一端开放。"])
        changes, risks = claim_changes(old, new)
        self.assertEqual(changes, {})
        self.assertEqual(risks, [])
        self.assertEqual(affected_claims(old, new, changes), {})
