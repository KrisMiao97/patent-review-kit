"""Compare a revision against the previous draft and list evidence to recheck."""

import argparse
from collections import defaultdict, deque
from copy import deepcopy
import difflib
import html
from pathlib import Path
import re

from draft_quotes import (
    DraftIndex, as_text, base_issue_locations, evidence_location, is_external, locations, objects,
    quote_normalized, skip_reason,
)
from extract_draft import (
    CLAIM_LEAD, NUMBER, SEPARATOR, check_digest, json_bytes, normalized, read_draft, write_outputs,
)
from render_review import load_review, validate


def joined(*groups):
    return list(dict.fromkeys(reason for group in groups for reason in group))


def claim_groups(snapshot):
    result = defaultdict(list)
    for claim in snapshot["claims"]:
        if claim["number"] is not None:
            result[claim["number"]].append(claim)
    return result


def diff_lines(before, after, left, right):
    return list(difflib.unified_diff(before, after, fromfile=left, tofile=right, lineterm="", n=2))


REFERENCE_NUMBER = re.compile(NUMBER)
RENUMBER_PUNCTUATION = re.compile(r"[\s，。；、：！？:;!?'＂\"“”‘’()（）\[\]【】]|(?<![0-9])[,.]|[,.](?![0-9])")
RENUMBER_MIN_LENGTH = 32
RENUMBER_MIN_RATIO = 0.85


def renumber_signature(claim):
    """Ignore only dependency numbers recognised in the opening reference clause."""
    body = normalized(claim["body"])
    lead = CLAIM_LEAD.match(body) if claim["claim_type"] == "dependent" else None
    first = REFERENCE_NUMBER.match(body, lead.end()) if lead else None
    if first:
        reference_spans = [first.span()]
        cursor = first.end()
        while link := SEPARATOR.match(body, cursor):
            reference_spans.append(link.span(2))
            cursor = link.end()
        for start, end in reversed(reference_spans):
            body = body[:start] + "<N>" + body[end:]
    return RENUMBER_PUNCTUATION.sub("", body)


def renumber_risks(before, after, changes):
    def signatures(groups):
        return {number: (rows[0]["claim_type"], renumber_signature(rows[0]))
                for number, rows in groups.items() if number in changes and len(rows) == 1}

    prior, current = signatures(before), signatures(after)
    exact = {(left, right) for left, (kind, signature) in prior.items()
             for right, other in current.items() if left != right and signature and (kind, signature) == other}
    exact_prior = {left for left, _ in exact}
    exact_current = {right for _, right in exact}
    fuzzy = set()
    for left, (kind, signature) in prior.items():
        if left in exact_prior or not kind or len(signature) < RENUMBER_MIN_LENGTH:
            continue
        for right, (new_kind, new_signature) in current.items():
            if (right == left or right in exact_current or new_kind != kind
                    or len(new_signature) < RENUMBER_MIN_LENGTH):
                continue
            matcher = difflib.SequenceMatcher(None, signature, new_signature, autojunk=False)
            if matcher.real_quick_ratio() >= RENUMBER_MIN_RATIO and matcher.quick_ratio() >= RENUMBER_MIN_RATIO:
                if matcher.ratio() >= RENUMBER_MIN_RATIO:
                    fuzzy.add((left, right))
    return exact, fuzzy


def claim_changes(old, new):
    before, after = claim_groups(old), claim_groups(new)
    changes = {}
    for number in sorted(before.keys() | after.keys()):
        left, right = before.get(number, []), after.get(number, [])
        left_text = [r["text"] for r in left]
        right_text = [r["text"] for r in right]
        if len(left) > 1 or len(right) > 1:
            status = "编号重复，待核"
        elif not left:
            status = "新增"
        elif not right:
            status = "删除"
        elif (quote_normalized(left_text[0]) != quote_normalized(right_text[0])
              or left[0]["direct_references"] != right[0]["direct_references"]):
            status = "修改"
        else:
            continue
        lines = diff_lines("\n".join(left_text).splitlines(), "\n".join(right_text).splitlines(),
                           f"旧权 {number}", f"新权 {number}")
        changes[number] = {"status": status, "lines": lines}
    exact, fuzzy = renumber_risks(before, after, changes)
    for left, right in sorted(fuzzy):
        changes[left].setdefault("fuzzy_renumber", []).append(right)
    return changes, sorted(exact | fuzzy)


