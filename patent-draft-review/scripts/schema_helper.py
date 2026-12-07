"""Start a Schema 5 review or diagnose report data before rendering."""

import argparse
import json
import sys
from pathlib import Path

import render_review as report
from amendment_review import validate_amendment
from causal_review import validate_causal
from figure_priority_review import issue_priority, validate_figure_priority
from search_evidence_review import (
    validate_reference_origins, validate_reference_records, validate_search_coverage, validate_search_row,
)


def skeleton():
    """A valid record for a functional review awaiting its source materials."""
    waiting = "待取得原稿并核对"
    return {
        "schema_version": 5,
        "title": "待填写案件名称 · 专利审核报告（填表骨架）",
        "version": "待登记原稿版本",
        "stage": "准备审稿",
        "phase": "unknown",
        "conclusion": "填表骨架。尚未核对原稿、附图或现有技术。",
        "coverage": [{"section": key, "status": "missing", "note": waiting}
                     for key in report.SECTIONS],
        "actions": [{"issue": "R-01", "impact": "无法核定独立权项与技术因果",
                     "role": "待定", "next": "取得原稿，逐项登记并核对"}],
        "gaps": [{"section": key, "note": waiting} for key in ("claims", "drawings")],
        "issues": [{
            "id": "R-01", "section": "claims", "status": "pending", "priority": "high",
            "title": "待取得原稿", "summary": "需取得权利要求和技术材料，才能核查技术因果。",
            "confirmation": "evidence", "problem": "尚无原稿可供定位和核对。",
            "impact": {"claim": "material", "claim_target": "待登记的独立权项",
                       "effect": "none", "reason": "缺少原稿，无法核定独立权项的限定。"},
            "originals": [{"location": "权利要求及说明书待定位", "quote": "原稿未取得。"}],
            "legal": {"assessment": "insufficient", "reason": "尚无原稿可供判断。", "sources": []},
            "edits": [{"location": "权利要求及说明书待定位", "operation": "补充核查",
                       "applicability": {"kind": "review", "note": "取得原稿后核查。"},
                       "text": "待定位后提出改法。", "condition": "取得明确版本的原稿。",
                       "sync": "待核对受影响的章节。"}],
        }],
        "evidence": [],
        "figures": [{"figure": "待登记图号", "page": "待登记页码", "observation": "附图未取得。",
                     "visual_status": "missing", "issues": []}],
        "figure_audit": {"status": "partial", "reason": "请按原稿替换视图占位记录。",
                         "legend": [], "views": [
                             {"figure": "待登记图号", "page": "待登记页码",
                              "description_ref": "待定位图说", "status": "missing",
                              "marks": [], "reason": "附图未取得。"}]},
        "causal_review": {
            "applicability": "functional", "scope": "原稿未取得，以下待按原文登记。",
            "targets": [{"id": "T-01", "claim": "权项待取得", "path": "待登记引用路径", "kind": "unavailable"}],
            "problems": [{"id": "P-01", "statement": "待提取技术问题", "location": "待取得说明书"}],
            "chains": [{
                "id": "C-01", "target_id": "T-01", "problem_id": "P-01", "status": "gap", "critical": True,
                **dict.fromkeys(("scenario", "failure", "cause", "features", "mechanism",
                                 "effect", "limits", "countercheck"), waiting),
                "next_action": "按原稿登记每个独立权项、技术问题与对应链。",
                "evidence": [{"link": link, "kind": "assumption", "location": "原稿待取得",
                              "quote": "无可核引文。", "reason": "本环节尚待取得原稿。"}
                             for link in ("problem", "mechanism", "effect")],
                "gaps": ["权利要求及说明书未取得，技术问题、方案和效果均待核对。"],
                "issues": ["R-01"],
            }],
        },
        "amendment_options": [],
        "search": [],
        "deliverables": [],
    }


def prefill_placeholder():
    """The exact temporary issue/action pair used by extraction, including v0.6.4."""
    starter = skeleton()
    issue, action = starter["issues"][0], starter["actions"][0]
    action["next"] = "回原稿核对权项、技术问题及对应关系"
    issue.update(title="核对原稿预填候选", summary="核对权项编号、路径以及技术因果的证据。",
                 problem="机器抽取得到候选，需要逐项回原稿核对。")
    issue["impact"].update(claim_target="待复核的独立权项", reason="权项编号和累计限定尚待复核。")
    issue["originals"][0].update(location="原稿引文待定位", quote="原文摘录待核。")
    issue["legal"]["reason"] = "尚未复核原文与适用法律依据。"
    issue["edits"][0]["condition"] = "已明确原稿版本并核对原文。"
    return issue, action


