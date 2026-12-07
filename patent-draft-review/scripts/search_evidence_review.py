"""Validate and display reviewed claims against individual prior-art disclosures."""

import re
from unicodedata import normalize

from review_common import chip, e, issue_rows, paragraphs, reading_text, record, require_unique, rows, source_links


def validate_comparison(item, path, features, reference_ids):
    record(item, path, ("id", "reference_id", "scheme", "eligibility"))
    if item["reference_id"] not in reference_ids:
        raise ValueError(f"{path}.reference_id 须引用文献目录中的单篇文献")
    mapped = {}
    for feature, feature_path in issue_rows(item, "features", path, ("feature_id", "reason")):
        record(feature, feature_path, choices={"status": ("disclosed", "not_disclosed", "unverified")})
        record(feature, feature_path, tuple(key for key in ("location", "quote", "checked_scope") if key in feature))
        fid = feature["feature_id"]
        if fid not in features or fid in mapped:
            raise ValueError(f"{feature_path}.feature_id 未登记或重复")
        if feature["status"] != "unverified":
            record(feature, feature_path, ("location", "quote"))
        if feature["status"] == "not_disclosed":
            record(feature, feature_path, ("checked_scope",))
        mapped[fid] = feature
    if set(mapped) != set(features):
        raise ValueError(f"{path}.features 须逐项覆盖全部特征，缺证据的特征标 unverified")
    combination = record(item.get("combination"), f"{path}.combination", ("reason",),
                         {"status": ("complete", "incomplete", "unverified")})
    if "location" in combination:
        record(combination, f"{path}.combination", ("location",))
    if combination["status"] != "unverified":
        record(combination, f"{path}.combination", ("location",))
    if combination["status"] == "complete" and any(row["status"] != "disclosed" for row in mapped.values()):
        raise ValueError(f"{path}.combination 完整组合须在本单篇方案中公开全部特征")
    return mapped


def require_checked_comparison(item, path):
    if item["combination"]["status"] == "unverified" or any(
            row["status"] == "unverified" for row in item["features"]):
        raise ValueError(f"{path} 有待核特征或组合，不能标已核查")


def validate_inventiveness(judgment, path, comparisons, features):
    record(judgment, path, ("starting_comparison_id", "effect", "technical_problem"))
    starting_id = judgment["starting_comparison_id"]
    if starting_id not in comparisons:
        raise ValueError(f"{path}.starting_comparison_id 未登记")
    starting = comparisons[starting_id]
    require_checked_comparison(starting, path)
    differences = judgment.get("difference_ids")
    source_links(differences, features, f"{path}.difference_ids")
    actual = {row["feature_id"] for row in starting["features"] if row["status"] == "not_disclosed"}
    if set(differences) != actual:
        raise ValueError(f"{path}.difference_ids 须与起点方案未公开的特征逐项一致")
    if not differences and starting["combination"]["status"] != "complete":
        raise ValueError(f"{path} 须将缺失的配合关系或条件列为区别特征")
    combination_path = f"{path}.combination"
    combination = record(judgment.get("combination"), combination_path, ("reason",),
                         {"status": ("supported", "unsupported", "not_needed")})
    evidence = list(issue_rows(combination, "evidence", combination_path,
                              ("comparison_id", "location", "quote", "reason"), required=False))
    covered = set()
    for row, row_path in evidence:
        cid = row["comparison_id"]
        if cid not in comparisons:
            raise ValueError(f"{row_path}.comparison_id 未登记")
        require_checked_comparison(comparisons[cid], row_path)
        source_links(row.get("feature_ids"), actual, f"{row_path}.feature_ids")
        if not row["feature_ids"]:
            raise ValueError(f"{row_path}.feature_ids 须关联区别特征")
        if combination["status"] == "supported":
            disclosed = {feature["feature_id"] for feature in comparisons[cid]["features"]
                         if feature["status"] == "disclosed"}
            if not set(row["feature_ids"]) <= disclosed:
                raise ValueError(f"{row_path} 结合依据所指特征须有公开证据")
        covered.update(row["feature_ids"])
    if combination["status"] == "not_needed":
        if differences or evidence:
            raise ValueError(f"{combination_path} 存在区别特征时须记录结合依据或缺乏依据的理由")
    elif not differences:
        raise ValueError(f"{combination_path} 无区别特征时应记录 not_needed 并说明理由")
    elif combination["status"] == "supported" and covered != actual:
        raise ValueError(f"{combination_path} 结合依据须覆盖全部区别特征")
    elif combination["status"] == "unsupported":
        record(combination, combination_path, ("checked_scope",))