def affected_claims(old, new, changes):
    reverse = defaultdict(set)
    reasons = {number: [f"权 {number} {entry['status']}"] for number, entry in changes.items()}
    for snapshot in (old, new):
        for row in snapshot["claims"]:
            number = row["number"]
            if number is not None:
                for referenced in row["direct_references"]:
                    if referenced != number:
                        reverse[referenced].add(number)
    # Preserve every changed upstream root as a reason, even for a diamond-shaped path.
    for root in changes:
        visited = {root}
        pending = deque([root])
        while pending:
            for child in sorted(reverse[pending.popleft()] - visited):
                visited.add(child)
                pending.append(child)
                reasons.setdefault(child, []).append(f"引用链涉及变动的权 {root}")
    return reasons


def paragraph_changes(old, new):
    before, after = old["paragraphs"], new["paragraphs"]

    def key(row):
        return (row["section"], row.get("label"), row.get("auto_numbered", False), row["text"])

    aligned, changes = {}, []
    matcher = difflib.SequenceMatcher(None, [key(row) for row in before], [key(row) for row in after], autojunk=False)
    for kind, left, stop, right, end in matcher.get_opcodes():
        if kind == "equal":
            aligned.update(zip(range(left + 1, stop + 1), range(right + 1, end + 1)))
        else:
            changes.append((kind, before[left:stop], after[right:end]))
    return aligned, changes


def claim_numbers(value):
    if isinstance(value, list):
        return set().union(*(claim_numbers(part) for part in value))
    if type(value) is int and value > 0:
        return {value}
    text = normalized(as_text(value))
    if re.fullmatch(r"[0-9]+", text):
        return {int(text)}
    if re.fullmatch(r"[0-9]+(?:\s*(?:→|->)\s*[0-9]+)+", text):
        return {int(number) for number in re.findall(r"[0-9]+", text)}
    return set(locations(text).claims)


