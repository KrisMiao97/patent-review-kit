"""Regression tests for the draft precheck sidecar and its original-source anchors."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_extract_draft import ROOT, draft_command
from test_schema_helper import command as schema_command
from diff_review import claim_changes
from extract_draft import extract, json_bytes, write_outputs
from review_clues import build_clues, verify_pair


def findings(clues, field, code):
    return [row for row in clues[field] if row["code"] == code]


class ReviewCluesTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.draft = self.folder / "测试原稿.md"
        self.snapshot = self.folder / "原稿快照.json"
        self.prefill = self.folder / "草稿.json"
        self.clues = self.folder / "review-clues.json"

    def collect(self, *lines, heading=True):
        self.draft.write_text(("# 权利要求书\n" if heading else "") + "\n".join(lines), encoding="utf-8")
        snapshot = extract(self.draft)
        return build_clues(snapshot, json_bytes(snapshot))

    def test_cli_writes_paired_sidecar_separate_from_review(self):
        expected = self.collect("1. 一种过滤座，优选长约 8 mm。")
        result = draft_command(self.draft, "--snapshot", self.snapshot, "--prefill", self.prefill)
        self.assertEqual(result.returncode, 0, result.stderr)
        clues = verify_pair(self.snapshot, self.clues)
        self.assertEqual(clues, expected)
        self.assertEqual(clues["source_sha256"], sha256(self.draft.read_bytes()).hexdigest())
        self.assertEqual(clues["snapshot_sha256"], sha256(self.snapshot.read_bytes()).hexdigest())
        review = json.loads(self.prefill.read_bytes())
        self.assertEqual(review["schema_version"], 5)
        self.assertFalse(review.keys() & (clues.keys() - {"source_sha256"}))
        self.assertNotIn("优选", json.dumps(review["issues"], ensure_ascii=False))
        self.assertEqual(self.clues.read_bytes(), json_bytes(expected))

    def prepare_review(self):
        self.collect("1. 一种过滤座，包括横跨出口的过滤件。", "## 说明书",
                     "[0001] 大颗粒会随液体穿过出口。",
                     "[0002] 过滤件横跨出口，液体从过滤件的孔通过。",
                     "[0003] 大于滤孔的颗粒留在过滤件的入口侧。")
        result = draft_command(self.draft, "--snapshot", self.snapshot, "--prefill", self.prefill)
        self.assertEqual(result.returncode, 0, result.stderr)
        review = json.loads(self.prefill.read_bytes())
        review["draft_extract"]["verified"] = True
        causal = review["causal_review"]
        causal["scope"] = "已核对权 1 及说明书 [0001] 至 [0003] 的颗粒过滤过程。"
        causal["problems"][0].update(statement="大颗粒随液体穿过出口", location="说明书 [0001]")
        causal["chains"][0].update(
            status="supported", critical=False, gaps=[], issues=[], scenario="液体流向出口",
            failure="大颗粒随液体穿过出口", cause="出口原有通道不阻拦大颗粒",
            features="横跨出口的过滤件", mechanism="出口液体均经滤孔",
            effect="大于滤孔的颗粒被截留", limits="仅论大于滤孔的颗粒",
            countercheck="滤孔大小决定本轮所论的截留边界", next_action="本轮因果核查完成",
            evidence=[
                {"link": link, "kind": "document", "location": f"说明书 [{number:04d}]",
                 "quote": quote, "reason": reason}
                for number, link, quote, reason in (
                    (1, "problem", "大颗粒会随液体穿过出口。", "原文说明要处理的大颗粒来自液流。"),
                    (2, "mechanism", "液体从过滤件的孔通过。", "出口处的液流受滤孔限制。"),
                    (3, "effect", "大于滤孔的颗粒留在过滤件的入口侧。", "核实了颗粒截留的条件。"),
                )
            ],
        )
        return review

    def finish(self, changes, out_name="正式审核数据.json"):
        patch_path, output = self.folder / "已核区块.json", self.folder / out_name
        patch_path.write_bytes(json_bytes(changes))
        result = schema_command("merge", self.prefill, patch_path, "--finalize-prefill", self.snapshot, "--output", output)
        return result, output

    def test_verified_draft_can_deliver_zero_issues_and_render_without_placeholder(self):
        review = self.prepare_review()
        original = self.prefill.read_bytes()
        result, output = self.finish({
            "title": "过滤座 · 专利审核报告", "version": "合成回归稿",
            "conclusion": "已核对权 1 和过滤作用依据，本轮 0 条正式意见。",
            "draft_extract": review["draft_extract"], "causal_review": review["causal_review"],
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        final = json.loads(output.read_bytes())
        self.assertEqual((final["issues"], final["actions"]), ([], []))
        self.assertEqual(self.prefill.read_bytes(), original)
        validate = schema_command("validate", output, "--snapshot", self.snapshot)
        self.assertEqual(validate.returncode, 0, validate.stderr)
        html = self.folder / "专利审核报告.html"
        render = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "render_review.py"), str(output),
                                 "--output", str(html)], capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual(render.returncode, 0, render.stderr)
        content = html.read_text(encoding="utf-8")
        self.assertIn("本轮 0 条正式意见", content)
        self.assertNotIn("核对原稿预填候选", content)
        self.assertNotIn("#issue-R-01", content)

    def test_finalize_rejects_unchecked_chains_and_wrong_causal_quotes_without_writing(self):
        review = self.prepare_review()
        original = self.prefill.read_bytes()
        flags = {"draft_extract": review["draft_extract"]}
        result, output = self.finish(flags)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("causal_review.chains", result.stderr)
        self.assertFalse(output.exists())
        evidence = review["causal_review"]["chains"][0]["evidence"][0]
        for quote in ("无可核引文。", "该引文不在原稿。"):
            with self.subTest(quote=quote):
                evidence["quote"] = quote
                result, output = self.finish({**flags, "causal_review": review["causal_review"]})
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("定稿引文回源失败", result.stderr)
                self.assertFalse(output.exists())
        self.assertEqual(self.prefill.read_bytes(), original)

    def test_finalize_preserves_edited_formal_issue_with_same_id(self):
        review = self.prepare_review()
        issue = review["issues"][0]
        issue.update(title="权 1 的试验批次待确认",
                     originals=[{"location": "说明书 [0003]", "quote": "大于滤孔的颗粒留在过滤件的入口侧。"}])
        action = {**review["actions"][0], "next": "向研发确认本次颗粒测试用的样机批次"}
        result, output = self.finish({
            "draft_extract": review["draft_extract"], "causal_review": review["causal_review"],
            "issues": [issue], "actions": [action],
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        final = json.loads(output.read_bytes())
        self.assertEqual((final["issues"], final["actions"]), ([issue], [action]))

    def test_finalize_refuses_dangling_or_customized_action_for_removed_issue(self):
        review = self.prepare_review()
        changes = {"draft_extract": review["draft_extract"], "causal_review": review["causal_review"]}
        review["actions"][0]["role"] = "研发工程师"
        result, output = self.finish({**changes, "actions": review["actions"]})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("actions", result.stderr)
        self.assertFalse(output.exists())
        review["figures"][0]["issues"] = [review["issues"][0]["id"]]
        result, output = self.finish({**changes, "figures": review["figures"]})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("figures", result.stderr)
        self.assertFalse(output.exists())

    def test_custom_clues_path_and_pair_rejects_a_different_snapshot_of_same_source(self):
        self.collect("1. 一种过滤座，含有座体。")
        custom = self.folder / "first.json"
        result = draft_command(self.draft, "--snapshot", self.snapshot, "--clues", custom)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.prefill.exists() or self.clues.exists())
        result = verify_pair(self.snapshot, custom)
        snapshot = json.loads(self.snapshot.read_bytes())
        self.assertEqual(result["source_sha256"], snapshot["source_sha256"])
        snapshot["parse_warnings"].append({"code": "example", "message": "同一原稿的另一份快照"})
        self.snapshot.write_bytes(json_bytes(snapshot))
        with self.assertRaisesRegex(ValueError, "指纹不匹配"):
            verify_pair(self.snapshot, custom)

    def test_snapshot_only_keeps_its_existing_output_contract(self):
        self.collect("1. 一种过滤座，包括座体。")
        result = draft_command(self.draft, "--snapshot", self.snapshot)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.clues.exists() or self.prefill.exists())

    def test_default_clues_conflict_does_not_write_other_outputs(self):
        self.collect("1. 一种过滤座，包括座体。")
        self.clues.write_bytes(b"existing")
        result = draft_command(self.draft, "--snapshot", self.snapshot, "--prefill", self.prefill)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("指定不同", result.stderr)
        self.assertEqual(self.clues.read_bytes(), b"existing")
        self.assertFalse(self.snapshot.exists() or self.prefill.exists())

    def test_io_failure_at_any_of_three_outputs_rolls_back_new_files(self):
        outputs = [self.snapshot, self.prefill, self.clues]
        original_open = Path.open
        for failing in outputs:
            with self.subTest(failing=failing):
                def fail_at_path(path, *args, **kwargs):
                    if path == failing:
                        raise OSError("test writer failure")
                    return original_open(path, *args, **kwargs)

                with patch.object(Path, "open", fail_at_path), self.assertRaisesRegex(OSError, "test writer"):
                    write_outputs(*[(output, b"data") for output in outputs])
                self.assertFalse(any(output.exists() for output in outputs))

    def test_numbered_graph_distinguishes_forward_missing_multiple_and_exact_cycles(self):
        clues = self.collect(
            "1. 一种过滤座，包括座体。",
            "2. 根据权利要求4所述的过滤座。",
            "3. 根据权利要求1或2所述的过滤座。",
            "4. 根据权利要求2所述的过滤座。",
            "5. 根据权利要求1或3所述的过滤座。",
            "6. 根据权利要求9所述的过滤座。",
            "7. 根据权利要求8所述的过滤座。",
            "8. 根据权利要求1所述的过滤座。",
            "9. 根据权利要求99所述的过滤座。",
            "10. 根据权利要求10所述的过滤座。",
        )
        self.assertTrue(clues["numbering_complete"])
        formal = {row["code"] for row in clues["formal_candidates"]}
        self.assertEqual(formal, {"reference_forward", "reference_missing", "multiple_depends_on_multiple",
                                  "reference_cycle"})
        cycles = findings(clues, "formal_candidates", "reference_cycle")[0]["affected"]
        self.assertEqual([row["path"] for row in cycles], [[2, 4, 2], [10, 10]])
        forward = findings(clues, "formal_candidates", "reference_forward")
        sixth = next(group["affected"][0] for group in forward if group["reference_target"] == 9)
        self.assertEqual(sixth["path"], [6, 9])
        self.assertIn("权利要求9所述", clues["sources"][sixth["sources"][0]]["quote"])

    def test_missing_or_duplicate_numbers_and_unparsed_join_are_parse_limitations(self):
        clues = self.collect(
            "1. 一种过滤座，包括座体。",
            "2. 根据权利要求4所述的过滤座。",
            "2. 根据权利要求1所述的过滤座。",
            "4. 根据权利要求第一项所述的过滤座。",
            "5. 根据权利要求99所述的过滤座。",
            "6. 根据权利要求1和4所述的过滤座。",
            "7. 根据权利要求8所述的过滤座。",
            "8. 根据权利要求7所述的过滤座。",
        )
        self.assertFalse(clues["numbering_complete"])
        self.assertFalse(clues["formal_candidates"])
        self.assertTrue({row["code"] for row in clues["limitations"]} >= {
            "reference_target_uncertain", "claim_number_duplicate", "claim_reference_uncertain",
            "reference_forward", "reference_cycle",
        })
        reference_errors = findings(clues, "limitations", "reference_target_uncertain")
        self.assertEqual([row["reference_target"] for row in reference_errors], [99])

    def test_clues_preserve_checked_paths_when_sibling_has_incomplete_projection(self):
        clues = self.collect(
            "1. 一种过滤座，包括座体。",
            "2. 根据权利要求任一在前项所述的过滤座。",
            "3. 根据权利要求1或2所述的过滤座，其中，所述过滤件可拆卸。",
        )
        entry = findings(clues, "wording_clues", "antecedent_text_unmatched")[0]["affected"][0]
        self.assertEqual(entry["missing_paths"], [[3, 1]])
        self.assertEqual(entry["checked_paths"], 1)
        self.assertFalse(entry["all_paths_checked"])
        omitted = findings(clues, "limitations", "path_parent_incomplete")[0]["affected"]
        self.assertEqual(omitted, [{"prefix": [3, 2], "checked_paths": 0}])

    def test_path_count_depth_and_unparsed_range_have_separate_limits(self):
        source = ["1. 一种过滤座，包括座体。"]
        source.extend(f"{n}. 根据权利要求1或{n-1}所述的过滤座。" for n in range(2, 89))
        source.append("89. 根据权利要求1至900任一项所述的过滤座。")
        source.append("90. 根据权利要求30或55或88所述的过滤座，其中，所述卡扣可拆卸。")
        source.append("91. 根据权利要求30或55或88或90所述的过滤座，其中，所述卡扣可拆卸。")
        clues = self.collect(*source)
        depth = findings(clues, "limitations", "path_depth_limit")
        self.assertTrue(any(row["first_omitted_path"][0] == 81 and len(row["first_omitted_path"]) == 81
                            for group in depth for row in group["affected"]))
        count = findings(clues, "limitations", "path_count_limit")
        self.assertTrue(any(row["prefix"] == [90, 88] and row["checked_paths"] > 0
                            for group in count for row in group["affected"]))
        ranges = findings(clues, "limitations", "reference_range_limit")[0]["affected"]
        self.assertEqual([(row["claim"], row["range"]) for row in ranges], [(89, [1, 900])])
        claims = findings(clues, "wording_clues", "antecedent_text_unmatched")[0]["affected"]
        self.assertEqual([row["checked_paths"] for row in claims], [128, 128])
        self.assertTrue(all(not row["all_paths_checked"] for row in claims))
        self.assertEqual(json_bytes(clues), json_bytes(self.collect(*source)))

    def test_long_draft_merges_shared_findings_and_uses_indexed_originals(self):
        draft = ["1. 一种过滤座，包括座体。"]
        draft.extend(f"{n}. 根据权利要求999所述的过滤座，优选约 {n} mm。" for n in range(2, 72))
        draft.extend(["## 说明书", "[0010] 10为座体。10为壳体。约束座体的周缘。"])
        clues = self.collect(*draft)
        missing = findings(clues, "formal_candidates", "reference_missing")
        self.assertEqual(len(missing), 1)
        self.assertEqual(len(missing[0]["affected"]), 70)
        wording = findings(clues, "wording_clues", "claim_wording")
        self.assertEqual({row["term"]: len(row["affected"]) for row in wording}, {"优选": 70, "约": 70})
        # Each long claim quote is stored once even when three clues cite it.
        self.assertEqual(len({item for group in wording for row in group["affected"] for item in row["sources"]}), 70)
        names = findings(clues, "wording_clues", "mark_names")[0]["affected"]
        self.assertEqual({row["name"] for row in names}, {"座体", "壳体"})
        for row in names:
            ref = clues["sources"][row["sources"][0]]
            self.assertIn(row["name"], ref["quote"])
            self.assertIn("[0010]", ref["location"])

    def test_a_b_antecedent_fixtures_change_only_the_affected_branch(self):
        results = []
        for suffix in ("a", "b"):
            snapshot = extract(ROOT / "evals" / "ab" / f"01-antecedent-{suffix}.md")
            clues = build_clues(snapshot, json_bytes(snapshot))
            self.assertFalse(clues["formal_candidates"])
            self.assertFalse(clues["limitations"])
            results.append(findings(clues, "wording_clues", "antecedent_text_unmatched"))
        a, b = results
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0]["term"], "过滤件")
        self.assertEqual(a[0]["affected"][0]["missing_paths"], [[3, 1]])
        self.assertEqual(a[0]["affected"][0]["checked_paths"], 2)
        self.assertFalse(b)

    def test_commercial_a_b_fixtures_preserve_the_comparison_controls(self):
        fixtures = ROOT / "evals" / "ab"
        left, right = [extract(fixtures / f"02-fasteners-{suffix}.md") for suffix in ("a", "b")]
        self.assertEqual(left["claims"], right["claims"])
        left_text, right_text = [snapshot["paragraphs"][-1]["text"] for snapshot in (left, right)]
        self.assertEqual(left_text, right_text)
        base, a, b = [extract(fixtures / f"03-revision-{suffix}.md") for suffix in ("base", "a", "b")]
        self.assertEqual(a["claims"][0]["body"].replace("所述滤件", "所述过滤件"), base["claims"][0]["body"])
        self.assertEqual(
            b["claims"][0]["body"].replace("第二支路汇入汇流腔之前的流道", "汇流腔下游的合流出口"),
            base["claims"][0]["body"],
        )
        self.assertEqual(claim_changes(base, a)[0][1]["status"], "修改")
        self.assertEqual(claim_changes(base, b)[0][1]["status"], "修改")

    def test_clean_draft_does_not_store_unused_quote_or_flag_ordinary_language(self):
        clues = self.collect(
            "1. 一种过滤座，包括座体和用于约束过滤片的固定座。",
            "2. 根据权利要求1所述的过滤座，包含盖板。",
        )
        self.assertEqual(clues["formal_candidates"], [])
        self.assertEqual(clues["limitations"], [])
        self.assertEqual(clues["wording_clues"], [])
        self.assertEqual(clues["sources"], {})