def validate_search_evidence(data):
    """Require reviewable feature evidence before a reviewed label, for every schema."""
    reference_ids = {row["id"] for row in data.get("references", [])}
    for item, path in rows(data, "search"):
        validate_search_row(item, path, reference_ids)
    validate_search_coverage(data)
    validate_reference_records(data)


def validate_search_row(item, path, reference_ids):
    if "suggested_terms" in item:
        terms = item["suggested_terms"]
        if not isinstance(terms, dict) or set(terms) - {"zh", "en"}:
            raise ValueError(f"{path}.suggested_terms 须为带 zh 或 en 的对象")
        for lang, values in terms.items():
            if (not isinstance(values, list) or len(values) > 50 or
                    any(not isinstance(word, str) or not word.strip() or len(word) > 200 for word in values)):
                raise ValueError(f"{path}.suggested_terms.{lang} 须为 0–50 个不超过 200 字的非空词组")
    reviewed = any(item[key]["status"] == "reviewed" for key in ("novelty", "inventiveness"))
    if not reviewed and "features" not in item and "comparisons" not in item:
        return True
    feature_rows = list(issue_rows(item, "features", path, ("id", "text", "claim_location")))
    require_unique([row["id"] for row, _ in feature_rows], f"{path}.features.id")
    features = {row["id"]: row for row, _ in feature_rows}
    comparisons = {}
    for comparison, comparison_path in issue_rows({**item, "comparisons": item.get("comparisons", [])},
                                                 "comparisons", path, ("id",), required=reviewed):
        validate_comparison(comparison, comparison_path, features, reference_ids)
        if comparison["id"] in comparisons:
            raise ValueError(f"{comparison_path}.id 不得重复")
        comparisons[comparison["id"]] = comparison
    novelty = item["novelty"]
    if novelty["status"] == "reviewed":
        for comparison in comparisons.values():
            require_checked_comparison(comparison, f"{path}.novelty / {comparison['id']}")
        record(novelty, f"{path}.novelty", choices={
            "result": ("complete_combination_found", "not_found_in_scope")})
        complete = any(row["combination"]["status"] == "complete" for row in comparisons.values())
        if complete != (novelty["result"] == "complete_combination_found"):
            raise ValueError(f"{path}.novelty.result 与单篇文献的完整组合记录矛盾")
    if item["inventiveness"]["status"] == "reviewed":
        validate_inventiveness(item["inventiveness"], f"{path}.inventiveness", comparisons, features)
    return True


def validate_search_coverage(data):
    search_coverage = next(row for row in data["coverage"] if row["section"] == "search")
    if search_coverage["status"] == "reviewed" and (not data["search"] or any(
            item[key]["status"] != "reviewed" for item in data["search"] for key in ("novelty", "inventiveness"))):
        raise ValueError("检索覆盖标已核查时，各独权的新颖性与创造性均须有已核查证据")


DISCLOSURE = {"disclosed": "已公开", "not_disclosed": "核读范围内未公开", "unverified": "待核"}
COMBINATIONS = {"complete": "同一方案完整公开", "incomplete": "未公开完整组合", "unverified": "组合待核"}
COMBINATION_BASIS = {"supported": "有结合依据", "unsupported": "本轮缺乏结合依据", "not_needed": "无区别特征"}
EVIDENCE_FIELDS = ("location", "quote", "checked_scope", "reason")


def common_limits(comparison):
    """Only lift claims about this scope that occur in every feature of the same scheme."""
    rows = comparison["features"]
    if not rows:
        return {}
    limits = {}
    for key in ("checked_scope", "reason"):
        value = rows[0].get(key)
        # Keep unique reasons locally. A fully unverified scheme can share its explanation.
        if key == "reason" and not all(
                row["status"] == "unverified" and not row.get("location") and not row.get("quote")
                and row.get("checked_scope") == rows[0].get("checked_scope") for row in rows):
            continue
        if value and all(row.get(key) == value for row in rows):
            limits[key] = value
    return limits