class Revision:
    def __init__(self, old, new, review):
        self.old, self.new, self.review = old, new, review
        self.old_index, self.new_index = DraftIndex(old), DraftIndex(new)
        self.changes, self.renumber = claim_changes(old, new)
        self.claims = affected_claims(old, new, self.changes)
        self.aligned, self.paragraphs = paragraph_changes(old, new)
        ambiguous = {row["number"] for draft in (old, new) for row in draft["claims"]
                     if row["number"] is not None and not row["paths"]}
        for number in sorted(ambiguous):
            self.claims.setdefault(number, []).append(f"权 {number} 的编号或引用路径尚未确认")
        self.unparsed_claims = any(not draft["claims"] or any(row["number"] is None for row in draft["claims"])
                                   for draft in (old, new))

    def claim_reasons(self, *values):
        numbers = sorted(set().union(*(claim_numbers(value) for value in values)))
        reasons = joined(*(self.claims.get(number, ()) for number in numbers))
        if self.unparsed_claims and numbers:
            reasons.append("原稿含未解析权项，需核对权项号及依赖清单")
        return reasons

    def location_reasons(self, value):
        place = locations(value)
        reasons = self.claim_reasons(list(place.claims))
        if place.paragraph_errors:
            reasons.append("物理段号范围需核对：" + "、".join(place.paragraph_errors))
        for number in place.paragraphs:
            if self.aligned.get(number) != number:
                reasons.append(f"正文第{number}段内容变动、移动或无法对齐")
        for label in place.labels:
            old_rows = self.old_index.labels.get(label, [])
            new_rows = self.new_index.labels.get(label, [])
            if len(old_rows) != 1 or len(new_rows) != 1 or self.aligned.get(old_rows[0]) != new_rows[0]:
                reasons.append(f"说明书 [{label}] 内容变动或印刷段号需核对")
        return reasons

    def source_reasons(self, row, *, place=None):
        if is_external(row):
            return []
        reasons = self.location_reasons(row.get("location"))
        quote = as_text(row.get("quote"))
        if quote.strip() and not skip_reason(row):
            if place is None:
                place = locations(row.get("location"))
            finding = self.new_index.diagnose(quote, place)
            if finding:
                reasons.append(f"返稿摘录：{finding}")
            old_finding = self.old_index.diagnose(quote, place)
            if old_finding and not finding:
                reasons.append(f"旧稿摘录的基线待核：{old_finding}")
        return reasons

    def evidence_reasons(self, evidence):
        reasons = joined(self.claim_reasons(evidence.get("claim"), evidence.get("path")),
                         self.location_reasons(evidence.get("description")))
        return joined(reasons, self.source_reasons(evidence, place=evidence_location(evidence)))

    def issue_reasons(self, issue, linked_evidence):
        impact = issue.get("impact")
        target = impact.get("claim_target") if isinstance(impact, dict) else None
        reasons = joined(self.claim_reasons(issue.get("claim"), issue.get("claim_id"), issue.get("claims"), target),
                         *(self.location_reasons(place) for place in base_issue_locations(issue)))
        for _, original in objects(issue.get("originals")):
            reasons.extend(self.source_reasons(original))
        for evidence in linked_evidence:
            reasons.extend(self.evidence_reasons(evidence))
        if not reasons and issue.get("section") == "claims" and (self.claims or self.unparsed_claims):
            if not joined([*claim_numbers(issue.get("claim")), *claim_numbers(target)],
                          *(locations(place).claims for place in base_issue_locations(issue)),
                          *(claim_numbers(evidence.get("claim")) for evidence in linked_evidence)):
                reasons.append("权项有变化或解析缺口，该意见的关联权项未明确")
        return reasons

    def chain_reasons(self, chain, targets, problems, reconsidered):
        target = targets.get(chain.get("target_id"), {})
        problem = problems.get(chain.get("problem_id"), {})
        reasons = joined(self.claim_reasons(target.get("claim"), target.get("path")),
                         self.location_reasons(problem.get("location")))
        if chain.get("status") != "supported":
            reasons.append(f'原因果链为未决状态（{chain.get("status", "未记录")}），须回查整条关系')
        for _, source in objects(chain.get("evidence")):
            if source.get("kind") == "document":
                reasons.extend(self.source_reasons(source))
            elif not skip_reason(source):
                reasons.extend(self.location_reasons(source.get("location")))
        for issue in chain.get("issues", []):
            if issue in reconsidered:
                reasons.append(f"所关联意见 {issue} 需复核")
        return reasons

    def amendment_reasons(self, option, reconsidered):
        reasons = self.claim_reasons(option.get("target"), option.get("dependency"),
                                     [row.get("target") for _, row in objects(option.get("claim_actions"))])
        for _, source in objects(option.get("sources")):
            if source.get("kind") in ("description", "claim"):
                reasons.extend(self.source_reasons(source))
            elif not skip_reason(source):
                reasons.extend(self.location_reasons(source.get("location")))
        for issue in option.get("issues", []):
            if issue in reconsidered:
                reasons.append(f"所关联意见 {issue} 需复核")
        return reasons

    def records(self):
        impacts, inheritable = {}, {}
        linked = defaultdict(list)
        for _, evidence in objects(self.review.get("evidence")):
            for issue in evidence["issues"]:
                linked[issue].append(evidence)

        def classify(group, rows, assess):
            impacts[group], inheritable[group] = {}, []
            for _, row in objects(rows):
                reasons = assess(row)
                previous = row.get("recheck")
                if isinstance(previous, dict) and previous.get("status") == "pending":
                    reasons.append("上轮复核仍待完成")
                if reasons:
                    impacts[group][row["id"]] = list(dict.fromkeys(reasons))
                else:
                    inheritable[group].append(row["id"])

        classify("issues", self.review["issues"], lambda row: self.issue_reasons(row, linked[row["id"]]))
        causal = self.review.get("causal_review") or {}
        targets = {row["id"]: row for _, row in objects(causal.get("targets"))}
        problems = {row["id"]: row for _, row in objects(causal.get("problems"))}
        reconsidered = impacts["issues"]
        classify("causal_review.chains", causal.get("chains"),
                 lambda row: self.chain_reasons(row, targets, problems, reconsidered))
        classify("amendment_options", self.review.get("amendment_options"),
                 lambda row: self.amendment_reasons(row, reconsidered))
        return impacts, inheritable


