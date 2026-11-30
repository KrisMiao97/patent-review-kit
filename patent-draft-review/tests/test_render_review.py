"""Portable data/component regressions. Run from the Skill root with unittest."""
import base64
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render_review as r
from report_static import validate_report_html


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.ids, self.links, self.tags = [], [], []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.links.append(attrs["href"][1:])


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "tests/fixtures/legacy-input.json").read_text(encoding="utf8"))
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)

    def render(self, data=None):
        return r.render(r.validate(data or self.data), self.path)

    def test_fragments_and_unique_ids(self):
        doc = Document(self.render())
        self.assertEqual(len(doc.ids), len(set(doc.ids)))
        self.assertFalse(set(doc.links) - set(doc.ids))

    def test_static_delivery_rejects_broken_links_and_truncated_images(self):
        source = self.render()
        validate_report_html(source, self.data)
        broken = source.replace('id="edit-EX-01"', 'id="wrong-target"')
        with self.assertRaisesRegex(ValueError, "HTML 关键阅读路径缺少目标：edit-EX-01"):
            validate_report_html(broken, self.data)
        payload = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        corrupt = source.replace("</body>", f'<img src="data:image/png;base64,{payload}"></body>')
        with self.assertRaisesRegex(ValueError, "内嵌 PNG/JPEG 数据无效"):
            validate_report_html(corrupt, self.data)

    def test_two_modes_require_grounded_drawings(self):
        from report_guide import guide_modes, figure_ids
        images = {"a.png": {"label": "说明书附图 2/8（图 3、图 4）"},
                  "b.png": {"label": "说明书附图 5/8（图 7、图 8）"}}
        self.assertEqual(figure_ids(images["a.png"]["label"]), {"3", "4"})
        conditions = [dict(condition="第一模式", source="图 4", behavior="机构闭合。"),
                      dict(condition="第二模式", source="图 7", behavior="机构打开。")]
        self.assertEqual([m["figure"] for m in guide_modes({"conditions": conditions}, images)], ["a.png","b.png"])
        self.assertEqual(guide_modes({"conditions": conditions[:1]}, images), [])
        self.assertEqual(guide_modes({"conditions": conditions + [dict(condition="清洁模式", source="无图", behavior="手动。")]}, images), [])
        explicit = [dict(label="闭合", text="机构闭合。", figure="a.png"),
                    dict(label="打开", text="机构打开。", figure="b.png")]
        self.assertEqual(guide_modes({"mechanism_summary": {"modes": explicit}}, images), explicit)
        self.data["mechanism_summary"] = dict(purpose="容器保护样件。", steps=["进入。","闭合。","打开。"],
                                             claim_scope="权 1 限定可开合机构。", modes=explicit)
        with self.assertRaisesRegex(ValueError, "必须引用已有附图"):
            self.render()

    def test_claim_source_digest_paths_and_problem_headings(self):
        from report_guide import claim_texts
        hashed = "a" * 64
        snapshot = {"source_sha256": hashed, "claims": [{"number":1, "text":"原稿中的完整权项。"}]}
        (self.path / "原稿快照.json").write_text(json.dumps(snapshot), encoding="utf8")
        self.assertEqual(claim_texts({"source_sha256": "b" * 64}, self.path), {})
        self.assertEqual(claim_texts({"source_sha256": hashed}, self.path)["权 1"], "原稿中的完整权项。")
        for path in ("1 → 7 → 10", "10 → 7 → 1"):
            row = {"claim":"权 10", "path":path, "kind":"dependent"}
            self.assertEqual(r.claim_kind(row),"从权 · 引权 7")
        self.assertFalse(r.claim_subject({"summary":"PDF 第 2 页。抽取候选，待原文复核。"}))
        self.assertEqual(r.problem_title({"short_title":"参数一致性","title":"风速流量数值矛盾"}),"风速流量数值矛盾")

    def test_core_excerpts_leave_full_source_in_peer(self):
        quote = "一个有范围条件的完整原句。" * 20
        self.data["issues"][0]["originals"][0]["quote"] = quote
        result = self.render()
        core = result.split('id="core-EX-01"',1)[1].split("</details>",1)[0]
        self.assertNotIn(quote,core)
        self.assertIn("…",core)
        self.assertIn(quote,result.split('id="original-EX-01"',1)[1])

    def test_registered_images_cannot_be_replaced_by_preview_duplicates(self):
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5c8AAAAASUVORK5CYII=")
        self.data["drawing_pages"] = []
        for name in ("a.png", "b.png"):
            (self.path / name).write_bytes(png)
            self.data["drawing_pages"].append(dict(file=name,label=name,source="测试来源"))
        source = self.render()
        validate_report_html(source,self.data)
        corrupt = source.replace('data-drawing-file="b.png"', 'data-drawing-file="a.png"')
        with self.assertRaisesRegex(ValueError, "登记清单"):
            validate_report_html(corrupt,self.data)

    def test_coverage_links_only_to_existing_issues(self):
        doc = Document(self.render())
        actual = [attrs["href"] for tag, attrs in doc.tags
                  if tag == "a" and attrs.get("class") == "section-link"]
        self.assertEqual(actual, ["#issue-EX-01"])
        self.assertIn('data-coverage-section="abstract"', self.render())

    def test_counts_follow_relationships_in_both_outputs(self):
        self.data["figures"] = [dict(figure="图 8", page="无页码示例", visual_status="unread", observation="未核读", issues=["EX-01"])]
        output = self.render()
        self.assertEqual(output.count("1 条权项对照 · 1 条附图记录"), 1)
        self.assertNotIn('id="related-EX-02"', output)
        self.data["evidence"][0]["issues"] = ["EX-02"]
        output = self.render()
        self.assertEqual(output.count("0 条权项对照 · 1 条附图记录"), 1)
        self.assertEqual(output.count("1 条权项对照 · 0 条附图记录"), 1)

    def test_summary_does_not_repeat_technical_points(self):
        self.data["claim_index"][1]["summary"] = "仅供此路径显示的独有技术要点。"
        source = self.render()
        self.assertEqual(source.count("仅供此路径显示的独有技术要点。"), 1)
        self.assertIn('aria-label="EX-01 开启阈值的等值动作待确认"', source)

    def test_legal_sources_no_empty_list(self):
        source = self.render()
        self.assertNotIn("<ul></ul>", source)
        self.assertTrue(any(tag == "div" and "legal" in attrs.get("class", "").split()
                            for tag, attrs in Document(source).tags))
        self.assertLess(source.index('id="edit-EX-01"'), source.index('id="law-EX-01"'))

    def test_claim_index_merges_four_sources_in_order_with_titles(self):
        issue = self.data["issues"][0]
        assignments = {
            "R-01": {"title": "开启 阈值应校核。额外"},
            "R-03": {"section": "search", "short_title": "新颖性 <待核>"},
            "R-09": {},
            "R-10": {"claims": ["权1"], "originals": [{"location": "权 2：出处"}]},
            "R-12": {"originals": [{"location": "权 1：具体限定，提到权 2"}]},
            "R-13": {"originals": [{"location": "说明书，背景提及权 1"}]},
            "R-14": {"originals": [{"location": "权 10：不同的权项"}]},
            "R-15": {"originals": [{"location": "权 1、权 2：并列出处"}]},
            "R-16": {"claims": [], "originals": [{"location": "权 1：不采用回退"}]},
            "R-17": {"section": "search"},
            "R-18": {"section": "search", "claims": ["权 1"]},
        }
        self.data["issues"] = [{**issue, "id": id, "originals": [], **fields} for id, fields in assignments.items()]
        self.data["evidence"] = [{"claim": "权 1", "issues": ["R-01", "MISSING"]}]
        self.data["search"][0]["issues"] = ["R-03", "R-01", "MISSING"]
        self.data["causal_review"] = {
            "targets": [{"id": "T1", "claim": "权 1", "kind": "independent"}],
            "chains": [{"target_id": "T1", "issues": ["R-09", "R-03", "MISSING"]}],
        }
        source = r.claim_index(self.data)
        links = [a["href"] for _, a in Document(source).tags if a.get("class") == "claim-issue-pill"]
        self.assertEqual(links, [f"#issue-{id}" for id in ("R-01", "R-03", "R-17", "R-18", "R-09", "R-10", "R-12")])
        self.assertIn(">R-01</a>", source)
        self.assertIn(">R-03</a>", source)
        self.assertIn("归属推定", source)
        self.assertIn("#issue-R-17", source)

    def test_claim_index_does_not_guess_in_a_multi_independent_report(self):
        self.data["claim_index"][1]["claim_type"] = "independent"
        issue = self.data["issues"][1]
        issue["section"] = "search"
        issue["originals"][0]["location"] = "检索记录：共同范围"
        source = r.claim_index(self.data)
        self.assertIn("未能归入所列权项的检索意见", source)
        self.assertIn('href="#issue-EX-02"', source)
        self.assertNotIn("归属推定", source)

    def test_claim_issue_pill_shows_only_the_number_with_accessible_full_title(self):
        title = "开启阈值的等值动作待确认"
        source = r.claim_issue_pill({"id": "R-01", "title": title, "short_title": "人工标题"}, inferred=True)
        self.assertIn('>R-01</a>', source)
        self.assertIn(f'title="{title} · 归属推定"', source)
        self.assertIn(f'aria-label="R-01 {title} · 归属推定"', source)
        self.assertNotIn("人工标题", source)

    def test_intro_and_high_priority_order_follow_the_action_queue(self):
        self.data["case_intro"] = ["这是一个配有传感器的装置。", "它根据传感器信号开启。"]
        second = self.data["issues"][1]
        second.update(priority="high", status="pending")
        prior_action = self.data["actions"][0]
        self.data["actions"] = [{**prior_action, "issue":second["id"]}, prior_action]
        source = self.render()
        self.assertLess(source.index("这是一个配有传感器的装置。"), source.index('id="priority-title"'))
        high = source.split('data-group="high"', 1)[1]
        self.assertLess(high.index(f'id="issue-{second["id"]}"'), high.index('id="issue-EX-01"'))
        self.data["case_intro"].pop()
        with self.assertRaisesRegex(ValueError, "case_intro"):
            self.render()

    def test_full_evidence_matrix_retains_closed_native_disclosure(self):
        source = self.render()
        doc = Document(source)
        panel = next(attrs for tag, attrs in doc.tags if tag == "details" and attrs.get("id") == "evidence")
        self.assertNotIn("open", panel)
        self.assertIn("print-expand", panel["class"].split())
        self.assertIn("权项特征逐条对照表", source)
        self.assertIn('id="evidence-record-1"', source)

    def test_metadata_moves_to_closed_appendix(self):
        legacy = "中国发明申请公开文本。" + "法律状态和送达记录有待原案核查。" * 4
        source = self.render()
        self.assertNotIn("<dt>文本性质</dt>", source)
        self.data["meta"] += [
            {"label": "法域与文本", "text": legacy},
            {"label": "文本性质", "text": "申请文本"},
        ]
        source = self.render()
        header = source.split("<header", 1)[1].split("</header>", 1)[0]
        self.assertNotIn("文本性质", header)
        self.assertNotIn("人工复核", header)
        self.assertNotIn("权利预警", header)
        archive = source.split('id="case-files"', 1)[1]
        self.assertIn(f"<dt>法域与文本</dt><dd>{legacy}</dd>", archive)
        self.assertIn("<dt>文本性质</dt><dd>申请文本</dd>", archive)
        self.assertIn("<dt>人工复核</dt>", archive)
        self.assertTrue(any(tag == "details" and attrs.get("id") == "case-files" and "open" not in attrs
                            for tag, attrs in Document(source).tags))

    def test_explicit_warning_and_original_full_boundary(self):
        long_warning = "权利基础待逐项比对。" * 11 + "须核对有效文本。"
        self.data["meta"].append({"label": "权利基础提示", "text": long_warning})
        self.data["rights_alert"] = "第三方记录待核，登记簿尚未取得。"
        source = self.render()
        header = source.split("<header", 1)[1].split("</header>", 1)[0]
        self.assertEqual(header.count('class="hero-warning"'), 1)
        self.assertIn(self.data["rights_alert"], header)
        self.assertNotIn(long_warning, header)
        self.assertIn(long_warning, source)
        self.assertLess(source.index('<nav class="navigation"'), source.index('id="guide"'))
        self.assertLess(source.index('id="guide"'), source.index('id="priority-title"'))
        validate_report_html(source, self.data)

    def test_issue_decision_and_two_native_evidence_drawers(self):
        item = self.data["issues"][0]
        item["decision"] = {
            "title": "阈值动作待核",
            "conclusion": "等值动作未明，无法确认运行边界。",
            "causal": "稳定运行 → 阈值控制 → 等值动作未写",
            "gaps": [{"label": "等值", "text": "需确认是否延续前态"}],
            "next": "请研发核对阈值点动作。",
        }
        source = self.render()
        card = source.split('id="issue-EX-01"', 1)[1].split('</article>', 1)[0]
        self.assertIn("阈值动作待核", card)
        self.assertIn("等值动作未明，无法确认运行边界。", card)
        self.assertIn("<strong>等值</strong>", card)
        self.assertIn("请研发核对阈值点动作", card)
        self.assertNotIn("稳定运行 → 阈值控制 → 等值动作未写", card.split('class="issue-evidence', 1)[0])
        self.assertIn("稳定运行 → 阈值控制 → 等值动作未写", card.split('class="issue-evidence', 1)[1])
        self.assertIn('class="issue-evidence print-expand peer"', card)
        self.assertIn('class="issue-edits print-expand peer"', card)
        self.assertNotIn('class="issue-jumps"', card)
        self.assertIn('class="issue-fold print-expand"', source)
        validate_report_html(source, self.data)

    def test_decision_budget_allows_natural_sentences_and_limits_visible_text(self):
        decision = dict(title="题" * 38, conclusion="甲" * 100,
                        gaps=[{"label": "条件", "text": "需要完整说明条件。"}], next="请研发核对。")
        self.data["issues"][0]["decision"] = decision
        self.render()
        decision["title"] = "题" * 39
        with self.assertRaisesRegex(ValueError, r"decision.title"):
            self.render()
        decision.update(title="题" * 38, conclusion="甲" * 101)
        with self.assertRaisesRegex(ValueError, r"decision.conclusion"):
            self.render()
        decision.update(conclusion="甲" * 100, next="乙" * 100,
                        gaps=[{"label": "条件", "text": "需" * 60}] * 3)
        with self.assertRaisesRegex(ValueError, "总量最多 420"):
            self.render()

    def test_visible_assignment_uses_three_labels_and_queue_columns(self):
        item = self.data["issues"][0]
        item["decision"] = {
            "title": "遇到阈值边界时没有写清楚怎么动作", "conclusion": "动作条件没有写清。",
            "gaps": [{"label": "阈值", "text": "需要研发核对。"}], "next": "请研发补一张阈值表。",
            "area": "technical", "role": "engineering",
        }
        source = self.render()
        card = source.split('id="issue-EX-01"', 1)[1].split('</article>', 1)[0]
        bar = card.split('class="issue-meta"', 1)[1].split('class="issue-number"', 1)[0]
        for label in ("技术方案缺口", r.PRIORITY[item["priority"]], "研发确认"):
            self.assertIn(label, bar)
        self.assertIn('class="issue-summary"', card)
        self.assertIn('class="issue-next"', card)
        self.assertIn("处理建议", card)
        item["decision"].pop("role")
        self.assertIn(self.data["actions"][0]["role"], self.render())
        item["decision"]["role"] = "other"
        with self.assertRaisesRegex(ValueError, r"decision.role"):
            self.render()
        item["decision"]["role"] = "engineering"
        item["decision"]["area"] = "custom"
        with self.assertRaisesRegex(ValueError, r"decision.area"):
            self.render()

    def test_visible_mechanism_validates_three_steps_and_existing_image(self):
        self.data["mechanism_summary"] = {
            "purpose": "装置把仪器盖起来。", "steps": ["接收指令。", "读取信号。", "决定是否开罩。"],
            "claim_scope": "权 1 写的是罩体和传感器的配合。", "figure": "missing.png",
        }
        with self.assertRaisesRegex(ValueError, "必须引用已有附图"):
            self.render()
        self.data["mechanism_summary"].pop("figure")
        source = self.render()
        self.assertLess(source.index('id="mechanism"'), source.index('id="priority-title"'))
        self.assertIn("独权核心保护什么", source)
        self.assertEqual(source.count('id="mechanism"'), 1)
        self.data["mechanism_summary"]["steps"].pop()
        with self.assertRaisesRegex(ValueError, "须提供三步"):
            self.render()

    def search_summary(self, data=None):
        data = copy.deepcopy(data or self.data)
        # Exercise the detailed presentation rather than the all-unsearched card.
        if not data.get("references") and all(
                row[key]["status"] == "not_run" for row in data["search"] for key, _ in r.SEARCH_COLUMNS):
            for row in data["search"]:
                row["novelty"]["status"] = "partial"
        source = self.render(data)
        validate_report_html(source, data)
        card, rest = source.split('<div class="answer">', 1)[1].split(
            '<div class="table-wrap search-summary">', 1)
        return card, rest.split('id="search-full"', 1)[0]

    def test_single_independent_claim_uses_unassigned_search_decision(self):
        issue = self.data["issues"][1]
        conclusion = "仅核读两篇引证的部分内容，不能评价完整组合。"
        issue.update(section="search", decision=dict(title="完整组合尚未核清", conclusion=conclusion,
                     gaps=[dict(label="待核", text="完整组合")], next="补齐逐特征对比。"))
        for has_index in (True, False):
            with self.subTest(has_claim_index=has_index):
                data = copy.deepcopy(self.data)
                if not has_index:
                    data.pop("claim_index")
                card, summary = self.search_summary(data)
                self.assertIn(f'<p class="answer-conclusion">{conclusion}</p>', card)
                self.assertNotIn('class="answer-list"', card)
                self.assertIn('href="#issue-EX-02"', summary)
                self.assertIn('href="#search-1"', summary)

    def test_explicit_search_decision_precedes_inference(self):
        self.data["evidence"][0]["issues"] = []
        inferred, explicit = self.data["issues"]
        for item, conclusion in ((inferred, "由唯一独权推定的检索意见。"),
                                 (explicit, "已明确关联的检索意见。")):
            item.update(section="search", decision=dict(title="待核完整组合", conclusion=conclusion,
                        gaps=[dict(label="待核", text="完整组合")], next="补齐核查记录。"))
        for link in ("claims", "search_issues"):
            with self.subTest(link=link):
                data = copy.deepcopy(self.data)
                if link == "claims":
                    data["issues"][1]["claims"] = ["权1"]
                else:
                    data["search"][0]["issues"] = ["EX-02"]
                related, _ = r.claim_issue_index(data, {item["id"]: item for item in data["issues"]})
                self.assertIs(related["权 1"]["EX-01"], True)
                self.assertIs(related["权 1"]["EX-02"], False)
                card, summary = self.search_summary(data)
                self.assertIn("已明确关联的检索意见。", card)
                self.assertNotIn("由唯一独权推定的检索意见。", card)
                self.assertIn('href="#issue-EX-02"', summary)
                self.assertNotIn('href="#issue-EX-01"', summary)

    def test_search_fallback_preserves_both_dimension_boundaries(self):
        row = self.data["search"][0]
        lead = "仅列入已取得的样例材料，逐项记录证据。 " * 8
        row["novelty"]["basis"] = lead + "不能给出新颖性结论。"
        row["inventiveness"]["basis"] = lead + "不能给出创造性结论。"
        card, summary = self.search_summary()
        self.assertIn('<ul class="answer-list">', card)
        self.assertIn('<li><h4>新颖性 <span class="chip warn">部分核查</span></h4>', card)
        self.assertIn('<li><h4>创造性 <span class="chip neutral">未执行</span></h4>', card)
        for dim in ("novelty", "inventiveness"):
            self.assertIn(row[dim]["basis"], card)
        self.assertNotIn("\u3000", card)
        self.assertNotIn("…", card)
        self.assertIn(">检索范围</th>", summary)
        self.assertNotIn(">待核问题</th>", summary)
        self.assertIn(r.reading_text(row["scope"]), summary)
        self.assertIn('新颖性 <span class="chip warn">部分核查</span>', summary)
        self.assertIn('创造性 <span class="chip neutral">未执行</span>', summary)
        self.assertNotIn("不能给出", summary)
        self.assertIn('href="#search-1"', summary)

    def test_search_reference_only_decision_uses_fallback_and_focus_header(self):
        issue = self.data["issues"][1]
        issue.update(section="search", claims=["权 1"],
                     decision=dict(title="待核完整组合", conclusion="详情见核查记录。",
                                   gaps=[dict(label="待核", text="完整组合")], next="补齐核查记录。"))
        row = self.data["search"][0]
        row["focus"] = "引证是否公开完整特征组合？"
        self.data["search_common"] = "仅核读提供的材料。"
        card, summary = self.search_summary()
        self.assertIn('class="answer-list"', card)
        self.assertNotIn("详情见核查记录", card)
        self.assertIn(">待核问题</th>", summary)
        self.assertIn(row["focus"], summary)
        self.assertNotIn(row["scope"], summary)
        self.assertIn('href="#issue-EX-02"', summary)

    def test_search_distinguishes_judgments_for_multiple_claims(self):
        first = self.data["search"][0]
        second = {**copy.deepcopy(first), "claim": "权 3"}
        self.data["search"].append(second)
        second["novelty"]["basis"] = "第三项权利要求尚未核查。"
        card, summary = self.search_summary()
        self.assertEqual(card.count('class="answer-claim"'), 2)
        self.assertIn('<h4>权 1</h4>', card)
        self.assertIn('<h4>权 3</h4>', card)
        self.assertIn(second["novelty"]["basis"], card)
        self.assertIn('href="#search-3"', summary)

    def test_excerpt_marks_omitted_sentences_without_joining_punctuation(self):
        self.assertEqual(r.excerpt("甲乙。丙丁戊己。", 5), "甲乙。 …")
        self.assertEqual(r.excerpt("甲乙。", 3), "甲乙。")
        self.assertEqual(r.excerpt("甲乙丙丁", 3), "甲乙丙…")

    def test_search_summary_accepts_schema_1_through_5(self):
        example = json.loads((ROOT / "examples/search-evidence-input.json").read_text(encoding="utf8"))
        for version in range(1, 6):
            with self.subTest(version=version):
                data = copy.deepcopy(self.data if version < 4 else example)
                data["schema_version"] = version
                if version == 1:
                    for issue in data["issues"]:
                        issue["location"] = issue["originals"][0]["location"]
                        issue["reference_fix"] = issue["edits"][0]["operation"]
                card, summary = self.search_summary(data)
                self.assertIn("本轮判断", card)
                self.assertIn("新颖性", summary)
                self.assertIn("创造性", summary)
                self.assertIn('href="#search-1"', summary)

    def test_search_judgment_keeps_full_text_and_deep_link(self):
        short = "短论证" + "短" * 137
        boundary = "待取得原文并核对公开日期。" * 8
        long = boundary + "核对候选文献是否公开全部限定" * 4 + "论证末尾原文。"
        self.data["search"][0]["novelty"].update(basis=long, status="partial")
        self.data["search"][0]["inventiveness"]["basis"] = short
        self.data["search"][0]["scope"] = "仅核查已经取得的候选全文。"
        self.data["search"][0]["focus"] = "防护罩开关方式"
        self.data["search_common"] = "本轮以已取得的候选文献为限。"
        source = self.render()
        validate_report_html(source, self.data)
        self.assertIn(f'<p class="copy" id="search-basis-1-novelty" tabindex="-1">{long}</p>', source)
        self.assertNotIn("search-basis-preview", source.split("</style>", 1)[1])
        overview, search_details = source.split('id="search-full"', 1)
        self.assertEqual(search_details.count(long), 1)
        self.assertEqual(overview.count(long), 1)
        self.assertIn(short, search_details)
        self.assertIn("防护罩开关方式", overview)
        self.assertIn("仅核查已经取得的候选全文。", search_details)
        self.assertIn(r.SEARCH_HISTORY_NOTE, search_details)
        self.assertNotIn("search-basis-1-inventiveness", source)
        self.assertTrue(all("print-expand" in attrs["class"].split()
                            for tag, attrs in Document(source).tags
                            if tag == "details" and attrs["class"] not in {"drawing-zoom", "search-tool-note"}))

    def test_search_tool_note_matches_incomplete_search(self):
        reviewed = json.loads((ROOT / "examples/search-evidence-input.json").read_text(encoding="utf8"))
        partial = copy.deepcopy(reviewed)
        partial["search"][0]["inventiveness"]["status"] = "partial"
        next(row for row in partial["coverage"] if row["section"] == "search")["status"] = "partial"
        partial["gaps"].append({"section": "search", "note": "创造性检索仍有待核内容。"})
        urls = [
            "https://app-u.jingsocial.com/surl/dcbC6k7e",
            "https://open.zhihuiya.com/devportal/guides/mcp-installation",
        ]
        cases = [("not_run", self.data, True), ("partial", partial, True), ("reviewed", reviewed, False),
                 ("empty", {**self.data, "search": []}, False)]
        for name, data, expected in cases:
            with self.subTest(status=name):
                source = self.render(data)
                validate_report_html(source, data)
                footnotes = [attrs for tag, attrs in Document(source).tags
                             if tag == "details" and attrs.get("class") == "search-tool-note"]
                if not expected:
                    self.assertEqual(footnotes, [])
                    self.assertTrue(all(url not in source for url in urls))
                    continue
                self.assertEqual(footnotes, [{"class": "search-tool-note"}])
                prior = source.split('<section id="prior"', 1)[1].split("</section>", 1)[0]
                before, after = prior.split('<details class="search-tool-note">', 1)
                body, records = after.split('</ol></details>', 1)
                self.assertIn('class="answer', before)
                self.assertNotIn('id="search-sources"', before)
                self.assertIn('id="search-sources"', records)
                links = [attrs for tag, attrs in Document(body).tags if tag == "a"]
                self.assertEqual(links, [{"href": url, "target": "_blank", "rel": "noopener noreferrer"}
                                         for url in urls])
                self.assertEqual(body.count("<li>"), 3)
                self.assertIn("申请智慧芽 MCP 积分（推广链接）", body)
                self.assertIn("用智慧芽补查本案现有技术", body)

    def test_no_search_evidence_uses_one_neutral_card_and_live_anchors(self):
        report = self.render()
        prior = report.split('<section id="prior"', 1)[1].split("</section>", 1)[0]
        self.assertIn('class="answer search-unrun"', prior)
        self.assertIn('id="search-1"', prior)
        self.assertIn("对比文献：0 篇", prior)
        self.assertNotIn("search-summary", prior)
        self.assertNotIn("search-judgments", prior)
        self.assertEqual(prior.count("未执行</span>"), 2)
        self.assertEqual(prior.count('id="search-1"'), 1)
        self.assertIn('class="search-tool-note"', prior)
        self.assertLess(prior.index('class="search-tool-note"'), prior.index('id="search-full"'))

    def test_claim_index_uses_lines_or_folds_according_to_available_text(self):
        source = self.render()
        parsed = Document(source)
        self.assertTrue(any(tag == "div" and attrs.get("id") == "claim-text-1"
                            and attrs.get("class") == "claim-index-line" for tag, attrs in parsed.tags))
        self.assertIn('<h3 id="delivery-title">范围与交付</h3>', source)
        source = r.claim_index(self.data, texts={"权 1": "权项原文。", "权 2": "本轮未提供该项全文。"})
        self.assertIn('<details class="review-extra print-expand" id="claim-text-1"', source)
        self.assertIn('<div class="claim-index-line" id="claim-text-2"', source)
        self.assertIn('class="icon icon-chevron"', source)

    def test_small_issue_sets_have_no_controls(self):
        self.data["issues"][1]["priority"] = self.data["issues"][0]["priority"]
        self.assertNotIn('<div class="issue-controls"', self.render())
        self.data["issues"][0]["id"] = "EX-01"
        self.data["issues"].pop()
        self.assertNotIn('<div class="issue-controls"', self.render())

    def test_incomplete_search_checks_each_dimension_and_record(self):
        reviewed = {"novelty": {"status": "reviewed"}, "inventiveness": {"status": "reviewed"}}
        self.assertFalse(r.has_incomplete_search({}))
        self.assertFalse(r.has_incomplete_search({"search": [reviewed, reviewed]}))
        for dimension, _ in r.SEARCH_COLUMNS:
            for status in ("partial", "not_run"):
                with self.subTest(dimension=dimension, status=status):
                    pending = {**reviewed, dimension: {"status": status}}
                    self.assertTrue(r.has_incomplete_search({"search": [reviewed, pending]}))

    def test_search_tool_note_print_rule(self):
        stylesheet = (ROOT / "assets/review-report.css").read_text(encoding="utf8")
        self.assertRegex(stylesheet, r"@media print\s*\{\s*\.search-tool-note\s*\{\s*"
                                    r"display:\s*none\s*!important;\s*\}")

    def test_cli_reminds_only_after_successful_unfinished_search(self):
        reviewed = json.loads((ROOT / "examples/search-evidence-input.json").read_text(encoding="utf8"))
        partial = copy.deepcopy(reviewed)
        partial["search"][0]["inventiveness"]["status"] = "partial"
        next(row for row in partial["coverage"] if row["section"] == "search")["status"] = "partial"
        partial["gaps"].append({"section": "search", "note": "创造性检索仍有待核内容。"})
        cases = [("not_run", self.data, True), ("partial", partial, True), ("reviewed", reviewed, False),
                 ("empty", {**self.data, "search": []}, False)]
        for name, payload, reminder in cases:
            with self.subTest(status=name):
                source = self.path / "review.json"
                destination = self.path / f"report-{name}.html"
                source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf8")
                command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/render_review.py"),
                           str(source), "--output", str(destination)]
                run = subprocess.run(command, capture_output=True, encoding="utf8")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout.splitlines().count(r.FINAL_REPLY_REMINDER), int(reminder))
                report = destination.read_text(encoding="utf8")
                self.assertNotIn(r.FINAL_REPLY_REMINDER, report)
                self.assertEqual('class="search-tool-note"' in report, reminder)
                retry = subprocess.run(command, capture_output=True, encoding="utf8")
                self.assertEqual(retry.returncode, 2)
                self.assertNotIn(r.FINAL_REPLY_REMINDER, retry.stdout)

    def test_empty_report_and_optional_sections(self):
        for key in ("issues", "actions", "evidence", "figures", "search", "conditions", "claim_index", "technology"):
            self.data[key] = []
        source = self.render()
        doc = Document(source)
        self.assertIn("guide", doc.ids)
        self.assertIn("mechanism", doc.ids)
        self.assertNotIn("conditions", doc.ids)
        self.assertNotIn("claim-overview", doc.ids)
        self.assertFalse(set(doc.links) - set(doc.ids))
        self.assertIn("本轮未单列审核意见", source)

    def test_priority_pills_replace_the_issue_toolbar(self):
        source = self.render()
        issue = source.split('id="issues"', 1)[1].split('</section>', 1)[0]
        parsed = Document(issue)
        self.assertNotIn("<select", issue)
        self.assertNotIn("<input", issue)
        self.assertEqual([attrs["data-priority-filter"] for tag, attrs in parsed.tags if "data-priority-filter" in attrs],
                         ["", "medium", "low"])
        self.assertIn(">全部 2</button>", issue)
        self.assertIn("展开全部意见", issue)

    def test_single_status_is_explained_in_archive(self):
        self.data["issues"][1]["status"] = "pending"
        source = self.render()
        self.assertIn('处理进度均为“待确认”', source.split('id="case-files"', 1)[1])

    def test_safe_text_and_plain_originals(self):
        quote = '<script>alert("x")</script> $title A & B 权 123'
        self.data["issues"][0]["originals"][0]["quote"] = quote
        source = self.render()
        self.assertNotIn('<script>alert', source)
        self.assertIn(r.e(quote), source)
        self.assertIn('$title', source)

    def test_invalid_relations(self):
        self.data["conditions"][0]["issues"] = ["UNDEFINED"]
        with self.assertRaises(ValueError):
            self.render()

    def test_reference_identity_and_link_validation(self):
        self.data["references"] = [dict(id="D1", title="虚构文献身份", note="示例位置与边界", url="https://example.com/document")]
        self.data["issues"][0]["reference_ids"] = ["D1"]
        source = self.render()
        self.assertIn('href="#ref-D1"', source)
        self.data["references"][0]["url"] = "javascript:alert(1)"
        with self.assertRaises(ValueError):
            self.render()

    def test_focus_requires_explicit_common_scope(self):
        self.data["search"][0]["focus"] = "重点"
        with self.assertRaises(ValueError):
            self.render()
        self.data["search_common"] = "共同范围未执行"
        self.assertIn("待核问题 重点", self.render())

    def test_image_embedding_and_path_boundary(self):
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5c8AAAAASUVORK5CYII=')
        (self.path / "source.png").write_bytes(png)
        self.data["drawing_pages"] = [dict(file="source.png", label="示例图", source="测试文件")]
        self.assertIn("data:image/png;base64," + base64.b64encode(png).decode(), self.render())
        self.data["drawing_pages"][0]["file"] = "../source.png"
        with self.assertRaises(ValueError):
            self.render()

    def test_invalid_image_and_missing_file(self):
        self.data["drawing_pages"] = [dict(file="source.png", label="示例图", source="测试")]
        with self.assertRaises(OSError):
            self.render()
        (self.path / "source.png").write_text("<svg></svg>")
        with self.assertRaises(ValueError):
            self.render()

    def test_original_gallery_keeps_the_lead_crop_out_of_the_page_count(self):
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5c8AAAAASUVORK5CYII=')
        for file in ("crop.png", "page.png"):
            (self.path / file).write_bytes(png)
        self.data["drawing_pages"] = [
            dict(file="crop.png", label="局部", source="原图局部"),
            dict(file="page.png", label="整页", source="原图页")]
        self.data["mechanism_summary"] = {
            "purpose": "装置用于防护。", "steps": ["检测降水。", "判断是否开罩。", "结束后关罩。"],
            "claim_scope": "权 1 保护罩体和传感器。", "figure": "crop.png", "figure_page": "page.png"}
        source = self.render()
        validate_report_html(source, self.data)
        gallery = source.split('id="drawing-pages"', 1)[1].split('class="drawing-zoom"', 1)[0]
        self.assertIn("原始附图页（1 页）", gallery)
        self.assertIn('alt="整页 · 原图页"', gallery)
        self.assertNotIn('alt="局部 · 原图局部"', gallery)
        self.assertIn('class="guide-figure" href="#sheet-2"', source)
        self.data["mechanism_summary"]["figure_page"] = "crop.png"
        with self.assertRaisesRegex(ValueError, "figure_page"):
            self.render()

    def test_legacy_versions_keep_phase_warning(self):
        for version in (1, 2):
            data = copy.deepcopy(self.data)
            data["schema_version"] = version
            if version == 1:
                for issue in data["issues"]:
                    issue.update(location="旧版示例位置", reference_fix="旧版候选改法")
            source = self.render(data)
            self.assertIn("适用阶段待补核", source)
            self.assertIn('id="issue-EX-01"', source)

    def test_unknown_phase_rejects_current_draft_edits(self):
        self.data["phase"] = "unknown"
        with self.assertRaises(ValueError):
            self.render()

    def test_delivery_is_separate_from_review(self):
        source = self.render()
        self.assertIn("文件交付", source)
        self.assertIn("人工复核", source)
        self.assertIn("未作实际案件复核", source)

    def test_duplicate_metadata_and_ids(self):
        self.data["meta"].append(dict(label="人工复核", text="重名"))
        with self.assertRaises(ValueError):
            self.render()
        self.data["meta"].pop()
        self.data["issues"][1]["id"] = "EX-01"
        with self.assertRaises(ValueError):
            self.render()


if __name__ == "__main__":
    unittest.main()