# Treat only independently labeled ISO dates as removable title fields.
LABELED_DATE = r"(授权公告日|授权日|公开日|公布日)[ \t]*[：:]?[ \t]*([0-9]{4}-[0-9]{2}-[0-9]{2})"
TITLE_DATE = re.compile(r"[，,][ \t]*" + LABELED_DATE + r"[ \t]*(?=[，,]|$)")
ELIGIBILITY_DATE = re.compile(r"(?:^|[，,；;。])[ \t]*" + LABELED_DATE + r"(?=[ \t，,；;。]|$)")


def without_repeated_card_date(title, schemes):
    dates = [set(ELIGIBILITY_DATE.findall(comparison["eligibility"])) for comparison, _, _ in schemes]
    shared = set.intersection(*dates) if dates else set()

    def keep_if_distinct(match):
        label, date = match.groups()
        # A same-day 授权公告日 in the body is more specific than the short title label.
        if (label, date) in shared or (label == "授权日" and ("授权公告日", date) in shared):
            return ""
        return match[0]

    return TITLE_DATE.sub(keep_if_distinct, title)


def document_card(ref_id, schemes, reference):
    title = reference["title"]
    # Reference titles may already begin with their citation label.
    if title.startswith(ref_id + "：") or title.startswith(ref_id + ":") or title.startswith(ref_id + " "):
        title = title[len(ref_id):].lstrip("：: ")
    title = without_repeated_card_date(title, schemes)
    heading = f'<h4><a href="#ref-{e(ref_id)}" class="feature-number">{e(ref_id)}</a> {reading_text(title)}</h4>'
    body = []
    for comparison, _, limits in schemes:
        if len(schemes) > 1:
            body.append(f'<b class="scheme-label">{e(comparison["id"])}</b>')
        body.append(f'<p class="document-scheme">{reading_text(comparison["scheme"])}</p>')
        body.append(f'<p class="document-eligibility">{reading_text(comparison["eligibility"])}</p>')
        if limits:
            body.append('<div class="document-limit">' + paragraphs(dict.fromkeys(limits.values())) + '</div>')
    return '<article class="search-document">' + heading + "".join(body) + '</article>'


def comparison_cell(schemes, feature_id):
    parts = []
    for comparison, features, limits in schemes:
        if feature_id is None:
            row = comparison["combination"]
            label = chip(row["status"], COMBINATIONS)
            content = paragraphs(row[key] for key in ("location", "reason") if row.get(key))
        else:
            row = features[feature_id]
            label = chip(row["status"], DISCLOSURE)
            content = paragraphs(row[key] for key in EVIDENCE_FIELDS if row.get(key) and key not in limits)
        marker = f'<small class="scheme-label">{e(comparison["id"])}</small>' if len(schemes) > 1 else ""
        parts.append(f'<div class="feature-evidence">{marker}{label}{content}</div>')
    return '<td>' + "".join(parts) + '</td>'