def check_baseline(review, old):
    if "source_sha256" not in review:
        return False
    if check_digest(review["source_sha256"], "旧审稿记录 source_sha256") != check_digest(old["source_sha256"]):
        raise ValueError("旧审稿记录的 source_sha256 与旧稿不一致，无法继承该基线")
    return True


def inherit(revision, impacts, inheritable, bound):
    data = deepcopy(revision.review)
    old_version = data["version"]
    data["source_sha256"] = revision.new["source_sha256"]
    data["version"] = f'返稿待核：{revision.new["source_file"]}'
    data["stage"] = "返稿增量复核 · 继承草稿"
    previous_conclusion = data["conclusion"]
    data["conclusion"] = "返稿仍需逐项复核。以下继承自旧版审稿记录。"
    previous_sections = data.pop("conclusions", [])
    baseline = {
        "old_version": old_version, "old_file": revision.old["source_file"],
        "old_source_sha256": revision.old["source_sha256"], "old_review_bound": bound,
        "new_file": revision.new["source_file"], "new_source_sha256": revision.new["source_sha256"],
    }
    data["revision_review"] = {"status": "pending_review", **baseline, "previous_conclusion": previous_conclusion,
                               "previous_conclusions": previous_sections, "required": impacts, "inheritable": inheritable}
    record_groups = {
        "issues": data["issues"], "amendment_options": data.get("amendment_options"),
        "causal_review.chains": (data.get("causal_review") or {}).get("chains"),
    }
    for group, rows in record_groups.items():
        for _, record in objects(rows):
            if record["id"] in impacts[group]:
                record["recheck"] = {"status": "pending", "reasons": impacts[group][record["id"]], **baseline}
    return data


TITLES = {"issues": "意见", "causal_review.chains": "技术因果链", "amendment_options": "改法候选"}
OPERATIONS = {"replace": "替换", "delete": "删除", "insert": "新增"}


def safe_text(text):
    return html.escape(" ".join(str(text).split()), quote=False).replace("\\", "\\\\").replace(chr(96), chr(92) + chr(96))


def segment_summary(rows):
    if not rows:
        return "无"
    return "、".join(f'第{row["paragraph"]}段' + (f' [{row["label"]}]' if "label" in row else "") for row in rows)