def dependency_rows(data, field, fields, *, optional=False, choices=None):
    if optional and field not in data:
        return []
    return [report.record(row, path, fields, choices) for row, path in report.rows(data, field)]


def reference_ids(data):
    refs = dependency_rows(data, "references", ("id",), optional=True)
    ids = [row["id"] for row in refs]
    report.require_unique(ids, "references.id")
    return set(ids)


def issue_ids(data):
    issues = dependency_rows(data, "issues", ("id",))
    ids = [row["id"] for row in issues]
    report.require_unique(ids, "issues.id")
    return set(ids)


def validate_causal_section(data, version, check):
    if version < 4 and data.get("causal_review") is None:
        return
    scope = dict(data)
    scope["search"] = dependency_rows(data, "search", ("claim",))
    scope["claim_index"] = dependency_rows(data, "claim_index", ("claim", "kind"), optional=True)
    scope["issues"] = dependency_rows(data, "issues", ("id",),
                                            choices={"status": report.ISSUE, "priority": report.PRIORITY})
    report.require_unique([row["id"] for row in scope["issues"]], "issues.id")
    check("causal_review", validate_causal, scope, diagnose=check)


def validate_figures_section(data, version, check):
    if version < 5:
        return
    issue_ids(data)
    scope = dict(data)
    scope["figures"] = dependency_rows(data, "figures", ("figure", "page"),
                                       choices={"visual_status": report.VISUAL})
    report.require_unique([(row["figure"], row["page"]) for row in scope["figures"]], "figures.figure/page")
    scope["coverage"] = section_coverage(data, "drawings")
    check("figure_audit", validate_figure_priority, scope, check_priorities=False)


def section_coverage(data, section):
    matching = [row for row, _ in report.rows(data, "coverage")
                if isinstance(row, dict) and row.get("section") == section]
    if len(matching) != 1:
        raise ValueError(f"coverage 中须有且仅有一条 {section} 记录")
    report.record(matching[0], f"coverage.{section}", choices={"status": report.COVERAGE})
    return matching


def validate_issues_section(data, version, check):
    phase = data.get("phase")
    if version >= 3:
        report.record(data, "report", choices={"phase": report.PHASES})
    valid_ids = []
    needs_references = []
    for item, path in report.rows(data, "issues"):
        check(path, report.validate_issue, item, path, version, phase)
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("id"), str):
            valid_ids.append(item["id"])
        if "reference_ids" in item:
            needs_references.append((item, path))
        if version >= 5:
            priority = check(path + ".impact", issue_priority, item.get("impact"))
            if priority and isinstance(item.get("priority"), str) and item["priority"] in report.PRIORITY:
                if item["priority"] != priority:
                    check(path + ".priority", invalid, "优先级与权项、效果影响不符")
    check("issues.id", report.require_unique, valid_ids, "issues.id")
    if needs_references:
        refs = reference_ids(data)
        for item, path in needs_references:
            check(path + ".reference_ids", report.source_links, item["reference_ids"], refs, path + ".reference_ids")


def invalid(message):
    raise ValueError(message)


def validate_amendments_section(data, version, check):
    if "amendment_options" not in data:
        return
    if version < 3:
        raise ValueError("amendment_options 需要 schema_version 3 至 5 和已记录的程序阶段")
    report.record(data, "report", choices={"phase": report.PHASES})
    ids = issue_ids(data)
    found = []
    for item, path in report.rows(data, "amendment_options"):
        check(path, validate_amendment, item, path, ids, data)
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            found.append(item["id"])
    check("amendment_options.id", report.require_unique, found, "amendment_options.id")