def feature_matrix(features, documents):
    header = "".join(f'<th scope="col">{e(ref_id)}</th>' for ref_id, _ in documents)
    body = []
    for feature in features:
        fid = feature["id"]
        claim = (f'<span class="feature-number">{e(fid)}</span> {reading_text(feature["text"])}'
                 f'<small class="feature-location">{reading_text(feature["claim_location"])}</small>')
        cells = "".join(comparison_cell(schemes, fid) for _, schemes in documents)
        body.append(f'<tr><th scope="row">{claim}</th>{cells}</tr>')
    if documents:
        combined = "".join(comparison_cell(schemes, None) for _, schemes in documents)
        body.append(f'<tr class="feature-combination"><th scope="row">组合判断</th>{combined}</tr>')
    return (f'<div class="feature-matrix-wrap" tabindex="0" role="region" aria-label="横向滚动查看逐特征对比">'
            f'<table class="feature-matrix"><thead><tr><th scope="col">特征原文及位置</th>{header}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def search_evidence_details(item, references):
    if not item.get("features") or not item.get("comparisons"):
        return ""
    documents = {}
    for comparison in item.get("comparisons", []):
        by_feature = {row["feature_id"]: row for row in comparison["features"]}
        documents.setdefault(comparison["reference_id"], []).append((comparison, by_feature, common_limits(comparison)))
    entries = list(documents.items())
    content = '<h4>逐特征现有技术证据</h4>'
    # Split a long source list into groups so no table needs more than three source columns in print.
    for i in range(0, max(1, len(entries)), 3):
        group = entries[i:i + 3]
        if group:
            content += '<div class="search-documents">' + "".join(
                document_card(ref_id, schemes, references[ref_id]) for ref_id, schemes in group) + '</div>'
        content += feature_matrix(item["features"], group)
    judgment = item["novelty"]
    if judgment["status"] == "reviewed":
        content += paragraphs(["新颖性组合核对结果", "已发现单篇完整组合" if judgment["result"] == "complete_combination_found" else "本轮文献方案中未发现完整组合"])
    judgment = item["inventiveness"]
    if judgment["status"] == "reviewed":
        content += '<h4>区别特征与结合依据</h4>'
        content += paragraphs(["起点方案 " + judgment["starting_comparison_id"],
                               "区别特征 " + ("、".join(judgment["difference_ids"]) or "无"),
                               "区别带来的效果 " + judgment["effect"],
                               "实际技术问题 " + judgment["technical_problem"]])
        combination = judgment["combination"]
        content += paragraphs([COMBINATION_BASIS[combination["status"]], combination["reason"], combination.get("checked_scope", "")])
        for row in combination["evidence"]:
            content += paragraphs(["结合证据 " + row["comparison_id"] + " · " + "、".join(row["feature_ids"]),
                                   row["location"], row["quote"], row["reason"]])
    return content


READ_SCOPES = {
    "abstract_only": "仅摘要", "partial_description": "部分说明书或已定位节选",
    "full_claims_and_desc": "完整权利要求与说明书", "with_drawings": "已核附图，全文范围未确认",
}
MAPPING_STATUS = {
    "disclosed": "在已核位置找到对应披露", "not_found_in_scope": "在已核部分未找到",
    "unverified": "待核",
}
FULL_TEXT_NEGATIVE = re.compile(r"(?:全文|全篇|整篇).{0,8}(?:未出现|未公开|未披露|未找到|没有|无此)")
REFERENCE_FIELDS = ("publication_number", "source_origin", "read_scope", "feature_mappings")
MATRIX_COLUMNS = (
    ("description", "原始说明书支持"), ("product_evidence", "公开资料、拆机、测试或内部证据"),
    ("alternatives", "替代方案、效果与改权依据"), ("decision", "保留／建议修改／待确认及理由"),
)


def publication(value):
    return re.sub(r"\s+", "", normalize("NFKC", value).upper())


def publication_in(value, text):
    number = publication(value)
    text = normalize("NFKC", text).upper()
    pattern = r"[ \t\r\n]*".join(re.escape(letter) for letter in number)
    return re.search(rf"(?<![A-Z0-9]){pattern}(?![A-Z0-9])", text) is not None


def reference_records(data):
    if "references" not in data:
        return []
    return [(row, path) for row, path in rows(data, "references")
            if any(field in record(row, path, ("id", "note")) for field in REFERENCE_FIELDS)]


def claim_number(value):
    match = re.fullmatch(r"(?:权(?:利要求)?\s*)?([1-9][0-9]*)", value)
    if not match:
        raise ValueError(f"独权特征须关联可识别的权项编号：{value}")
    return int(match[1])


def validate_reference_records(data):
    records = reference_records(data)
    features = {}
    for item, path in rows(data, "search"):
        if not item.get("features") or not records:
            continue
        for feature in item["features"]:
            key = (claim_number(item["claim"]), feature["id"])
            if key in features:
                raise ValueError(f"{path} 同一权项的特征编号重复：{feature['id']}")
            features[key] = feature
            if "commercial" in feature:
                record(feature["commercial"], f"{path}.features.{feature['id']}.commercial",
                       tuple(key for key, _ in MATRIX_COLUMNS))

    seen = set()
    for ref, path in records:
        record(ref, path, ("publication_number",), {"read_scope": READ_SCOPES})
        number = publication(ref["publication_number"])
        if not re.fullmatch(r"[A-Z]{2}[0-9][0-9A-Z./-]*", number) or number in seen:
            raise ValueError(f"{path}.publication_number 须为唯一公开号")
        seen.add(number)
        origin = record(ref.get("source_origin"), f"{path}.source_origin", choices={
            "kind": ("draft_bibliographic", "draft_paragraph", "external")})
        if origin["kind"] == "draft_bibliographic":
            if type(origin.get("page")) is not int or origin["page"] < 1 or origin.get("inid") != "56":
                raise ValueError(f"{path}.source_origin 须提供公报页和 INID 56")
        elif origin["kind"] == "draft_paragraph":
            record(origin, f"{path}.source_origin", ("paragraph_label",))
            if not re.fullmatch(r"\d{4,}", origin["paragraph_label"]):
                raise ValueError(f"{path}.source_origin.paragraph_label 须为正文印刷段号，例如 0056")
            if "page" in origin and (type(origin["page"]) is not int or origin["page"] < 1):
                raise ValueError(f"{path}.source_origin.page 须为正整数")
        else:
            record(origin, f"{path}.source_origin", ("location",))

        mapped = set()
        for row, row_path in issue_rows(ref, "feature_mappings", path, ("claim", "feature_id"), required=False):
            record(row, row_path, choices={"status": MAPPING_STATUS})
            key = (claim_number(row["claim"]), row["feature_id"])
            if key not in features or key in mapped:
                raise ValueError(f"{row_path} 对应的权项特征未登记或重复")
            mapped.add(key)
            if row["status"] != "unverified":
                record(row, row_path, ("location", "reason"))
            if row["status"] == "disclosed":
                record(row, row_path, ("quote",))
            for field in ("location", "reason", "quote"):
                if field in row:
                    record(row, row_path, (field,))
        if ref["read_scope"] != "full_claims_and_desc":
            prose = [ref["note"], *(row.get("reason", "") for row in ref["feature_mappings"])]
            # A free-text summary about this reference must honor the same reading boundary.
            named = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(ref['id'])}(?![A-Za-z0-9_-])")
            summaries = [data.get("search_common", ""), *(row["text"] for row in data.get("search_log", []))]
            for item in data.get("search", []):
                summaries.extend(item.get(key, "") for key in ("scope", "focus"))
                summaries.extend(item[key]["basis"] for key in ("novelty", "inventiveness"))
            prose.extend(value for value in summaries if named.search(value))
            if any(FULL_TEXT_NEGATIVE.search(value) for value in prose):
                raise ValueError(f"{path} 部分核查时须用「在已核部分未找到」记录未找到的特征")
            for item in data.get("search", []):
                for comparison in item.get("comparisons", []):
                    if comparison["reference_id"] == ref["id"] and any(
                            row["status"] == "not_disclosed" for row in comparison["features"]):
                        raise ValueError(f"{path} 部分核查的未找到项须记入 feature_mappings，方案对比仍标待核")


