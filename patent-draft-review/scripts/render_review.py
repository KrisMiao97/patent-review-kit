"""Validate a patent review record and render a self-contained HTML report."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from string import Template
from urllib.parse import quote, urlsplit
from amendment_review import (
    amendment_anchor, amendment_section, typed_sources, validate_amendments,
    validate_cross_guidance,
)
from causal_review import CAUSAL_TITLE, anchor, causal_overview, causal_records, legacy_claim_type, validate_causal
from report_guide import claim_texts, drawing_records, feature_record, figure_ids, guide_and_gallery
from figure_priority_review import validate_figure_priority
from report_checklist import checklist_button, checklist_dialog, needs_checklist, worksheet
from source_review_view import authorized_review_edits, source_review_view, suggestions
from review_common import (
    APPLICABILITY, ISSUE_ID, MAX_ROWS, MAX_TEXT, SUPPORT, check_links, chip, e, icon,
    edit_scope, issue_link, issue_links, issue_rows, paragraphs, reading_text,
    record, require_unique, rows, section, source_links, table, text_cell,
)
from search_evidence_review import (
    require_checked_comparison, search_evidence_details, validate_comparison,
    validate_inventiveness, validate_search_evidence, validate_reference_origins,
    reference_summary, render_commercial_matrix, shared_feature_records,
)


SECTIONS = {
    "disclosure": "技术交底", "claims": "权利要求", "description": "说明书",
    "drawings": "附图", "abstract": "摘要", "filing": "申请信息", "search": "独权检索",
}
COVERAGE = {
    "reviewed": "已核查", "partial": "部分核查", "unread": "未核读",
    "missing": "待材料", "na": "不适用",
}
VISUAL = {
    "seen": "图示可见", "text_only": "仅正文有记载", "unclear": "已看图但无法确认",
    "unread": "附图未核读", "missing": "附图缺失", "na": "不适用",
}
SEARCH = {"reviewed": "已核查", "partial": "部分核查", "not_run": "未执行"}
SEARCH_COLUMNS = (("novelty", "新颖性"), ("inventiveness", "创造性"))
CLAIM_LABEL = re.compile(r"权\s*([0-9]+)")
CLAIM_HEAD = re.compile(r"^\s*权\s*([0-9]+)")
CLAIM_LOCATION = re.compile(CLAIM_HEAD.pattern + r"(?=$|[\s:：、，,；;。（(【\[]|第|中|的)")
CLAIM_LIST_CONTINUATION = re.compile(r"^(?:[-–—~～/／]|(?:(?:以及|及|和|与|或|至|到)\s*)?(?:权(?:利要求)?\s*)?[0-9])")
ISSUE = {"pending": "待确认", "adopted": "已采纳", "rejected": "未采纳", "resolved": "已解决"}
PRIORITY = {"high": "高优先级", "medium": "中优先级", "low": "低优先级"}
PHASES = ("before_filing", "pre_filing", "pending", "granted", "unknown")
CONFIRMATION = {
    "technical": "待研发确认", "evidence": "待补证据", "search": "待检索比对",
    "writing": "文稿校订", "decision": "待决定", "none": "无待核事项",
}
GAP_STATUSES = ("missing", "partial", "unread")
ASSESSMENT = {
    "supported": "证据支持该判断",
    "risk": "法律风险待核",
    "drafting": "撰写或保护层次问题",
    "insufficient": "证据不足",
    "legacy": "待补核",
}
DELIVERY = {"ready": "已交付", "pending": "待交付", "not_requested": "本轮未要求", "unavailable": "暂无法交付"}
TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "review-report.html"
MAX_INPUT = 2 * 1024 * 1024
def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"JSON 字段重复：{key}")
        fields[key] = value
    return fields


def validate_source_url(url, path):
    try:
        address = urlsplit(url)
        if (address.scheme not in ("http", "https") or not address.hostname
                or address.username is not None or re.search(r"[\s\\\x00-\x1f\x7f]", url)):
            raise ValueError()
    except ValueError:
        raise ValueError(f"{path}.url 必须是可打开的 HTTP(S) 来源链接") from None


def validate_issue_details(issue, path, phase=None):
    list(issue_rows(issue, "originals", path, ("location", "quote")))
    for edit, edit_path in issue_rows(issue, "edits", path, ("location", "operation", "text", "condition", "sync")):
        if phase is not None:
            scope_path = f"{edit_path}.applicability"
            scope = record(edit.get("applicability"), scope_path, ("note",), {"kind": APPLICABILITY})
            if scope["kind"] == "current_draft" and phase in ("granted", "unknown"):
                raise ValueError(f"{scope_path}.kind 与 report.phase 不匹配，请先核对程序")
    legal_path = f"{path}.legal"
    legal = record(issue.get("legal"), legal_path, ("reason",),
                   {"assessment": tuple(key for key in ASSESSMENT if key != "legacy")})
    needs_source = legal["assessment"] in ("supported", "risk")
    for source, source_path in issue_rows(legal, "sources", legal_path, ("name", "provision", "url", "applicability"), needs_source):
        validate_source_url(source["url"], source_path)


def legacy_issue(issue, path):
    record(issue, path, ("location", "reference_fix"))
    return {
        **issue,
        "originals": [{"location": issue["location"], "quote": "旧记录未附逐字原文，待补核。"}],
        "legal": {"assessment": "legacy", "reason": "旧记录未单列法律依据与判断，待补核。", "sources": []},
        "edits": [{
            "location": "拟修改的具体位置待补核",
            "operation": "旧记录的参考改法",
            "text": issue["reference_fix"],
            "condition": "具体采纳条件待补核",
            "sync": "同步修改范围待补核",
        }],
    }


def validate_overview(data, issues):
    pending = {item["id"] for item in issues if item["status"] == "pending"}
    actions = list(rows(data, "actions"))
    if len(actions) > 5 or (pending and not actions):
        raise ValueError("actions 最多列 5 项，有待确认意见时至少列 1 项")
    for item, path in actions:
        record(item, path, ("issue", "impact", "role", "next"))
        if "compact_next" in item:
            short_text(item, path, "compact_next", 64)
        if item["issue"] not in pending:
            raise ValueError(f"{path}.issue 必须引用现有的待确认意见")
    require_unique([item["issue"] for item, _ in actions], "actions.issue")
    uncovered = {item["section"] for item in data["coverage"] if item["status"] in GAP_STATUSES}
    gaps = list(rows(data, "gaps"))
    if len(gaps) > 3 or (uncovered and not gaps):
        raise ValueError("gaps 最多列 3 项，存在核查缺口时至少列 1 项")
    for item, path in gaps:
        record(item, path, ("section", "note"))
        if item["section"] not in uncovered:
            raise ValueError(f"{path}.section 必须引用有核查缺口的分项")
    require_unique([item["section"] for item, _ in gaps], "gaps.section")


def validate_header(data):
    record(data, "report", ("title", "version", "stage", "conclusion"))
    if "rights_alert" in data:
        short_text(data, "report", "rights_alert", 96)
    if "case_intro" in data:
        intro = data["case_intro"]
        if not isinstance(intro, list) or not 1 <= len(intro) <= MAX_ROWS:
            raise ValueError("case_intro 须提供非空文本数组")
        if len(intro) != 2:
            layout_warning("case_intro 建议使用两句案情导读")
        for index, sentence in enumerate(intro, 1):
            short_text({"text": sentence}, f"case_intro[{index}]", "text", 72, advisory=True)
    version = data.get("schema_version", 1)
    if type(version) is not int or version not in (1, 2, 3, 4, 5):
        raise ValueError("schema_version 必须是 1 至 5，新报告使用 5")
    phase = None
    if version >= 3:
        phase = record(data, "report", choices={"phase": PHASES})["phase"]
    return version, phase


def validate_issue(item, path, version, phase):
    record(item, path, ("id", "title", "problem"),
           {"section": SECTIONS, "status": ISSUE, "priority": PRIORITY})
    if not ISSUE_ID.fullmatch(item["id"]):
        raise ValueError(f"{path}.id 必须以字母开头，使用不超过 48 位的字母、数字、点、下划线或连字符")
    if version >= 3:
        record(item, path, ("summary",), {"confirmation": CONFIRMATION})
    if "decision" in item:
        validate_decision(item["decision"], path + ".decision", item["id"])
        advise_strong_conclusions(item, path)
    if version >= 2:
        validate_issue_details(item, path, phase)
    return item if version >= 2 else legacy_issue(item, path)


def validate_search_item(item, path):
    record(item, path, ("claim", "scope"))
    for field in ("novelty", "inventiveness"):
        record(item.get(field), f"{path}.{field}", ("basis",), {"status": SEARCH})


def validate(data):
    version, phase = validate_header(data)
    sections = []
    for item, path in rows(data, "coverage"):
        record(item, path, ("note",), {"section": SECTIONS, "status": COVERAGE})
        sections.append(item["section"])
    require_unique(sections, "coverage.section")
    if set(sections) != set(SECTIONS):
        raise ValueError("coverage 必须覆盖七个分项各一次")
    issue_ids = []
    issues = []
    for item, path in rows(data, "issues"):
        issues.append(validate_issue(item, path, version, phase))
        issue_ids.append(item["id"])
    require_unique(issue_ids, "issues.id")
    issue_ids = set(issue_ids)
    if version >= 3:
        validate_overview(data, issues)
    for item, path in rows(data, "evidence"):
        record(item, path, ("claim", "path", "feature", "quote", "description", "figure", "page", "observation"),
               {"visual_status": VISUAL, "support_status": SUPPORT})
        check_links(item, path, issue_ids)
    figures = []
    for item, path in rows(data, "figures"):
        record(item, path, ("figure", "page", "observation"), {"visual_status": VISUAL})
        check_links(item, path, issue_ids)
        figures.append((item["figure"], item["page"]))
    require_unique(figures, "figures 的图号和页码组合")
    search_claims = []
    for item, path in rows(data, "search"):
        validate_search_item(item, path)
        search_claims.append(item["claim"])
    require_unique(search_claims, "search.claim")
    deliveries = []
    for item, path in rows(data, "deliverables"):
        record(item, path, ("name", "note"), {"status": DELIVERY})
        if "file" in item:
            record(item, path, ("file",))
            filename = item["file"]
            if item["status"] != "ready" or not filename.lower().endswith(".docx") or re.search(r'[\\/:*?"<>|\x00-\x1f]', filename):
                raise ValueError(f"{path}.file 仅用于已交付的同目录 DOCX 文件名")
        deliveries.append(item["name"])
    require_unique(deliveries, "deliverables.name")
    if version >= 5:
        validate_figure_priority(data)
    return validate_extensions({**data, "issues": issues}, issue_ids)


def options(values):
    return "".join(f'<option value="{e(value)}">{e(label)}</option>' for value, label in values)


def evidence_table(evidence):
    body = []
    previous_claim = None
    for index, item in enumerate(evidence, 1):
        group = ' class="claim-group-start"' if item["claim"] != previous_claim else ""
        previous_claim = item["claim"]
        body.append(((
            f'<strong>{e(item["claim"])}</strong><small>{e(item["path"])}</small>',
            f'<strong>{e(item["feature"])}</strong><blockquote>{text_cell(item["quote"])}</blockquote>',
            text_cell(item["description"]),
            f'<strong>{e(item["figure"])}</strong><small>{e(item["page"])}</small>'
            f'<p class="copy">{e(item["observation"])}</p>'
            f'{chip(item["visual_status"], VISUAL)} {chip(item["support_status"], SUPPORT)}',
            issue_links(item["issues"]),
        ), f'{group} id="evidence-record-{index}" tabindex="-1" data-claim="{e(item["claim"])}" data-visual="{e(item["visual_status"])}"'
           f' data-related="{e(" ".join(item["issues"]))}"'))
    return table(("权项与路径", "特征及原文", "说明书依据", "附图与支持判断", "关联意见"),
                 body, "本轮无图文对照行。请查看各分项的覆盖说明。")


def figures_table(figures):
    body = [((
        f'<strong>{e(item["figure"])}</strong><small>{e(item["page"])}</small>',
        f'{chip(item["visual_status"], VISUAL)} <p class="copy">{e(item["observation"])}</p>',
        issue_links(item["issues"]),
    ), f' id="figure-record-{index}" tabindex="-1" data-related="{e(" ".join(item["issues"]))}"')
        for index, item in enumerate(figures, 1)]
    return table(("图号与页码", "图上核查及限制", "关联意见"), body,
                 "本轮无逐图记录。请查看附图分项的覆盖说明。")


def search_judgments(item, position):
    panels = []
    for key, label in SEARCH_COLUMNS:
        judgment = item[key]
        basis = judgment["basis"]
        # Keep the deep link used by previous reports with long judgments.
        anchor = f' id="search-basis-{position}-{key}" tabindex="-1"' if len(basis) > 140 else ""
        panels.append(f'<div class="search-judgment"><h4>{label} {chip(judgment["status"], SEARCH)}</h4>'
                      f'<p class="copy"{anchor}>{e(basis)}</p></div>')
    return '<div class="search-judgments">' + "".join(panels) + '</div>'


def original_items(originals):
    locations = {}
    for original in originals:
        locations.setdefault(original["quote"], []).append(original["location"])
    items = []
    for quote_text, places in locations.items():
        other_places = "".join(f'<span class="location">{e(place)}</span>' for place in places[1:])
        items.append(f'<li><span class="location">{e(places[0])}</span>'
                     f'<blockquote class="copy">{e(quote_text)}</blockquote>{other_places}</li>')
    return "".join(items)


def legal_items(sources):
    return "".join(
        f'<li><a href="{e(source["url"])}" target="_blank" rel="noopener">'
        f'{e(source["name"])} · {e(source["provision"])}</a>'
        f'<p class="copy">{e(source["applicability"])}</p></li>'
        for source in sources
    )


def edit_items(edits, structured):
    return "".join(
        f'<li><strong>{e(edit["location"])}</strong><span class="sub">{e(edit["operation"])}</span>'
        f'{edit_scope(edit, structured)}<p class="copy">{e(edit["text"])}</p>'
        f'<p class="edit-detail"><b>采纳条件</b> {e(edit["condition"])}</p>'
        f'<p class="edit-detail"><b>同步位置</b> {e(edit["sync"])}</p></li>'
        for edit in edits
    )


def visible_length(text):
    return len("".join(text.split()))


def layout_warning(message):
    print(f"排版提示：{message}", file=sys.stderr)


def short_text(item, path, field, maximum, *, advisory=False):
    record(item, path, (field,))
    text = item[field]
    if visible_length(text) > maximum or "\n" in text or "\r" in text:
        message = f"{path}.{field} 必须是单行且不超过 {maximum} 个非空白字符"
        if advisory:
            layout_warning(message)
        else:
            raise ValueError(message)


ISSUE_AREAS = {
    "technical": "技术方案缺口",
    "writing": "说明书撰写缺陷",
    "claims": "权利要求缺陷",
    "prior_art": "现有技术与创造性风险",
    "procedure": "程序与权利状态",
}
ISSUE_ROLES = {
    "engineering": "研发确认",
    "agent": "代理师改稿或补检",
    "procedure": "流程核查",
}
SECTION_AREAS = {"disclosure": "technical", "claims": "claims", "description": "writing",
                 "drawings": "writing", "abstract": "writing", "filing": "procedure", "search": "prior_art"}
PROCEDURE_HISTORY_NOTE = "旧记录中按事件日期推算的期限仅供追溯。办理期限须按实际送达及案卷核查。"
SEARCH_HISTORY_NOTE = "文献检索风险与驳回理由须分别核查。未取得驳回决定时，原记录中两者的关联判断仅供追溯。"


def issue_assignment(item):
    decision = item.get("decision") or {}
    area = decision.get("area") or SECTION_AREAS[item["section"]]
    fallback_role = {"technical": "engineering", "procedure": "procedure"}.get(area, "agent")
    return area, decision.get("role") or fallback_role


STRONG_CONCLUSION = re.compile(r"必然|仅限|直接|无解|不能实施|全文未(?:披露|公开|出现|找到)")


def advise_strong_conclusions(issue, path):
    rows = issue.get("originals")
    originals = [row.get("quote", "") for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    for field in ("title", "conclusion"):
        words = STRONG_CONCLUSION.findall(issue["decision"][field])
        for word in dict.fromkeys(words):
            if not any(isinstance(quote, str) and word in quote for quote in originals):
                print(f"证据复核提示：{path}.decision.{field} 使用「{word}」，请分列原文限定和推导前提。",
                      file=sys.stderr)


def validate_decision(decision, path, issue_id):
    for field, maximum in (("title", 38), ("conclusion", 100), ("next", 100)):
        short_text(decision, path, field, maximum)
    for field, options in (("area", ISSUE_AREAS), ("role", ISSUE_ROLES)):
        if field in decision:
            record(decision, path, choices={field: options})
    if "causal" in decision:
        short_text(decision, path, "causal", 58)
        parts = re.split(r"→|->", decision["causal"])
        if not 2 <= len(parts) <= 4 or not all(part.strip() for part in parts):
            raise ValueError(f"{path}.causal 须由 → 或 -> 分隔为 2–4 个非空段")
    gaps = decision.get("gaps")
    if not isinstance(gaps, list) or not 1 <= len(gaps) <= 3:
        raise ValueError(f"{path}.gaps 必须有 1–3 条")
    for number, gap in enumerate(gaps, 1):
        point = f"{path}.gaps[{number}]"
        short_text(gap, point, "label", 12, advisory=True)
        short_text(gap, point, "text", 62, advisory=True)
        if visible_length(gap["label"] + gap["text"]) + 1 > 65:
            layout_warning(f"{point} 的关键词和内容建议合计最多 65 字")
    text_fields = (decision["title"], decision["conclusion"], decision["next"])
    labels = "问题一句话具体卡在哪建议怎么处理：原文引证与图证对照具体改写建议与法律依据"
    area = ISSUE_AREAS.get(decision.get("area"), max(ISSUE_AREAS.values(), key=len))
    role = ISSUE_ROLES.get(decision.get("role"), max(ISSUE_ROLES.values(), key=len))
    overhead = visible_length(issue_id + labels + area + role + "高优先级")
    if sum(map(visible_length, text_fields)) + sum(visible_length(x["label"] + x["text"]) for x in gaps) + overhead > 420:
        layout_warning(f"{path} 决策卡建议默认可见总量最多 420 个非空白字符")


def validate_mechanism(data):
    if "mechanism_summary" not in data:
        return
    path = "report.mechanism_summary"
    item = data["mechanism_summary"]
    short_text(item, path, "purpose", 96)
    short_text(item, path, "claim_scope", 150)
    steps = item.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_ROWS:
        raise ValueError(f"{path}.steps 须提供非空文本数组")
    if len(steps) != 3:
        layout_warning(f"{path}.steps 建议提供三步")
    for index, step in enumerate(steps, 1):
        short_text({"step": step}, f"{path}.steps[{index}]", "step", 72)
    drawing_files = {row["file"] for row in data.get("drawing_pages", [])}
    if "figure" in item:
        record(item, path, ("figure",))
        if item["figure"] not in drawing_files:
            raise ValueError(f"{path}.figure 必须引用已有附图")
    if "modes" in item:
        modes = item["modes"]
        if not isinstance(modes, list) or len(modes) != 2:
            raise ValueError(f"{path}.modes 须提供两个对比模式")
        for mode in modes:
            record(mode, path + ".modes", ("label", "text", "figure"))
            if "figure_page" in mode:
                record(mode, path + ".modes", ("figure_page",))
            if mode["figure"] not in drawing_files or mode.get("figure_page",mode["figure"]) not in drawing_files:
                raise ValueError(f"{path}.modes 必须引用已有附图")
    if "figure_page" in item:
        record(item, path, ("figure_page",))
        if not item.get("figure") or item["figure_page"] == item["figure"] or item["figure_page"] not in drawing_files:
            raise ValueError(f"{path}.figure_page 必须为导读局部图对应的另一张已登记原始附图页")


def excerpt(text, maximum):
    """Return a marked lead excerpt, never a new finding."""
    compact = " ".join(text.split())
    if visible_length(compact) <= maximum:
        return compact
    count = 0
    end = 0
    for end, char in enumerate(compact):
        count += not char.isspace()
        if count >= maximum:
            break
    prefix = compact[:end + 1].rstrip(" ，；：、")
    sentence_end = max(prefix.rfind(mark) for mark in "。！？")
    if sentence_end >= len(prefix) // 2:
        prefix = prefix[:sentence_end + 1]
    return prefix + (" …" if prefix.endswith(("。", "！", "？")) else "…")


def decision_for(item):
    if "decision" in item:
        return item["decision"]
    summary = ("程序与权利基础待按原件及登记资料复核。"
               if item["section"] == "filing" else item.get("summary", item["problem"]))
    edit = item["edits"][0]
    return {
        "title": excerpt(item["title"], 30),
        "conclusion": excerpt(summary, 66),
        "gaps": [{"label": "核查对象", "text": excerpt(item["originals"][0]["location"], 27)}],
        "next": excerpt(edit["operation"] + "。位置：" + edit["location"], 48),
    }


def related_panel(issue_id, evidence, figures, conditions):
    rows = [(f"evidence-record-{i}", row["claim"] + " · " + row["feature"])
            for i, row in enumerate(evidence, 1) if issue_id in row["issues"]]
    drawings = [(f"figure-record-{i}", row["figure"] + " · " + row["page"])
                for i, row in enumerate(figures, 1) if issue_id in row["issues"]]
    if not rows and not drawings and not conditions:
        return ""

    def entries(items):
        return "".join(f'<li><a href="#{target}">{reading_text(label)}</a></li>' for target, label in items)

    counts = f'{len(rows)} 条权项对照 · {len(drawings)} 条附图记录'
    return (f'<div class="record-links" id="related-{issue_id}" tabindex="-1"><h4>关联记录</h4><p>{counts}</p>'
            + (f'<ul>{entries(rows)}</ul>' if rows else "")
            + (f'<ul id="figure-records-{issue_id}" tabindex="-1">{entries(drawings)}</ul>' if drawings else "")
            + ('<p><a href="#conditions">相关工况记录</a></p>' if conditions else "") + '</div>')


def issue_card(item, structured, data, references, causal, *, expanded=False, images=None, action=None, claim_targets=None, feature_claims=None):
    number = item["id"]
    issue_id = e(number)
    legal = item["legal"]
    decision = decision_for(item)
    area, role = issue_assignment(item)
    role_hint = ' title="按审阅分项建议的处理角色"' if not decision.get("role") and not action else ""
    role_label = action["role"] if action and not decision.get("role") else ISSUE_ROLES[role]
    title = decision["title"]
    claims = "、".join(issue_claims(item))
    meta = e(" · ".join(x for x in (claims, ISSUE_AREAS[area], role_label) if x))
    identity = (f'<span class="issue-number">{issue_id}</span><span class="issue-lead"><strong class="issue-line">{e(title)}</strong>'
                f'<span class="issue-meta"{role_hint}>{meta}</span></span>{chip(item["priority"], PRIORITY)}')
    next_step = decision["next"]
    if action and next_step.rstrip().endswith(("、", "，", ",", "：", ":")):
        next_step = action["next"]
    if data.get("phase") == "granted":
        next_step = suggestions(item, "granted")[0]
    primary = (f'<p class="issue-summary">{reading_text(decision["conclusion"])}</p>'
               f'<p class="issue-next"><strong>处理建议</strong> {reading_text(next_step)}</p>')
    originals = item["originals"]
    distinct = list({q["quote"]: q for q in reversed(originals)}.values())[::-1]
    compact_quotes = [dict(q, quote=excerpt(q["quote"], 120)) for q in distinct[:3]]
    short = original_items(compact_quotes)
    excerpt_note = " · 节选" if any(visible_length(q["quote"]) > 120 for q in distinct[:3]) else ""
    pictures = []
    for row in data["figures"]:
        if number not in row["issues"]:
            continue
        matches = [img for img in (images or {}).values() if figure_ids(row["figure"]) & figure_ids(img["label"])]
        if len(matches) == 1:
            target = matches[0].get("source_anchor", matches[0]["anchor"])
            pictures.append(f'<a href="#{target}" data-photo="{target}">{e(row["figure"])} · {e(row["page"])}</a>')
        else:
            pos = data["figures"].index(row) + 1
            pictures.append(f'<a href="#figure-record-{pos}">{e(row["figure"])} · {e(row["page"])}</a>')
    if not pictures:
        for row in data.get("conditions", []):
            if number not in row["issues"]:
                continue
            for img in (images or {}).values():
                refs = sorted(figure_ids(row["source"]) & figure_ids(img["label"]))
                if refs:
                    target = img.get("source_anchor", img["anchor"])
                    pictures.append(f'<a href="#{target}" data-photo="{target}">图 {e("、".join(refs))} · {e(img["label"])}</a>')
    piclinks = '<p class="figref">' + '　'.join(dict.fromkeys(pictures)) + '</p>' if pictures else ''
    core = (f'<details class="core print-expand" id="core-{issue_id}"><summary>{icon("book")}<span>核心原文引证</span>'
            f'<small>{min(len(distinct),3)} 条摘录{excerpt_note}</small>{icon("chevron")}</summary><ul class="source-quotes">{short}</ul>{piclinks}</details>')
    targets = claim_targets or {}
    places = [f'<a href="#{targets[c]}">{e(c)}原文及引用</a>' for c in dict.fromkeys(issue_claims(item)) if c in targets]
    if any(c in (feature_claims or ()) for c in issue_claims(item)):
        places.append('<a href="#feature-matrix">独权特征矩阵</a>')
    source_links = '<p class="source-jumps">' + '　'.join(places) + '</p>' if places else ""
    facts = related_panel(number, data["evidence"], data["figures"], any(number in row["issues"] for row in data.get("conditions", [])))
    refs = "".join(f'<li><a href="#ref-{e(ref)}">{e(ref)} · {e(references[ref]["title"])}</a></li>' for ref in item.get("reference_ids", []))
    boundary = {"filing": PROCEDURE_HISTORY_NOTE, "search": SEARCH_HISTORY_NOTE}.get(item["section"])
    gaps = "".join(f'<li><strong>{e(point["label"])}</strong> {reading_text(point["text"])}</li>' for point in decision["gaps"])
    draft = paragraphs([boundary] if boundary else []) + paragraphs([item["title"], item.get("summary", ""), item["problem"]])
    draft += '<div class="decision-block"><h4>具体卡在哪</h4><ul>' + gaps + '</ul></div>'
    impact = item.get("impact") or {}
    if isinstance(impact,dict) and impact.get("reason"):
        draft += '<h5>优先级依据</h5>' + paragraphs([impact["reason"]])
    proof = (paragraphs([decision["causal"]]) if decision.get("causal") else "") + causal
    original = (f'<details class="issue-evidence print-expand peer" id="original-{issue_id}" tabindex="-1">'
                f'<summary><span>查看判断依据和原文出处<small>{len(distinct)} 处引文 · 原审核记录</small></span>{icon("chevron")}</summary>'
                f'<div class="peer-pane"><h4>原文与位置</h4><ul class="source-quotes">{original_items(originals)}</ul>{source_links}{facts}'
                + (f'<h4>所涉文献</h4><ul>{refs}</ul>' if refs else "")
                + (details("reason-"+issue_id,"技术推导",proof) if proof else "")
                + details("review-log-"+issue_id,"原审核记录（供复核）",draft) + '</div></details>')
    sources = f'<ul>{legal_items(legal["sources"])}</ul>' if legal["sources"] else ""
    confirmation = item.get("confirmation")
    applicability = chip(confirmation, CONFIRMATION) if confirmation and confirmation != "none" else ""
    law_hint = f'{len(legal["sources"])} 条法律出处' if sources else "原报告判断"
    applicable_edits = authorized_review_edits(item) if data.get("phase") == "granted" else item["edits"]
    treatments = (f'<ol class="treatments">{edit_items(applicable_edits, structured)}</ol>'
                  if applicable_edits else paragraphs(suggestions(item, "granted")))
    edits = (f'<details class="issue-edits print-expand peer" id="edit-{issue_id}" tabindex="-1">'
             f'<summary><span>候选处理方式与原报告所列法律依据<small>{len(applicable_edits)} 项处理方式 · {law_hint}</small></span>{icon("chevron")}</summary>'
             f'<div class="peer-pane"><p>{chip(item["status"], ISSUE)} {applicability}</p>'
             '<p class="reading-note">以下为原审核记录。改法及法律判断的适用性须复核。</p>'
             f'<h4>{"可执行核查" if data.get("phase") == "granted" else "改法与采纳条件"}</h4>{treatments}'
             f'<div class="legal" id="law-{issue_id}" tabindex="-1"><h4>原报告的法律依据与判断</h4>{chip(legal["assessment"], ASSESSMENT)}'
             f'<p class="copy">{reading_text(legal["reason"])}</p>{sources}</div></div></details>')
    return (f'<article class="issue" id="issue-{issue_id}" data-section="{item["section"]}" data-area="{area}"'
            f' data-status="{item["status"]}" data-confirmation="{e(confirmation or "")}" data-priority="{item["priority"]}" tabindex="-1">'
            f'<details class="issue-fold print-expand"{" open" if expanded else ""}><summary>{identity}{icon("chevron")}</summary>'
            f'<div class="issue-body">{primary}{core}<div class="peer-layout">{original}{edits}</div></div></details></article>')


def distribute_causal(data):
    attached = {}
    remaining = []
    for row, card in causal_records(data):
        if not row["issues"]:
            remaining.append(card)
            continue
        owner, *secondary = row["issues"]
        attached.setdefault(owner, []).append(card)
        for other in secondary:
            attached.setdefault(other, []).append(f'<p><a href="#{anchor(row["id"])}">关联因果证据 · {e(owner)}</a></p>')
    return attached, remaining


def report_title(title):
    name = re.sub(r"\s*[｜|·]?\s*[Bb]\s*版\s*证据矩阵\s*$", "", title).strip()
    if not name:
        return "专利审核报告"
    return name if "专利审核报告" in name else f"{name}｜专利审核报告"


def validate_search_focus(data):
    focuses = ["focus" in row for row in data["search"]]
    if any(focuses) and (not all(focuses) or not data.get("search_common")):
        raise ValueError("使用 focus 时每项检索均须填写 focus，另填 search_common 保留共同范围")
    for item, path in rows(data, "search"):
        if "focus" in item:
            record(item, path, ("focus",))


def validate_extensions(data, issue_ids):
    """Optional presentation data; never infer technical relationships from prose."""
    definitions = {
        "meta": ("label", "text"), "conclusions": ("label", "text"),
        "claim_index": ("claim", "kind", "path", "summary"),
        "conditions": ("condition", "behavior", "source"),
        "references": ("id", "title", "note", "url"),
        "search_log": ("label", "text"),
        "figure_notes": ("label", "text", "source"),
        "drawing_pages": ("file", "label", "source"),
    }
    for field, fields in definitions.items():
        if field not in data:
            continue
        for item, path in rows(data, field):
            record(item, path, fields)
            if field == "conditions":
                check_links(item, path, issue_ids)
            if field == "references":
                if not ISSUE_ID.fullmatch(item["id"]):
                    raise ValueError(f"{path}.id 的格式与意见编号相同")
                validate_source_url(item["url"], path)
            if field == "drawing_pages":
                image = Path(item["file"])
                if image.is_absolute() or ".." in image.parts or ":" in item["file"]:
                    raise ValueError(f"{path}.file 必须是输入目录内的相对图片路径")
                if image.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                    raise ValueError(f"{path}.file 只接受 PNG 或 JPEG 原图")
    for field, key in (("meta", "label"), ("claim_index", "claim"), ("references", "id")):
        require_unique([row[key] for row in data.get(field, [])], field + "." + key)
    for field in ("technology", "reading_guide"):
        if field in data:
            values = data[field]
            if not isinstance(values, list) or len(values) > 100:
                raise ValueError(f"{field} 必须是最多 100 段的文本数组")
            for value in values:
                record({"text": value}, field, ("text",))
    for field in ("search_common", "conditions_intro", "claim_path_note", "reviewer"):
        if field in data:
            record(data, "report", (field,))
    if "context_issues" in data:
        check_links({"issues": data["context_issues"]}, "context_issues", issue_ids)
    reference_ids = {row["id"] for row in data.get("references", [])}
    for item, path in rows(data, "issues"):
        if "reference_ids" in item:
            check_links({"issues": item["reference_ids"]}, path + ".reference_ids", reference_ids)
    validate_search_focus(data)
    for item, path in rows(data, "deliverables"):
        if "review" in item:
            record(item, path, ("review",))
    validate_amendments(data, issue_ids)
    validate_causal(data)
    validate_search_evidence(data)
    validate_mechanism(data)
    return data


def details(panel_id, title, content, extra="", *, expanded=False):
    classes = "review-extra print-expand" + (" " + extra if extra else "")
    state = " open" if expanded else ""
    heading = f'<h3 id="{panel_id}-title">{title}</h3>'
    if extra == "archivebox":
        heading = icon("folder") + heading
    heading += icon("chevron")
    return (f'<details class="{classes}" id="{panel_id}" tabindex="-1"{state}>'
            f'<summary>{heading}</summary>{content}</details>')


def filter_control(field_id, label, all_label, mapping, values):
    present = set(values)
    choices = [(key, value) for key, value in mapping.items() if key in present]
    hidden = " hidden" if len(choices) < 2 else ""
    return (f'<label{hidden}>{label}<select id="{field_id}"><option value="">{all_label}</option>'
            f'{options(choices)}</select></label>')


def claim_key(claim):
    label = CLAIM_LABEL.fullmatch(claim.strip())
    return f"权 {label[1]}" if label else claim.strip()


def list_strings(values):
    return [value for value in values if isinstance(value, str) and value.strip()] if isinstance(values, list) else []


def issue_claims(issue):
    if "claims" in issue:
        return [claim_key(claim) for claim in list_strings(issue["claims"])]
    claims = []
    for original in issue.get("originals", []):
        location = original["location"]
        match = CLAIM_LOCATION.match(location)
        if match and not CLAIM_LIST_CONTINUATION.match(location[match.end():].lstrip(" \t:：、，,；;。")):
            claims.append(f"权 {match[1]}")
    return claims


def claim_issue_index(data, issues):
    search = data.get("search", [])
    causal = data.get("causal_review") or {}
    targets = {target["id"]: target for target in causal.get("targets", [])}
    assignments = {id: issue_claims(issue) for id, issue in issues.items()}
    search_issues = [id for id, issue in issues.items() if issue["section"] == "search"]
    independent = {claim_key(row["claim"]) for row in search}
    independent.update(claim_key(row["claim"]) for row in targets.values() if row["kind"] == "independent")
    independent.update(claim_key(row["claim"]) for row in data.get("claim_index", [])
                       if (row.get("claim_type") or legacy_claim_type(row["kind"])) == "independent")

    assigned = set()
    related = {}

    def collect(claim, ids, *, inferred=False):
        entries = related.setdefault(claim_key(claim), {})
        for id in ids:
            if id in issues:
                entries.setdefault(id, inferred)
                assigned.add(id)

    evidence = data["evidence"]
    chains = causal.get("chains", [])
    for row in evidence:
        collect(row["claim"], row["issues"])
    # Identify explicit links early so a singleton search never takes a chain's issue by inference.
    explicit = assigned | {
        id for chain in chains if chain["target_id"] in targets for id in chain["issues"]
    } | {id for row in search for id in list_strings(row.get("issues"))}
    search_claims = {claim_key(row["claim"]) for row in search}
    for row in search:
        collect(row["claim"], list_strings(row.get("issues")))
    for id in search_issues:
        for claim in assignments[id]:
            if claim in search_claims:
                collect(claim, [id])
        issue = issues[id]
        if (len(independent) == 1 and search_claims and id not in explicit
                and not assignments[id] and "claims" not in issue
                and not any(CLAIM_HEAD.match(original["location"])
                            for original in issue.get("originals", []))):
            collect(next(iter(independent)), [id], inferred=True)
    for chain in chains:
        target = targets.get(chain["target_id"])
        if target and target["kind"] != "unavailable":
            collect(target["claim"], chain["issues"])
    for id, claims in assignments.items():
        for claim in claims:
            collect(claim, [id])
    indexed_claims = {claim_key(row["claim"]) for row in data.get("claim_index", [])}
    displayed = {id for claim in indexed_claims for id in related.get(claim, {})}
    return related, [id for id in search_issues if id not in displayed]


def claim_issue_pill(item, inferred):
    id, title = item["id"], item["title"]
    suffix = " · 归属推定" if inferred else ""
    return (f'<a class="claim-issue-pill" href="#issue-{e(id)}" title="{e(title + suffix)}" '
            f'aria-label="{e(id + " " + title + suffix)}">{e(id)}</a>')


def clean_summary(text):
    return re.sub(r"抽取候选[，,]\s*待原文复核[。.]?", "", text).strip()


def claim_subject(row):
    subject = row.get("subject") or ""
    if not isinstance(subject, str) or not subject.strip():
        # A complete, short technical phrase is usable. Page locators and partial words are not.
        subject = re.split(r"[。；，,;]", clean_summary(row["summary"]), maxsplit=1)[0].strip()
        if len(subject) > 16:
            return ""
    if re.match(r"^(?:PDF|第\s*\d+\s*[页段]|抽取候选)", subject.strip(), re.I):
        return ""
    return subject.strip()


def problem_title(item):
    """Display existing problem language, never create a finding from a nominal label."""
    decision = item.get("decision") or {}
    supplied = item.get("short_title")
    if (isinstance(supplied, str) and 4 <= visible_length(supplied) <= 12
            and not any(char in supplied for char in "\r\n") and len(supplied.splitlines()) == 1):
        return supplied.strip()
    choices = [decision.get("title"), item["title"]]
    state = re.compile(r"不|未|缺|待|需|疑|错|混|矛盾|冲突|遗漏|重复|无法|风险|应|过[高低]|失效|超[出限]|歧义|难以|不足|已")
    candidates = [v.strip("。 ") for v in choices if isinstance(v, str) and state.search(v)]
    for value in candidates:
        if 6 <= len(value) <= 8:
            return value
    # Remove formatting and redundant qualifiers only at a complete phrase boundary.
    for value in candidates:
        compact = re.sub(r"^权(?:利要求)?\s*\d+\s*(?:的)?", "", value)
        if 6 <= len(compact) <= 8:
            return compact
    return next(iter(candidates), item["title"])


def claim_paths(row):
    paths = []
    for branch in re.split(r"[/／]", row.get("path", "")):
        if re.fullmatch(r"\s*\d+(?:\s*(?:→|->)\s*\d+)*\s*", branch):
            path = re.findall(r"\d+", branch)
            own = row["claim"].replace(" ", "")
            if own == "权" + path[-1]:
                path.reverse()
            if own == "权" + path[0] and len(set(path)) == len(path):
                paths.append(path)
            else:
                return []
        else:
            return []
    return paths


def claim_kind(row):
    kind = row.get("claim_type") or legacy_claim_type(row["kind"])
    if kind == "independent" or row["kind"] == "independent":
        return "独权"
    parents = list(dict.fromkeys(p[1] for p in claim_paths(row) if len(p) > 1))
    if not parents:
        citation = re.search(r"(择一)?(?:引(?:用)?权)\s*([\d\s、,，—–至~-]+)", row["kind"])
        if citation:
            return "从权 · " + ("择一引权 " if citation[1] else "引权 ") + citation[2].strip()
    if parents:
        return "从权 · " + ("择一引权 " if len(parents) > 1 else "引权 ") + "、".join(parents)
    return "从权" if kind == "dependent" or row["kind"] == "dependent" else row["kind"]


def via_claim(row, issue):
    paths = claim_paths(row)
    if not paths or any(len(path) < 2 for path in paths):
        return ""
    # Only annotate existing associations on an unambiguous inherited branch.
    places = [issue["title"], *[q["location"] for q in issue.get("originals", [])]]
    origins = {n for place in places for n in re.findall(r"(?:权利要求|权)\s*(\d+)", place)}
    if paths[0][0] in origins:
        return ""
    for parent in paths[0][1:]:
        if parent in origins and all(parent in path[1:] for path in paths) and "权 " + parent in issue_claims(issue):
            return "随权 " + parent + " 连带影响"
    return ""


def claim_anchors(index):
    anchors = {}
    used = set()
    for position, row in enumerate(index, 1):
        match = CLAIM_LABEL.fullmatch(row["claim"].strip())
        target = "claim-text-" + match[1] if match else ""
        if not target or target in used:
            target = f"claim-text-row-{position}"
        used.add(target)
        anchors[row["claim"]] = target
    return anchors


def claim_index(data, relation_index=None, texts=None):
    index = data.get("claim_index", [])
    if not index:
        return ""
    texts = texts or {}
    issues = {item["id"]: item for item in data["issues"]}
    related, unassigned = relation_index if relation_index is not None else claim_issue_index(data, issues)
    parts = []
    count = 0
    anchors = claim_anchors(index)
    for row in index:
        key = claim_key(row["claim"])
        links = " ".join(claim_issue_pill(issues[id], inferred) for id, inferred in related.get(key, {}).items())
        text = texts.get(key) or texts.get(row["claim"])
        if text and text.strip().rstrip("。.") != "本轮未提供该项全文":
            count += 1
            parts.append(details(anchors[row["claim"]], e(row["claim"] + " · " + claim_kind(row)),
                                 paragraphs([text]) + links))
        else:
            parts.append(f'<div class="claim-index-line" id="{anchors[row["claim"]]}" tabindex="-1">'
                         f'<strong>{e(row["claim"])}</strong> <span>{e(claim_kind(row))}</span>'
                         f'<small>本轮未提供该项全文。</small>{links}</div>')
    if unassigned:
        parts.append(f'<p>未能归入所列权项的检索意见：{issue_links(unassigned)}。</p>')
    if data.get("context_issues"):
        parts.append('<p>全篇关联：' + issue_links(data["context_issues"]) + '</p>')
    title = f"{len(index)} 项权利要求原文" if count == len(index) else f"权利要求索引（{len(index)} 项，已附 {count} 项原文）"
    return details("claim-overview", title, "".join(parts))


def matrix_hit(item, inferred=False, *, claim="", show_id=True, via=""):
    number, priority, title = item["id"], item["priority"], item["title"]
    note = " · 归属推定" if inferred else ""
    preview = f"{number} · {PRIORITY[priority]} · {title}{note}"
    label = f"{claim} · {preview}" if claim else preview
    return (f'<a class="mx-hit" href="#issue-{e(number)}" aria-label="{e(label)}" data-preview="{e(preview)}">'
            f'<i class="mx-mark {priority}" aria-hidden="true"></i>{e(number) if show_id else PRIORITY[priority][0]}'
            + (f'<small>{e(via)}</small>' if via else "") + '</a>')


def claim_matrix(index, issues, related):
    rows = [(row, related.get(claim_key(row["claim"]), {})) for row in index]
    linked = {number for _, links in rows for number in links}
    cols = [number for number in issues if number in linked]
    other = [item for number,item in issues.items() if number not in linked]
    count = sum(bool(links) for _,links in rows)
    headers = "".join(f'<th scope="col"><a href="#issue-{e(id)}">{e(problem_title(issues[id]))}<small>{e(id)}</small></a></th>' for id in cols)
    records = []
    anchors = claim_anchors(index)
    for row, links in rows:
        subject = claim_subject(row)
        if not subject and claim_kind(row).startswith("从权"):
            summary = clean_summary(row["summary"])
            if summary and not re.match(r"^(?:PDF|第\s*\d+\s*[页段]|抽取候选)", summary, re.I):
                subject = excerpt(summary, 42)
        subject = subject or "—"
        cells = []
        for id in cols:
            value = matrix_hit(issues[id], links[id], claim=row["claim"], show_id=False,
                               via=via_claim(row, issues[id])) if id in links else '<span class="mx-empty">—</span>'
            cells.append(f'<td>{value}</td>')
        records.append(f'<tr data-linked="{str(bool(links)).lower()}"><th scope="row"><a href="#{anchors[row["claim"]]}">{e(row["claim"])}</a></th>'
                       f'<td><span class="mx-subject">{e(subject)}</span><small>{e(claim_kind(row))}</small></td>{"".join(cells)}</tr>')
    switch = (f'<div class="mx-switch" role="group" aria-label="权项显示范围" hidden>'
              f'<button data-rows="linked" aria-pressed="true" aria-controls="claim-rows">有关联 {count} 项</button>'
              f'<button data-rows="all" aria-pressed="false" aria-controls="claim-rows">显示全部 {len(rows)} 项</button></div>') if rows else ""
    plot = (f'<div class="mx-plotwrap matbox" tabindex="0" role="region" aria-label="权项与意见关系">'
            f'<table class="mx-plot"><thead><tr><th>权项</th><th>技术主题及引用</th>{headers}</tr></thead>'
            f'<tbody id="claim-rows">{"".join(records)}</tbody></table></div>') if rows else ""
    global_items = ('<div class="mx-global"><b>全案事项</b>' + ' '.join(
        matrix_hit(item) + ' ' + e(problem_title(item)) for item in other) + '</div>') if other else ""
    count_note = f"{count} 项有关联，{len(rows)-count} 项未单列意见。" if rows else "本轮未提供权项索引。"
    return (f'<section id="atlas-map" class="mx-board" tabindex="-1"><h2 id="atlas-title">权项与意见关系图</h2>'
            f'<div class="mx-tools"><p>{count_note}</p>{switch}</div>{plot}{global_items}'
            '<p class="mx-preview" aria-live="polite" hidden>点选优先级标记可查看对应意见。</p></section>')


def technology_section(data):
    content = paragraphs(data.get("technology", []))
    if data.get("claim_index"):
        note = data.get("claim_path_note", "从属项继承其实际引用路径中的全部限定，再增加自身限定。兄弟项不自动组合；择一引用按各条路径分别核对。")
        items = "".join(f'<li><strong>{reading_text(row["claim"])}</strong> {reading_text(clean_summary(row["summary"]))}'
                        f'<small>路径：{e(row["path"])}</small></li>' for row in data["claim_index"])
        content += details("claim-paths", "权利要求路径与技术要点", paragraphs([note]) + f'<ul>{items}</ul>')
    return content


def archive_metadata(data):
    meta = [{"label": "审核版本", "text": data["version"]}, *data.get("meta", []),
            {"label": "审核阶段", "text": data["stage"]},
            {"label": "人工复核", "text": data.get("reviewer", "未指定，待复核")}]
    if len({row["label"] for row in meta}) != len(meta):
        raise ValueError("meta 不得重复审核版本、审核阶段或人工复核字段")
    return '<dl class="archive-meta">' + "".join(
        f'<div><dt>{e(row["label"])}</dt><dd>{reading_text(row["text"])}</dd></div>' for row in meta) + '</dl>'


def rights_warning(data, issues):
    trigger = next((item for item in issues if item["priority"] == "high" and item["status"] == "pending"
                    and (issue_assignment(item)[0] == "procedure" or item.get("blocking") is True)), None)
    text = data.get("rights_alert")
    target = next((item["id"] for item in issues
                   if text and issue_assignment(item)[0] == "procedure" and not issue_claims(item)), None)
    if text and not target:
        target = next((item["id"] for item in issues if issue_assignment(item)[0] == "procedure"), None)
    if not text and trigger:
        text = decision_for(trigger)["conclusion"]
        target = trigger["id"]
    if not text and any(row["label"] in ("权利基础提示", "风险预警") for row in data.get("meta", [])):
        text = "权利基础或程序状态有待核对，详见案件档案。"
    if not text:
        return ""
    link = (f'<a href="#issue-{e(target)}">查看 {e(target)} {icon("forward")}</a>' if target
            else f'<a href="#case-files">查看案件档案 {icon("forward")}</a>')
    return f'<div class="mx-warning"><p class="hero-warning">{icon("warning")}<strong>权利预警</strong> {reading_text(text)}</p>{link}</div>'


def header_fields(data):
    fields = {row["label"]: row["text"] for row in data.get("meta", [])}
    ident = fields.get("案件标识", "")
    number = fields.get("专利号") or fields.get("授权公告号") or fields.get("公开号")
    match = re.search(r"(?:授权公告号|申请公布号|公开号)\s*([A-Z]{2}\s*[\d ./-]+\s*[A-Z]\d*)", ident)
    if not number and match:
        number = match[1].strip()
    title = re.sub(r"\s*[·｜|]\s*专利审核报告$", "", report_title(data["title"]))
    if not number:
        match = re.search(r"\b[A-Z]{2}\s*\d[\d ./-]*\s*[A-Z]\d*\b", title)
        number = match[0] if match else ""
    if number:
        title = title.replace(number, "").strip(" ·|｜（）()") or data["title"]
    values = []
    for key in ("申请人", "专利权人", "权利人"):
        if fields.get(key):
            values.append(key + " " + re.split(r"[；;]", fields[key])[0])
            break
    for key in ("授权公告日", "申请公布日", "公开日", "公告日"):
        date = fields.get(key)
        match = re.search(key+r"\s*[:：]?\s*(\d{4}[-./年]\d{1,2}[-./月]\d{1,2}日?)",ident)
        if date or match:
            values.append(key + " " + (date or match[1]))
            break
    return title, number, "　·　".join(values)


def priority_tasks(issues, actions, phase=None):
    available = {a["issue"]:a for a in actions}
    order = {a["issue"]: i for i,a in enumerate(actions)}
    selected = sorted((i for i in issues if i["priority"] == "high" and i["status"] == "pending"),
                      key=lambda i: order.get(i["id"],len(order)))
    cards = []
    for item in selected:
        action = available.get(item["id"], {})
        step = (suggestions(item, phase)[0] if phase == "granted"
                else action.get("compact_next") or action.get("next") or decision_for(item)["next"])
        role = action.get("role") or ISSUE_ROLES[issue_assignment(item)[1]]
        claims = "、".join(issue_claims(item)) or "全案事项"
        cards.append(
            f'<a class="task-card" href="#issue-{e(item["id"])}"><span class="taskmeta">'
            f'<span class="code">{e(item["id"])}</span><span class="task-claims">{e(claims)}</span></span>'
            f'<strong>{e(problem_title(item))}</strong>'
            f'<span class="task-note"><span class="task-role">{e(role)}</span>'
            f'<span class="task-action">{reading_text(step)}</span></span></a>'
        )
    heading = (f'<div class="sectitle"><h2 id="priority-title">优先待办</h2>'
               f'<span>{len(cards)} 项高优先级</span></div>')
    content = '<div class="task-grid">' + "".join(cards) + '</div>' if cards else '<p>本轮没有待处理的高优先级意见。</p>'
    return heading + content



def search_answer(rows):
    items = []
    for key, label in SEARCH_COLUMNS:
        findings = dict.fromkeys((row[key]["status"], row[key]["basis"]) for row in rows)
        for status, basis in findings:
            items.append(
                f'<li><h4>{e(label)} {chip(status, SEARCH)}</h4><p>{reading_text(basis)}</p></li>'
            )
    return '<ul class="answer-list">' + "".join(items) + '</ul>'


def compact_search(groups, buttons):
    claims = "、".join(groups)
    statuses = " ".join(f'<span>{label} {chip("not_run", SEARCH)}</span>' for _, label in SEARCH_COLUMNS)
    scopes = []
    for claim, group in groups.items():
        number = CLAIM_LABEL.fullmatch(claim)
        suffix = number[1] if number else f"row-{len(scopes) + 1}"
        scope = "；".join(dict.fromkeys(row["scope"] for _, row in group))
        focus = "；".join(dict.fromkeys(row["focus"] for _, row in group if row.get("focus")))
        title = f'<strong>{e(claim)} </strong>' if len(groups) > 1 else ""
        if focus:
            scope = scope.rstrip("。！？") + "。待核问题 " + focus
        # Preserve the claim-level destination without an empty disclosure.
        scopes.append(f'<li id="search-{suffix}" tabindex="-1">{title}{reading_text(scope)}{buttons.get(claim, "")}</li>')
    return ('<div class="answer search-unrun">'
            f'<div class="search-unrun-head"><h3>本轮判断 · {e(claims)}</h3>'
            f'<div class="search-status">{statuses}</div></div>'
            '<p class="answer-conclusion">本轮尚无法判断新颖性和创造性。</p>'
            '<div class="search-unrun-meta"><div><b>检索范围</b><ul>'
            + "".join(scopes) + '</ul></div><span>对比文献：0 篇</span></div></div>')


def search_records(data, shared, related, references):
    groups = {}
    for position, row in enumerate(data["search"], 1):
        groups.setdefault(claim_key(row["claim"]), []).append((position, row))

    summaries = {claim_key(item["claim"]): clean_summary(item["summary"])
                 for item in data.get("claim_index", [])}
    buttons, worksheets = {}, []
    for i, (claim, group) in enumerate(groups.items(), 1):
        rows = [row for _, row in group]
        if needs_checklist(rows):
            target = f"worksheet-{i}"
            buttons[claim] = checklist_button(target, claim)
            worksheets.append(worksheet(target, claim, rows, summaries.get(claim, ""), references))
    extras = "".join(worksheets) + checklist_dialog(data["title"]) if worksheets else ""

    if groups and not references and all(
            not row.get("features") and not row.get("comparisons")
            and all(row[key]["status"] == "not_run" for key, _ in SEARCH_COLUMNS)
            for row in data["search"]):
        # Preserve any non-generic reasoning in the shared record, not as an empty claim table.
        bounds = []
        for claim, group in groups.items():
            for pos, row in group:
                for key, label in SEARCH_COLUMNS:
                    value = row[key]["basis"]
                    if value not in {"未执行，不能判断。", "本轮未执行，不能判断。"}:
                        anchor = f' id="search-basis-{pos}-{key}" tabindex="-1"' if len(value) > 140 else ""
                        bounds.append((f"{claim} · {label}", value, anchor))
        if bounds:
            shared += '<dl class="search-unrun-basis">' + "".join(
                f'<dt>{e(title)}</dt><dd{anchor}>{reading_text(value)}</dd>'
                for title, value, anchor in dict.fromkeys(bounds)) + '</dl>'
        sources = details("search-sources", "对比文献、检索范围与限制", shared, "record") if shared else ""
        return compact_search(groups, buttons) + '<div id="search-full" tabindex="-1">' + sources + '</div>' + extras

    search_issues = [issue for issue in data["issues"] if issue["section"] == "search"]
    answer_groups, links, records = {}, [], []
    has_focus = all(row.get("focus") for row in data["search"])
    scope_field = "focus" if has_focus else "scope"
    for i, (claim, group) in enumerate(groups.items(), 1):
        number = CLAIM_LABEL.fullmatch(claim)
        target = "search-" + (number[1] if number else f"row-{i}")
        rows = [row for _, row in group]
        issue_ids = {id for row in rows for id in list_strings(row.get("issues"))}
        explicit = [issue for issue in search_issues
                    if issue["id"] in issue_ids or claim in issue_claims(issue)]
        inferred = related.get(claim, {})
        matches = explicit or [issue for issue in search_issues if inferred.get(issue["id"])]
        issue = matches[0] if matches else None
        conclusion = ((issue or {}).get("decision") or {}).get("conclusion", "").strip()
        if conclusion and not re.match(r"^(?:详见|详情见|请参阅|参见)", conclusion):
            answer = f'<p class="answer-conclusion">{reading_text(conclusion)}</p>'
        else:
            answer = search_answer(rows)
        answer_groups.setdefault(answer, []).append(claim)

        scope = "<br>".join(reading_text(value) for value in dict.fromkeys(row[scope_field] for row in rows))
        status_items = []
        for key, label in SEARCH_COLUMNS:
            statuses = dict.fromkeys(row[key]["status"] for row in rows)
            badges = " ".join(chip(status, SEARCH) for status in statuses)
            status_items.append(f'<span>{e(label)} {badges}</span>')
        status_summary = '<div class="search-status">' + "".join(status_items) + '</div>'
        record_link = f'<a href="#{target}">{e(claim)} 核查记录 {icon("down")}</a>'
        issue_link = f' <a href="#issue-{e(issue["id"])}">{e(issue["id"])}</a>' if issue else ""
        links.append(((e(claim), scope, status_summary
                       + f'<div class="search-summary-links">{record_link}{issue_link}</div>'), ""))
        body = "".join(search_judgments(row, pos) + search_evidence_details(row, references) for pos, row in group)
        body += shared_feature_records(rows, references)
        if has_focus:
            scopes = dict.fromkeys(row["scope"] for _, row in group)
            body = '<div class="search-record-scope"><b>检索范围</b>' + paragraphs(scopes) + '</div>' + body
        result = details(target, e(claim) + " 核查记录", body, "record")
        if claim in buttons:
            result = f'<div class="check-entry">{result}{buttons[claim]}</div>'
        records.append(result)

    if len(answer_groups) == 1:
        overall = next(iter(answer_groups))
    elif answer_groups:
        overall = "".join('<div class="answer-claim">'
                          f'<h4>{e("、".join(claims))}</h4>{answer}</div>'
                          for answer, claims in answer_groups.items())
    else:
        overall = '<p>本轮无独立项检索记录。</p>'
    content = '<div class="answer"><h3>本轮判断</h3>' + overall + '</div>'
    if links:
        columns = ("独立权利要求", "待核问题" if has_focus else "检索范围", "判断与依据")
        content += '<div class="table-wrap search-summary">' + table(columns, links, "") + '</div>'
    content += '<div id="search-full" tabindex="-1">' + "".join(records)
    if shared:
        content += details("search-sources", "对比文献、检索范围与限制", shared, "record")
    return content + '</div>' + extras


def render(data, folder, source_folder=None, *, snapshot=None):
    validate_reference_origins(data, snapshot)
    source_folder = source_folder or folder
    coverage = {row["section"]: row for row in data["coverage"]}
    issues = sorted(data["issues"], key=lambda row: tuple(PRIORITY).index(row["priority"]))
    pending = [row for row in issues if row["status"] == "pending"]
    structured = data.get("schema_version", 1) >= 3
    section_first = {}
    for row in issues:
        section_first.setdefault(row["section"], row["id"])
    statuses = {row["status"] for row in issues}
    actions = data.get("actions", []) if structured else [
        {"issue": row["id"], "role": "待指派", "next": row["edits"][0]["operation"], "impact": row["title"]}
        for row in pending[:5]]
    action_order = {row["issue"]: index for index, row in enumerate(actions)}
    images = drawing_records(data, source_folder)
    guide, gallery = guide_and_gallery(data, images, details)
    issue_map = {row["id"]: row for row in issues}
    related, unassigned = claim_issue_index(data, issue_map)
    matrix = claim_matrix(data.get("claim_index", []), issue_map, related)
    archive_texts = claim_texts(data,source_folder)
    claim_targets = {claim_key(name): target for name, target in reversed(claim_anchors(data.get("claim_index", [])).items())}
    independent_claims = {claim_key(row["claim"]) for row in data.get("claim_index", []) if claim_kind(row) == "独权"}
    feature = feature_record(data, source_folder)
    feature_claims = independent_claims if feature else independent_claims & {claim_key(r["claim"]) for r in data["evidence"]}
    guide_section = section("guide", "一眼看懂本专利", '<div id="mechanism">'+guide+'</div>', "mechanism-card")
    todo = '<section id="todo" tabindex="-1"><div id="overview">' + priority_tasks(issues, actions, data.get("phase")) + matrix + '</div></section>'
    chapters = [("guide","专利导读",guide_section), ("todo","待办与权项",todo)]
    action_by_issue = {a["issue"]:a for a in actions}

    attached, unlinked = distribute_causal(data)
    counts = Counter(row["priority"] for row in issues)
    buttons = "".join(f'<button type="button" data-priority-filter="{key}" aria-pressed="{str(not key).lower()}"'
                      f'{" disabled" if not count else ""}>{label} {count}</button>'
                      for key, label, count in (("", "全部", len(issues)), ("high", "高", counts["high"]),
                                                 ("medium", "中", counts["medium"]), ("low", "低", counts["low"]))
                      if count)
    show_controls = len(issues) > 1 and (len(counts) > 1 or len(issues) > 2)
    controls = (f'<div class="issue-controls" hidden><div class="priority-pills" role="group" aria-label="按优先级切换">'
                f'{buttons}</div><button class="issue-toggle" type="button" hidden>展开全部意见</button>'
                '<output id="issue-count" class="visually-hidden" aria-live="polite"></output></div>') if show_controls else ""
    reference_by_id = {row["id"]: row for row in data.get("references", [])}
    groups = []
    for key, label in PRIORITY.items():
        group = [row for row in issues if row["priority"] == key]
        if group:
            if key == "high":
                group.sort(key=lambda row: action_order.get(row["id"], len(action_order)))
            cards = "".join(issue_card(row, structured, data, reference_by_id,
                                       "".join(attached.get(row["id"], ())), expanded=(key == "high" and row is group[0]),
                                       images=images, action=action_by_issue.get(row["id"]),
                                       claim_targets=claim_targets, feature_claims=feature_claims) for row in group)
            groups.append(f'<div class="priority-group" data-group="{key}"><h3>{label}</h3>{cards}</div>')
    tabs = ('<div class="issue-view-switch" role="tablist" aria-label="审核意见阅读顺序" hidden>'
            '<button id="priority-view-tab" type="button" role="tab" aria-controls="priority-view" '
            'aria-selected="true">按风险优先级查看</button>'
            '<button id="source-view-tab" type="button" role="tab" aria-controls="source-view" '
            'aria-selected="false" tabindex="-1">按原稿位置查看</button></div>')
    issue_content = (
        f'{tabs}<div id="priority-view" role="tabpanel" aria-labelledby="priority-view-tab">'
        f'{controls}<div class="issue-list">{"".join(groups) or "<p class=empty>本轮未单列审核意见，请查看覆盖范围与限制。</p>"}</div></div>'
        f'<div id="source-view" role="tabpanel" aria-labelledby="source-view-tab">'
        f'<h3 class="source-review-view-title">按原稿位置查看</h3>{source_review_view(data)}</div>')
    chapters.append(("issues", "审核意见", section("issues", "审核意见", issue_content)))
    evidence_filters = '<div class="toolbar" hidden>'
    claim_names = dict.fromkeys(row["claim"] for row in data["evidence"])
    evidence_filters += filter_control("claim-filter", "权利要求", "全部权项", {name: name for name in claim_names}, claim_names)
    evidence_filters += filter_control("visual-filter", "图示状态", "全部图示状态", VISUAL, [row["visual_status"] for row in data["evidence"]])
    evidence_filters += '<button id="reset-evidence" type="button">重置筛选</button><output id="evidence-count" aria-live="polite"></output></div>'
    evidence = ('<p class="intro">逐行保留权项原文、说明书位置、附图观察和支持判断。同一权项的不同分支分别记录。</p>' + evidence_filters +
                '<p class="empty filter-empty" id="evidence-empty" hidden>没有符合当前筛选条件的权项记录。</p>' +
                '<div class="table-wrap">' + evidence_table(data["evidence"]) + '</div>')
    claims = claim_index(data, (related, unassigned), archive_texts)
    feature_title = f'{len(data["evidence"])} 项权项特征逐条对照表' if data["evidence"] else "权项原文与支持对照"
    if not feature:
        source_rows = [((reading_text(r["claim"]),reading_text(r["feature"]),f'<a href="#evidence-record-{i}">查看出处</a>'),"")
                       for i,r in enumerate(data["evidence"],1) if claim_key(r["claim"]) in independent_claims]
        if source_rows:
            feature = '<div class="table-wrap">' + table(("独权","记录中的特征","出处"),source_rows,"") + '</div>'
    technology = technology_section(data)
    quick = claims + (details("feature-matrix","独权特征矩阵",feature) if feature else "")
    quick += details("mechanism-details","结构与工作原理",technology) if technology else ""
    quick += details("evidence", feature_title, evidence, "matrix")
    figures = '<p class="intro">“图示可见”只表示下列观察已经核读；未在图中显示的事实另行核实。</p>'
    figures += '<div class="table-wrap">' + figures_table(data["figures"]) + '</div>'
    if data.get("figure_notes"):
        records = [((reading_text(row["label"]), reading_text(row["text"]), reading_text(row["source"])), "") for row in data["figure_notes"]]
        figures += details("figure-notes", "附图与标号补充记录", '<div class="table-wrap">' + table(("核对项", "记录与建议", "位置"), records, "") + '</div>')
    audit = data.get("figure_audit")
    if data.get("schema_version", 1) >= 5:
        labels = {"checked": "已逐图核对", "partial": "附图核对未齐", "not_applicable": "不涉及附图"}
        mark_states = {"match": "一致", "suspect": "编号疑点", "unclear": "无法确认", "text_label": "图中文字"}
        figures += paragraphs([labels[audit["status"]], audit.get("reason", "")])
        legend = {row["mark"]: row for row in audit["legend"]}
        audit_rows = []
        for view in audit["views"]:
            place = reading_text(view["figure"] + " · " + view["page"] + " · " + view["description_ref"])
            if not view["marks"]:
                audit_rows.append(((place, "—", "—", reading_text(view["reason"])), ""))
            for mark in view["marks"]:
                ref = legend.get(mark.get("legend_mark", mark["mark"] if mark["status"] == "match" else None))
                definition = reading_text(f'{ref["mark"]} {ref["name"]} · {ref["source"]}') if ref else "—"
                note = reading_text(mark_states[mark["status"]] + " " + mark.get("note", ""))
                if mark.get("issue"):
                    note += " " + issue_link(mark["issue"], mark["issue"])
                audit_rows.append(((place, reading_text(mark["mark"] + " · " + mark["target"]), definition, note), ""))
        for row in audit["legend"]:
            if row.get("not_located_reason"):
                audit_rows.append((("说明书反查", "—", reading_text(row["mark"] + " " + row["name"] + " · " + row["source"]),
                                    reading_text(row["not_located_reason"])), ""))
        if audit_rows:
            figures += details("figure-audit", "逐图编号与说明书核对", '<div class="table-wrap">' +
                               table(("图号、页码与图说", "图中编号及位置", "说明书记载", "核对结果"), audit_rows, "") + '</div>')
    quick += details("figures", "逐图核查与标号记录", figures, "figure-table")
    quick += gallery
    if data.get("conditions"):
        rows_html = [((reading_text(row["condition"]), reading_text(row["behavior"]),
                       reading_text(row["source"]) + '<p>' + issue_links(row["issues"]) + '</p>'), "") for row in data["conditions"]]
        conditions = paragraphs([data.get("conditions_intro", "按触发条件、动作和后续状态核对；未公开的阈值和恢复条件须明确标注。")])
        conditions += '<div class="table-wrap">' + table(("工况", "触发、动作与后续状态", "原文位置与意见"), rows_html, "") + '</div>'
        quick += details("conditions", "控制与工况", conditions)
    if unlinked:
        quick += details("unlinked-causal", "未单列审核意见的因果证据", "".join(unlinked))

    search = ""

    if reference_by_id:
        search += '<div id="reference-patents"><h3>对比文献与日期</h3><ul class="reference-list">' + "".join(
            f'<li id="ref-{e(row["id"])}" tabindex="-1"><b>{e(row["id"])} · {e(row["title"])}</b>'
            + paragraphs(reference_summary(row)) + f'<a href="{e(row["url"])}" target="_blank" rel="noopener">核对公开原文</a></li>'
            for row in reference_by_id.values()) + '</ul></div>'
    if data.get("search_common") or data.get("search_log"):
        search += '<div class="search-scope" id="search-scope"><h3>共同检索范围与局限</h3>' + paragraphs([data["search_common"]] if data.get("search_common") else [])
        if data.get("search_log"):
            records = [((e(row["label"]), reading_text(row["text"])), "") for row in data["search_log"]]
            search += details("search-log", "检索记录及待补项目", '<div class="table-wrap">' + table(("记录项", "本次记录与缺口"), records, "") + '</div>')
        search += '</div>'
    if data["search"]:
        search += f'<p class="reading-note">{SEARCH_HISTORY_NOTE}</p>'
    prior = '<div id="search">' + search_records(data, search, related, reference_by_id) + '</div>'
    chapters.append(("prior","现有技术检索",section("prior","现有技术与创造性检索",prior,"search-table")))

    coverage_html = []
    for key, label in SECTIONS.items():
        row = coverage[key]
        if key in section_first:
            name = f'<a class="section-link" href="#issue-{e(section_first[key])}">{label}</a>'
            note = ""
        else:
            name = f'<span class="section-link" data-coverage-section="{key}">{label}</span>'
            note = "本分项未单列审核意见。" if row["status"] == "reviewed" else ""
        coverage_note = f'<small class="coverage-note">{note}</small>' if note else ""
        coverage_html.append(f'<div class="coverage-row"><div>{name}<small>{e(row["note"])}</small>'
                             f'{coverage_note}</div>{chip(row["status"], COVERAGE)}</div>')
    delivery_rows = []
    for row in data["deliverables"]:
        name = e(row["name"])
        if "file" in row:
            if not (folder / row["file"]).is_file():
                raise ValueError(f'已交付文档不存在于报告目录：{row["file"]}')
            name = f'<a href="{quote(row["file"])}" download>{name}</a>'
        delivery_rows.append(((name, chip(row["status"], DELIVERY), e(row.get("review", "未记录人工复核完成")), text_cell(row["note"])), ""))
    delivery = '<div class="coverage">' + "".join(coverage_html) + '</div><div class="table-wrap delivery-table">'
    delivery += table(("交付项", "文件交付", "人工复核", "说明"), delivery_rows, "本轮无文档交付记录。") + '</div>'
    gaps = data.get("gaps", []) if structured else [row for row in coverage.values() if row["status"] in GAP_STATUSES][:3]
    history = [PROCEDURE_HISTORY_NOTE] if any(item["section"] == "filing" for item in issues) else []
    context = ('<h3>原审核记录与核查范围</h3><p>以下保留原记录供复核，不作当前结论。</p>'
               + paragraphs([*history, data["conclusion"]]))
    for row in data.get("conclusions", []):
        context += f'<h4>{e(row["label"])}</h4>' + paragraphs([row["text"]])
    context += paragraphs([SECTIONS[row["section"]] + " · " + row["note"] for row in gaps])
    context += '<h4>原待办依据</h4>' + paragraphs([
        f'{row["issue"]} · {row["role"]} · {row["impact"]}。{row["next"]}' for row in actions])
    context += ('<div id="causal-review" tabindex="-1"><h4 id="causal-review-title">因果记录范围</h4>'
                + paragraphs([(data.get("causal_review") or {}).get("scope", "")]) + causal_overview(data) + '</div>')
    if data.get("amendment_options"):
        context += amendment_section(data["amendment_options"])
    context += details("reading-guide", "如何阅读意见和候选改法", paragraphs(
        ["意见编号用于关联证据。待核事项、处理进度和法律判断分别记录。"] +
        ([f'本轮处理进度均为“{ISSUE[next(iter(statuses))]}”。'] if len(statuses) == 1 else []) +
        data.get("reading_guide", [])))
    archive = archive_metadata(data) + context + (
        '<section id="delivery" class="section delivery-section" aria-labelledby="delivery-title">'
        '<h3 id="delivery-title">范围与交付</h3>' + delivery + '</section>')
    archive = '<div id="quick-reference">' + quick + '</div>' + details("case-files","案件档案与核查边界",archive,"case-files")
    chapters.append(("sources", "核查底稿", details("sources","核查底稿与过程留痕",archive,"archivebox")))
    navigation = "".join(f'<a href="#{id}">{label}</a>' for id,label,_ in chapters)
    heading, number, metadata = header_fields(data)
    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        title=e(report_title(data["title"])),heading=e(heading),report_label=e(number or data["stage"]),
        brand_icon=icon("document"), up_icon=icon("up"), close_icon=icon("close"),
        hero_warnings=rights_warning(data,issues),claim_count=len(data.get("claim_index",[])),issue_count=len(issues),
        header_meta=e(metadata),navigation=navigation,body="\n".join(content for _,_,content in chapters),

        styles=(TEMPLATE.parent / "review-report.css").read_text(encoding="utf-8"),
        script=(TEMPLATE.parent / "review-report.js").read_text(encoding="utf-8"))


def load_review(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise ValueError("审稿记录不可超过 2 MiB")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)


def main():
    from report_static import validate_report_html

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="UTF-8 审稿记录 JSON")
    parser.add_argument("--output", required=True, type=Path, help="离线 HTML 报告的新文件路径")
    parser.add_argument("--snapshot", type=Path, help="核对来自原稿的对比文献出处")
    parser.add_argument("--matrix-output", type=Path, help="同时输出同源独权特征矩阵 Markdown")
    args = parser.parse_args()
    try:
        data = validate(load_review(args.input))
        from extract_draft import load_snapshot, write_outputs

        snapshot = load_snapshot(args.snapshot) if args.snapshot else None
        if snapshot is not None:
            from draft_quotes import check_review_quotes

            warnings = []
            errors, _ = check_review_quotes(data, snapshot, warnings=warnings)
            for notice in warnings:
                print(f"原文校验提示：{notice}", file=sys.stderr)
            if errors:
                raise ValueError("原文回源失败：\n" + "\n".join(errors))
        if args.output.suffix.lower() != ".html":
            raise ValueError("输出文件扩展名应为 .html")
        content = render(data, args.output.parent, args.input.parent, snapshot=snapshot)
        validate_report_html(content, data)
        outputs = [(args.output, content.encode("utf-8"))]
        if args.matrix_output:
            if args.matrix_output.suffix.lower() != ".md":
                raise ValueError("独权特征矩阵扩展名应为 .md")
            outputs.append((args.matrix_output, render_commercial_matrix(data).encode("utf-8")))
        write_outputs(*outputs)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"无法生成报告：{error}\n")
    print(f"已生成离线专利审核报告：{args.output}（锚点、阅读入口和内嵌图片静态检查通过）")


if __name__ == "__main__":
    main()