def markdown(revision, impacts, inheritable, bound, from_snapshots, *, details):
    out = ["# 返稿增量复核清单", "",
           f'- 旧稿：{safe_text(revision.old["source_file"])} · SHA-256 {revision.old["source_sha256"]}',
           f'- 新稿：{safe_text(revision.new["source_file"])} · SHA-256 {revision.new["source_sha256"]}',
           "- 此清单用于复核，原未决因果缺口仍待验证。"]
    if not bound:
        out.append("- 旧审稿记录未登记原稿指纹，须人工确认所用旧稿版本。")
    if from_snapshots:
        out.append("- 使用快照的一侧按快照记录比较，未以原件重新核对快照指纹。")
    out.extend(["", "## 变动摘要", "", "### 权利要求", ""])
    if not revision.changes:
        out.append("- 可识别的编号权项正文未发现变化。")
    for number, entry in revision.changes.items():
        out.append(f"- 权 {number}：{entry['status']}")
        if details and entry["lines"]:
            out.extend(["", *("    " + line for line in entry["lines"]), ""])
    for old_number, new_number in revision.renumber:
        if new_number in revision.changes[old_number].get("fuzzy_renumber", ()):
            out.append(f"- 疑似重编号（含局部修订）：旧权 {old_number} 与新权 {new_number} 正文相近，需人工确认。")
        else:
            out.append(f"- 重编号风险：旧权 {old_number} 与新权 {new_number} 正文规范化后一致，需人工确认对应关系。")
    for number, reasons in sorted(revision.claims.items()):
        if number not in revision.changes:
            out.append(f'- 权 {number} 待复核：{safe_text("；".join(reasons))}')
    out.extend(["", "### 说明书与其他正文段落", ""])
    if not revision.paragraphs:
        out.append("- 抽取的正文段落未发现变化。原稿字节仍有差异时，回查版式、图片或域等内容。")
    for operation, before, after in revision.paragraphs:
        sections = {row["section"] for row in (*before, *after)}
        part = "说明书" if "description" in sections else "正文"
        out.append(f"- {part}{OPERATIONS[operation]}：旧 {segment_summary(before)} → 新 {segment_summary(after)}")
        if details:
            lines = diff_lines([line for row in before for line in row["text"].splitlines() or [""]],
                               [line for row in after for line in row["text"].splitlines() or [""]],
                               "旧稿正文", "新稿正文")
            if lines:
                out.extend(["", *("    " + line for line in lines), ""])
    if revision.old["parse_warnings"] or revision.new["parse_warnings"]:
        out.extend(["", "### 原稿解析提示", ""])
        for label, draft in (("旧稿", revision.old), ("新稿", revision.new)):
            for item in draft["parse_warnings"]:
                place = f'第{item["paragraph"]}段，' if "paragraph" in item else ""
                out.append(f'- {label}{place}{safe_text(item["message"])}')
    out.extend(["", "## 本轮必复核项", ""])
    for group, records in impacts.items():
        out.append(f"### {TITLES[group]}")
        out.extend(f'- {safe_text(identity)}：{safe_text("；".join(reasons))}' for identity, reasons in records.items())
        if not records:
            out.append("- 未识别到必复核记录。")
        out.append("")
    out.extend(["## 未受影响可继承项", "",
                "下列编号在已定位的原稿内容中未触发复核。采纳前仍需确认材料完整和适用版本。", ""])
    for group, ids in inheritable.items():
        out.append(f'- {TITLES[group]}：{safe_text("、".join(ids)) if ids else "无"}')
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description="比较原稿与返稿，生成待复核清单")
    parser.add_argument("--old-draft", type=Path, required=True)
    parser.add_argument("--old-review", type=Path, required=True)
    parser.add_argument("--new-draft", type=Path, required=True)
    parser.add_argument("--report", type=Path, help="新 Markdown 清单路径，不覆盖")
    parser.add_argument("--output-review", type=Path, help="新版继承草稿 JSON，不覆盖")
    args = parser.parse_args()
    try:
        old, new = read_draft(args.old_draft), read_draft(args.new_draft)
        from_snapshots = any(path.suffix.lower() == ".json" for path in (args.old_draft, args.new_draft))
        if check_digest(old["source_sha256"]) == check_digest(new["source_sha256"]):
            if old["paragraphs"] != new["paragraphs"]:
                raise ValueError("指纹记录相同，正文投影却不一致，请重新提取两份原稿")
            message = "新旧稿指纹相同，无变化。"
            if from_snapshots:
                message += "快照侧按记录的指纹判断，未持原件重算。"
            if args.report:
                write_outputs((args.report, ("# 返稿增量复核清单\n\n" + message + "\n").encode("utf-8")))
            print(message)
            return
        review = load_review(args.old_review)
        validate(review)
        bound = check_baseline(review, old)
        revision = Revision(old, new, review)
        impacts, inheritable = revision.records()
        outputs = []
        content = markdown(revision, impacts, inheritable, bound, from_snapshots, details=args.report is not None)
        if args.report:
            outputs.append((args.report, content.encode("utf-8")))
        if args.output_review:
            draft = inherit(revision, impacts, inheritable, bound)
            validate(draft)
            outputs.append((args.output_review, json_bytes(draft)))
        write_outputs(*outputs)
        if args.report:
            print("已生成返稿复核清单。请逐项回查原稿。")
        else:
            print(content, end="")
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"返稿复核失败：{error}\n")


if __name__ == "__main__":
    main()