def origin_label(origin):
    if origin["kind"] == "draft_bibliographic":
        return f'公报第 {origin["page"]} 页 (56) 对比文件'
    if origin["kind"] == "draft_paragraph":
        prefix = f'第 {origin["page"]} 页 ' if "page" in origin else ""
        return f'{prefix}说明书 [{origin["paragraph_label"]}]'
    return origin["location"]


def validate_reference_origins(data, snapshot):
    anchored = [(ref, path) for ref, path in reference_records(data)
                if ref["source_origin"]["kind"] != "external"]
    if not anchored:
        return
    if snapshot is None:
        raise ValueError("文献出处指向原稿时须提供 --snapshot 或 --source")
    if not data.get("source_sha256") or data["source_sha256"] != snapshot.get("source_sha256"):
        raise ValueError("文献出处快照与审稿数据的原稿指纹不一致")

    for ref, path in anchored:
        origin = ref["source_origin"]
        page = origin.get("page")
        candidates = [row for row in snapshot["paragraphs"] if page is None or row.get("page") == page]
        if origin["kind"] == "draft_bibliographic":
            text = "\n".join(normalize("NFKC", row["text"]) for row in candidates)
            evidence = []
            for match in re.finditer(r"(?m)^\s*\(56\)\s*对比文件", text):
                field = re.split(r"\([0-9]{2}\)", text[match.end():], maxsplit=1)[0]
                evidence.append(re.split(r"审查员|权利要求书|说明书摘要", field, maxsplit=1)[0])
        else:
            label = re.escape(origin["paragraph_label"])
            pattern = re.compile(rf"(?m)^\s*\[{label}\]")
            evidence = []
            for row in candidates:
                text = normalize("NFKC", row["text"])
                match = pattern.search(text)
                if match:
                    evidence.append(re.split(r"(?m)^\s*\[\d{4,}\]", text[match.end():], maxsplit=1)[0])
        if not any(publication_in(ref["publication_number"], value) for value in evidence):
            raise ValueError(f'{path}.source_origin {ref["id"]}：{origin_label(origin)} 未找到对应公开号 {ref["publication_number"]}')