def validate_search_section(data, _version, check):
    refs = check("references", reference_ids, data)
    findings = list(report.rows(data, "search"))
    ready = []
    comparison_checks = []
    for item, path in findings:
        if check(path, validate_search_shape, item, path):
            ready.append(item)
            if refs is not None:
                comparison_checks.append(check(path, validate_search_row, item, path, refs))
    if refs is not None and len(comparison_checks) == len(findings) and all(comparison_checks):
        check("references", validate_reference_records, data)
    check("search.claim", report.require_unique, [row["claim"] for row in ready], "search.claim")
    if "search_common" in data:
        check("report.search_common", report.record, data, "report", ("search_common",))
    if len(ready) == len(findings):
        check("search", report.validate_search_focus, data)
        coverage = section_coverage(data, "search")
        check("coverage.search", validate_search_coverage, {**data, "coverage": coverage})


def validate_search_shape(item, path):
    report.validate_search_item(item, path)
    return True


SECTIONS = {
    "issues": validate_issues_section, "causal_review": validate_causal_section,
    "figure_audit": validate_figures_section, "amendment_options": validate_amendments_section,
    "search": validate_search_section,
}


def find_errors(data, sections=None):
    errors = []

    def check(path, validator, *args, **kwargs):
        try:
            return validator(*args, **kwargs)
        except ValueError as error:
            message = str(error)
            errors.append(message if message.startswith(path) else f"{path}：{message}")
            return None

    if not sections:
        try:
            report.validate(data)
            return []
        except ValueError as error:
            first_error = str(error)
    if not isinstance(data, dict):
        return ["report 必须是对象"]
    version = data.get("schema_version", 1)
    if type(version) is not int or version not in (1, 2, 3, 4, 5):
        return ["schema_version 必须是 1 至 5，新报告使用 5"]
    for section in dict.fromkeys(sections or SECTIONS):
        check(section, SECTIONS[section], data, version, check)
    if not sections and not any(message.endswith(first_error) for message in errors):
        errors.insert(0, first_error)
    return list(dict.fromkeys(errors))


def read_object(path):
    try:
        data = report.load_review(path)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path.name} 第 {error.lineno} 行、第 {error.colno} 列不是有效 JSON：{error.msg}") from error
    except (OSError, ValueError) as error:
        raise ValueError(f"{path.name}：{error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 的顶层必须是 JSON 对象")
    return data


def merge_sections(base, patches):
    """Apply complete top-level fields without rewriting earlier work on disk."""
    for path in patches:
        patch = read_object(path)
        for field in ("schema_version", "source_sha256"):
            if field in patch:
                raise ValueError(f"{path.name}.{field} 由底稿提供，请从区块文件移除该字段")
        base.update(patch)
    return base


def finalize_prefill(base, candidate, snapshot_path):
    from draft_quotes import DraftIndex, PLACEHOLDER, check_review_quotes, is_external, locations
    from extract_draft import load_snapshot, normalized

    placeholder, pending_action = prefill_placeholder()
    if (not isinstance(base.get("draft_extract"), dict) or "source_sha256" not in base
            or not any(row == placeholder for row, _ in report.rows(base, "issues"))):
        raise ValueError("未识别到原始预填占位意见。请从原始预填稿合并，或人工清理后使用 validate")
    verified = candidate.get("draft_extract")
    if not isinstance(verified, dict) or verified.get("verified") is not True:
        raise ValueError("请先对照原稿完成审查，再将 draft_extract.verified 标为 true")
    if candidate.get("source_sha256") != base["source_sha256"]:
        raise ValueError("定稿须沿用原始预填稿的原稿指纹")
    candidate["issues"] = [row for row, _ in report.rows(candidate, "issues") if row != placeholder]
    same_id = [row for row in candidate["issues"] if row.get("id") == placeholder["id"]]
    if any(row.get("title") == placeholder["title"] for row in same_id):
        raise ValueError("预填占位意见已被改写，请明确替换为正式意见或从意见区块删除")
    candidate["actions"] = [row for row, _ in report.rows(candidate, "actions") if row != pending_action]

    result = report.validate(candidate)
    snapshot = load_snapshot(snapshot_path)
    validate_reference_origins(result, snapshot)
    notices = []
    diagnostics, _ = check_review_quotes(result, snapshot, warnings=notices)
    index = DraftIndex(snapshot)
    for chain in result["causal_review"]["chains"]:
        if chain["status"] != "supported":
            continue
        for evidence in chain["evidence"]:
            quote = evidence["quote"]
            reason = None
            if PLACEHOLDER.fullmatch(normalized(quote)):
                reason = "有依据的因果链仍含未核原文占位"
            elif evidence["kind"] == "document" and not is_external(evidence):
                reason = index.diagnose(quote, locations(evidence["location"]), warnings=notices)
            if reason:
                diagnostics.append(f'因果链 {chain["id"]} · {evidence["link"]}：{reason}')
    for notice in notices:
        print(f"原文校验提示：{notice}", file=sys.stderr)
    if diagnostics:
        raise ValueError("定稿引文回源失败：\n" + "\n".join(diagnostics))
    return result


