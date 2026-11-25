"""Exercise the Schema 5 starter and the independent validation groups."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from render_review import validate
from schema_helper import find_errors, skeleton


def command(*args):
    return subprocess.run(
        [sys.executable, "-S", "-X", "utf8", "-B", str(ROOT / "scripts/schema_helper.py"), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8",
    )


class SchemaHelperTests(unittest.TestCase):
    def test_minimal_starter_passes_real_validation_and_remains_pending(self):
        result = command("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(validate(data), data)
        self.assertEqual(data["schema_version"], 5)
        self.assertEqual(data["figure_audit"]["status"], "partial")
        self.assertTrue(all(row["status"] == "missing" for row in data["coverage"]))
        self.assertEqual(data["causal_review"]["chains"][0]["status"], "gap")
        self.assertEqual(data["search"], [])

    def test_init_exclusive_write_and_scoped_cli_does_not_claim_full_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "starter.json"
            result = command("init", "--output", path)
            self.assertEqual(result.returncode, 0, result.stderr)
            old = path.read_bytes()
            self.assertEqual(command("init", "--output", path).returncode, 2)
            self.assertEqual(path.read_bytes(), old)
            result = command("validate", path, "--section", "figure_audit", "--section", "causal_review")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("整份记录仍需全量校验", result.stdout)
            self.assertEqual(command("validate", path).returncode, 0)

    def test_full_collects_independent_blocks_and_multiple_issue_paths(self):
        data = skeleton()
        data["issues"].append({**deepcopy(data["issues"][0]), "id": "R-02"})
        del data["issues"][0]["summary"]
        data["issues"][1]["edits"][0].pop("sync")
        data["causal_review"]["chains"][0].pop("evidence")
        data["figure_audit"]["views"][0]["page"] = "图件未登记的页"
        data["search"].append({"claim": "权1"})
        errors = find_errors(data)
        text = "\n".join(errors)
        for path in ("issues[1].summary", "issues[2].edits[1].sync", "causal_review.chains.C-01.evidence",
                     "figure_audit", "search[1].scope"):
            self.assertIn(path, text)
        self.assertEqual(find_errors(data), errors)

    def test_scope_uses_real_references_without_reading_unrelated_issue_details(self):
        path = ROOT / "examples/search-evidence-input.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(find_errors(data), [])
        data.pop("title")
        self.assertEqual(find_errors(data, ["search"]), [])
        data["search"][0]["comparisons"][0]["reference_id"] = "NO-SUCH-REFERENCE"
        scoped = find_errors(data, ["search"])
        self.assertTrue(any("search[1].comparisons[1].reference_id" in error for error in scoped), scoped)
        self.assertTrue(set(scoped).issubset(find_errors(data)))

    def test_search_scope_checks_focus_and_common_scope_together(self):
        data = json.loads((ROOT / "examples/search-evidence-input.json").read_text(encoding="utf-8"))
        data["search"][0]["focus"] = "填写每项独权的检索重点"
        data.pop("search_common", None)
        self.assertIn("search_common", "\n".join(find_errors(data, ["search"])))
        self.assertIn("search_common", "\n".join(find_errors(data)))

    def test_invalid_dependency_is_reported_without_traceback(self):
        data = skeleton()
        data["issues"] = [None]
        data["search"] = [None]
        data["references"] = [{"id": []}]
        errors = "\n".join(find_errors(data, ["figure_audit", "causal_review", "search"]))
        for path in ("issues[1]", "search[1]", "references[1].id"):
            self.assertIn(path, errors)

    def test_missing_required_blocks_and_invalid_amendment_fail(self):
        data = skeleton()
        data.pop("deliverables")
        self.assertIn("deliverables", "\n".join(find_errors(data)))
        data["amendment_options"] = [{"id": "A-1"}, None]
        scoped = "\n".join(find_errors(data, ["amendment_options"]))
        self.assertIn("amendment_options[1].title", scoped)
        self.assertIn("amendment_options[2]", scoped)

    def test_duplicate_json_keys_rejected_instead_of_last_write_winning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.json"
            path.write_text('{"schema_version": 5, "schema_version": 1}', encoding="utf-8")
            result = command("validate", path, "--section", "issues")
            self.assertEqual(result.returncode, 2)
            self.assertIn("JSON 字段重复", result.stderr)


    def test_source_and_snapshot_accept_nfkc_and_folded_whitespace(self):
        from extract_draft import extract, json_bytes

        seed = ROOT / "examples/seedling-box"
        data = json.loads((seed / "review.json").read_text(encoding="utf-8"))
        data["issues"][0]["originals"][0]["quote"] = "照度低于　４０\nlx 时开启补光灯。照度高于 ４０ lx 时关闭补光灯。"
        with tempfile.TemporaryDirectory() as tmp:
            review, snapshot = Path(tmp) / "review.json", Path(tmp) / "snapshot.json"
            review.write_text(json.dumps(data), encoding="utf-8")
            snapshot.write_bytes(json_bytes(extract(seed / "draft.md")))
            direct = command("validate", review, "--source", seed / "draft.md")
            cached = command("validate", review, "--snapshot", snapshot)
            self.assertEqual(direct.returncode, 0, direct.stderr)
            self.assertEqual(cached.returncode, 0, cached.stderr)
            self.assertEqual(direct.stdout, cached.stdout)
            self.assertIn("快照指纹未与实际原件重新比对", cached.stderr)
            rejected = command("validate", review, "--snapshot", snapshot, "--source", seed / "draft.md")
            self.assertEqual(rejected.returncode, 2)

    def test_quotes_collect_drift_and_wrong_locations_with_structural_error(self):
        seed = ROOT / "examples/seedling-box"
        data = json.loads((seed / "review.json").read_text(encoding="utf-8"))
        data["issues"][0]["originals"][0]["location"] = "说明书 [0017]"
        data["evidence"][0]["quote"] = data["evidence"][0]["quote"].replace("输出", "输入")
        data["evidence"][2]["claim"] = "权 1"
        data["issues"][0]["title"] = ""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = command("validate", path, "--source", seed / "draft.md")
        self.assertEqual(result.returncode, 2, result.stderr)
        for piece in ("issues[1].title", "issues[1].originals[1].quote", "原文存在但定位不符",
                      "[0018]", "evidence[1].quote", "原稿未连续命中", "evidence[3].quote", "权 2"):
            self.assertIn(piece, result.stderr)

    def test_quote_modes_and_old_invocations_keep_their_exit_contract(self):
        seed = ROOT / "examples/seedling-box"
        data = json.loads((seed / "review.json").read_text(encoding="utf-8"))
        data["issues"][0]["originals"][0]["quote"] = "轻微改变了原稿摘录。"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            old = command("validate", path)
            opts_only = command("validate", path, "--quote-mode", "warn")
            self.assertEqual((old.returncode, old.stdout, old.stderr), (0, opts_only.stdout, opts_only.stderr))
            self.assertEqual(opts_only.returncode, 0)
            explicit = ("--source", seed / "draft.md")
            self.assertEqual(command("validate", path, *explicit).returncode, 2)
            warn = command("validate", path, *explicit, "--quote-mode", "warn")
            self.assertEqual(warn.returncode, 0, warn.stderr)
            self.assertIn("原文校验警告：issues[1].originals[1].quote", warn.stderr)
            data["issues"][0]["title"] = ""
            path.write_text(json.dumps(data), encoding="utf-8")
            warn = command("validate", path, *explicit, "--quote-mode", "warn")
            self.assertEqual(warn.returncode, 2)
            self.assertIn("issues[1].title", warn.stderr)
            self.assertIn("原文校验警告", warn.stderr)

    def test_external_placeholders_and_both_kinds_of_paragraph_anchors(self):
        from extract_draft import extract
        from draft_quotes import check_review_quotes

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.txt"
            path.write_text("说明书\n[0012] 壳体设有缺失报警器。\n\n[0024] 内侧设有卡扣。", encoding="utf-8")
            source = extract(path)
        data = {"amendment_options": [{"sources": [
            {"kind": "description", "location": "第2段 [0012]", "quote": "壳体设有缺失报警器。"},
            {"kind": "description", "location": "[0002]", "quote": "壳体设有缺失报警器。"},
            {"kind": "description", "location": "第3段 [0012]", "quote": "壳体设有缺失报警器。"},
            {"kind": "description", "location": "对比文献 D1", "quote": "来自其他文献的文字"},
            {"kind": "claim", "location": "第99段", "quote": "原稿未取得。"},
            {"kind": "drawing", "location": "图 1", "quote": "图中可见内容"},
        ]}]}
        diagnostics, skipped = check_review_quotes(data, source, ["amendment_options"])
        self.assertEqual(len(diagnostics), 2, diagnostics)
        self.assertIn("第2段 [0012]", diagnostics[0])
        self.assertIn("sources[3]", diagnostics[1])
        self.assertEqual(len(skipped), 2)

    def test_explicit_claim_cannot_hit_a_neighbor_in_same_word_paragraph(self):
        from draft_quotes import DraftIndex, locations
        from extract_draft import derive, mark_paragraphs

        paragraphs = mark_paragraphs([("权利要求书", False),
                                      ("1. 一种壳体。\n2. 一种支架。", False),
                                      ("壳体具有底板。", False)])
        claims, _, _ = derive(paragraphs)
        snapshot = {"paragraphs": paragraphs, "claims": claims}
        index = DraftIndex(snapshot)
        self.assertIsNone(index.diagnose("一种壳体。", locations("权1 第2段")))
        wrong = index.diagnose("一种壳体。", locations("权2 第2段"))
        self.assertIn("定位不符", wrong)
        self.assertIn("权 1", wrong)


    def test_unscoped_duplicate_quote_must_be_located(self):
        from draft_quotes import DraftIndex, locations
        from extract_draft import derive, mark_paragraphs

        paragraphs = mark_paragraphs([("说明书", False), ("[0012] 同一段摘录。", False),
                                      ("[0013] 同一段摘录。", False)])
        claims, _, _ = derive(paragraphs)
        index = DraftIndex({"paragraphs": paragraphs, "claims": claims})
        warning = index.diagnose("同一段摘录。", locations(""))
        self.assertIn("多处连续命中", warning)
        self.assertIn("第2段 [0012]", warning)
        self.assertIn("第3段 [0013]", warning)
        self.assertIsNone(index.diagnose("同一段摘录。", locations("[0012]")))

    def test_numbered_physical_paragraphs_and_range_grammar(self):
        from draft_quotes import locations

        for syntax in ("P6", "P 6", "p6", "说明 P６", "参见P6"):
            with self.subTest(syntax=syntax):
                self.assertEqual(locations(syntax).paragraphs, (6,))
        for syntax in ("P1–7", "P1-P7", "P 1 — P 7"):
            with self.subTest(syntax=syntax):
                self.assertEqual(locations(syntax).paragraphs, tuple(range(1, 8)))
        self.assertEqual(locations("第 2 段、P2、P4 [0012] 权 3").paragraphs, (2, 4))
        for syntax in ("P-01", "P-1", "MPa", "IP2", "STEP1", "2P6", "P6mm", "条目_P6"):
            with self.subTest(syntax=syntax):
                self.assertFalse(locations(syntax).explicit)

    def test_invalid_physical_ranges_do_not_pass_by_global_matching(self):
        from draft_quotes import DraftIndex, locations
        from extract_draft import mark_paragraphs

        index = DraftIndex({"paragraphs": mark_paragraphs([("定位夹板可滑动。", False)]), "claims": []})
        for syntax in ("P7–1", "P1–501", "P0", "P1–999999999999999999"):
            with self.subTest(syntax=syntax):
                self.assertEqual(locations(syntax).paragraphs, ())
                self.assertIn("物理段号或范围无效", index.diagnose("定位夹板可滑动。", locations(syntax)))
        self.assertEqual(len(locations("P1–500").paragraphs), 500)

    def test_physical_anchor_reports_actual_moved_paragraph_through_cli(self):
        data = skeleton()
        data["issues"][0]["originals"][0].update(location="说明书 P6", quote="定位夹板可滑动。")
        with tempfile.TemporaryDirectory() as tmp:
            draft, review = Path(tmp) / "synthetic.txt", Path(tmp) / "review.json"
            source = ["说明书", *[f"[{n:04d}] 示例段落。" for n in range(1, 6)], "[0006] 定位夹板可滑动。"]
            draft.write_text("\n".join(source), encoding="utf-8")
            review.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            missed = command("validate", review, "--source", draft)
            self.assertEqual(missed.returncode, 2, missed.stderr)
            self.assertIn("原文存在但定位不符", missed.stderr)
            self.assertIn("第7段 [0006]", missed.stderr)
            data["issues"][0]["originals"][0]["location"] = "说明书 P1–7"
            review.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            result = command("validate", review, "--source", draft)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_cjk_normalization_keeps_latin_word_and_number_boundaries(self):
        from draft_quotes import DraftIndex, locations
        from extract_draft import mark_paragraphs

        index = DraftIndex({"paragraphs": mark_paragraphs([
            ("夹板安装\n于基架，\n用于测量。", False),
            ("Rating: ４０ \n lx. Claim \n 1 covers a guide.", False),
        ]), "claims": []})
        self.assertIsNone(index.diagnose("夹板安装于基架，用于测量。", locations("P1")))
        self.assertIsNone(index.diagnose("Rating: 40 lx. Claim 1 covers a guide.", locations("P2")))
        for quote in ("40lx", "Claim1", "guide.", "a  guide."):
            with self.subTest(quote=quote):
                diagnosis = index.diagnose(quote, locations("P2"))
                if quote in ("40lx", "Claim1"):
                    self.assertIn("未连续命中", diagnosis)
                else:
                    self.assertIsNone(diagnosis)

    def test_cjk_quote_across_anchored_claim_segments_requires_continuity(self):
        from draft_quotes import DraftIndex, locations
        from extract_draft import derive, mark_paragraphs

        paragraphs = mark_paragraphs([("1. 一种夹具，包括夹板；", False), ("所述夹板设有横槽，", False),
                                      ("其底部设有测量孔。", False), ("说明书", False)])
        claims, _, _ = derive(paragraphs)
        index = DraftIndex({"paragraphs": paragraphs, "claims": claims})
        quote = "所述夹板设有横槽，其底部设有测量孔。"
        self.assertIsNone(index.diagnose(quote, locations("权1 P2-P3")))
        self.assertIsNone(index.diagnose(quote, locations("P2–3")))
        self.assertIn("定位不符", index.diagnose(quote, locations("权1 P1、P3")))