def reference_summary(ref):
    if "read_scope" not in ref:
        return [ref["note"]]
    return [f'出处 · {origin_label(ref["source_origin"])}',
            f'核读范围 · {READ_SCOPES[ref["read_scope"]]}', ref["note"]]


def feature_findings(item, feature, references, *, include_comparisons=False):
    claim = claim_number(item["claim"])
    findings = []
    mapped = set()
    for ref in references.values():
        for mapping in ref.get("feature_mappings", []):
            if claim_number(mapping["claim"]) != claim or mapping["feature_id"] != feature["id"]:
                continue
            mapped.add(ref["id"])
            parts = [ref["id"] + " · " + MAPPING_STATUS[mapping["status"]]]
            parts.extend(mapping[key] for key in ("location", "quote", "reason") if mapping.get(key))
            if mapping["status"] == "not_found_in_scope":
                parts.append("需核对等效技术关系，例如电路连接，并核对术语")
            findings.append("。".join(part.rstrip("。") for part in parts))
    if include_comparisons:
        for comparison in item.get("comparisons", []):
            ref_id = comparison["reference_id"]
            if ref_id in mapped:
                continue
            cell = next(row for row in comparison["features"] if row["feature_id"] == feature["id"])
            parts = [f'{ref_id} · {comparison["scheme"]} · {DISCLOSURE[cell["status"]]}']
            parts.extend(cell[key] for key in EVIDENCE_FIELDS if cell.get(key))
            findings.append("。".join(part.rstrip("。") for part in parts))
    return findings


def shared_feature_records(items, references):
    if not any(ref.get("feature_mappings") for ref in references.values()):
        return ""
    findings = []
    for item in items:
        for feature in item.get("features", []):
            notes = feature_findings(item, feature, references)
            if notes:
                label = f'{feature["id"]} · {feature["text"]}'
                findings.append(f'<dt>{reading_text(label)}</dt><dd>{paragraphs(notes)}</dd>')
    return "<h4>文献逐特征核读记录</h4><dl>" + "".join(findings) + "</dl>" if findings else ""


def markdown_cell(text):
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def render_commercial_matrix(data):
    references = {row["id"]: row for row, _ in reference_records(data)}
    lines = [f'# {data["title"]} · 独权特征矩阵', ""]
    for item in data["search"]:
        if not item.get("features"):
            raise ValueError("输出独权特征矩阵时须登记各独权的 search.features")
        lines.extend([f'## {item["claim"]}', "", item["scope"], ""])
        names = ["编号、权项原句与位置", MATRIX_COLUMNS[0][1], "现有技术披露及检索状态",
                 *(title for _, title in MATRIX_COLUMNS[1:])]
        lines.extend(["| " + " | ".join(names) + " |", "| " + " | ".join(["---"] * len(names)) + " |"])
        for feature in item["features"]:
            notes = feature_findings(item, feature, references, include_comparisons=True)
            details = feature.get("commercial", {})
            cells = [f'**{feature["id"]}** · {feature["text"]} · {feature["claim_location"]}',
                     details.get("description", "待核"), "<br>".join(notes) or "无已登记的逐特征核读结论",
                     *(details.get(key, "待核") for key, _ in MATRIX_COLUMNS[1:])]
            lines.append("| " + " | ".join(map(markdown_cell, cells)) + " |")
        lines.append("")
    if not data["search"]:
        raise ValueError("输出独权特征矩阵时须登记独权")
    if references:
        lines.extend(["## 文献出处与核读范围", ""])
        for ref in references.values():
            lines.append(f'- {ref["id"]} · {ref["title"]}。' + "。".join(reference_summary(ref)))
        lines.append("")
    return "\n".join(lines)