def main():
    parser = argparse.ArgumentParser(description="创建 Schema 5 骨架或校验专利审核报告数据")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="生成待填骨架")
    init.add_argument("--output", type=Path, help="新 JSON 文件路径。省略时输出到标准输出")
    merge = commands.add_parser("merge", help="将区块文件中的顶层字段依次合并到审稿草稿")
    merge.add_argument("base", type=Path, help="预填草稿或待填骨架 JSON")
    merge.add_argument("patches", type=Path, nargs="+", help="区块 JSON 对象，按顺序替换对应顶层字段")
    merge.add_argument("--output", type=Path, required=True, help="合并后的新审稿草稿 JSON")
    merge.add_argument("--finalize-prefill", type=Path, metavar="原稿快照.json",
                       help="使用同版快照回源并清理原始预填占位，完整校验后写新文件")
    validate = commands.add_parser("validate", help="校验整份或指定区块")
    validate.add_argument("input", type=Path, help="UTF-8 审稿记录 JSON")
    validate.add_argument("--section", choices=SECTIONS, action="append", help="只检查指定区块，可重复指定")
    sources = validate.add_mutually_exclusive_group()
    sources.add_argument("--source", type=Path, help="以 DOCX、PDF、Markdown 或 TXT 核对摘录")
    sources.add_argument("--snapshot", type=Path, help="以 extract_draft.py 的快照核对摘录")
    validate.add_argument("--quote-mode", choices=("error", "warn"), default="error",
                          help="原文错位或漂移的处理方式（默认 error）")
    args = parser.parse_args()
    try:
        if args.command in ("init", "merge"):
            if args.command == "init":
                data = report.validate(skeleton())
            else:
                base = read_object(args.base)
                data = merge_sections(dict(base), args.patches)
                if args.finalize_prefill:
                    data = finalize_prefill(base, data, args.finalize_prefill)
            content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            if args.output is None:
                sys.stdout.buffer.write(content.encode("utf-8"))
            else:
                from extract_draft import write_outputs

                write_outputs((args.output, content.encode("utf-8")))
            return
        data = read_object(args.input)
        errors = find_errors(data, args.section)
        snapshot = None
        if args.source is not None or args.snapshot is not None:
            from draft_quotes import check_review_quotes
            from extract_draft import extract, load_snapshot

            try:
                snapshot = extract(args.source) if args.source is not None else load_snapshot(args.snapshot)
            except (OSError, ValueError, RecursionError) as error:
                errors.append(f"原文回源失败：{error}")
            else:
                notices = []
                quotes, skipped = check_review_quotes(data, snapshot, args.section, warnings=notices)
                for notice in notices:
                    print(f"原文校验提示：{notice}", file=sys.stderr)
                for item in skipped:
                    print(f"跳过摘录校验：{item}", file=sys.stderr)
                if args.snapshot is not None:
                    print("按快照文本核对，快照指纹未与实际原件重新比对。", file=sys.stderr)
                for entry in snapshot["parse_warnings"]:
                    segment = f'第{entry["paragraph"]}段 ' if "paragraph" in entry else ""
                    print(f'原稿解析提示：{segment}{entry["message"]}', file=sys.stderr)
                if args.quote_mode == "error":
                    errors.extend(quotes)
                else:
                    for item in quotes:
                        print(f"原文校验警告：{item}", file=sys.stderr)
        if not errors and (not args.section or "search" in args.section):
            validate_reference_origins(data, snapshot)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"处理失败：{error}\n")
    if errors:
        parser.exit(2, f"发现 {len(errors)} 项校验问题：\n" + "".join(f"- {error}\n" for error in errors))
    if args.section:
        print(f"指定区块校验通过（{'、'.join(dict.fromkeys(args.section))}）。整份记录仍需全量校验。")
    else:
        print("整份记录通过数据校验。请另核对原件与待核事项。")


if __name__ == "__main__":
    main()
