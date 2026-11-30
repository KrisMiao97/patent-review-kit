"""Build annotated and clean Word copies from a verified patent review plan."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryFile
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree

try:
    from docx import Document
    from docx.document import Document as WordDocument
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
except ImportError as error:
    if __name__ != "__main__":
        raise
    sys.exit("无法导出 Word。请在运行本脚本的 Python 环境安装 python-docx 1.2："
             'python -m pip install "python-docx==1.2.0"')


WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REVIEW_NAMESPACES = (WORD_NS, "{http://schemas.microsoft.com/office/word/2010/wordml}")
STATUS_LABELS = {
    "adopted": "本轮采纳",
    "pending": "待确认",
    "rejected": "未采纳",
    "resolved": "已解决",
}
REVIEW_MARKS = {
    "ins", "del", "delText", "delInstrText", "moveFrom", "moveTo",
    "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd",
    "cellIns", "cellDel", "cellMerge", "numberingChange", "tblPrExChange",
    "conflictIns", "conflictDel",
    "commentRangeStart", "commentRangeEnd", "commentReference",
}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"修改计划中存在重复字段 {key}")
        result[key] = value
    return result


def check_source_package(raw):
    """Require a finalized source before creating a second review layer."""
    with ZipFile(io.BytesIO(raw)) as package:
        for name in package.namelist():
            if not name.startswith("word/") or not name.endswith(".xml"):
                continue
            if name.rsplit("/", 1)[-1].lower().startswith("comments"):
                raise ValueError("原稿已有 Word 批注。请先另存一份已处理旧批注的基线，再生成本轮文档。")
            root = ElementTree.fromstring(package.read(name))
            for element in root.iter():
                if not element.tag.startswith(REVIEW_NAMESPACES):
                    continue
                local_name = element.tag.rsplit("}", 1)[-1]
                custom_xml_revision = local_name.startswith("customXml") and local_name.endswith(("RangeStart", "RangeEnd"))
                if local_name in REVIEW_MARKS or local_name.endswith("PrChange") or custom_xml_revision:
                    raise ValueError("原稿含批注或跟踪修订。请先另存一份已处理旧标记的基线。")
                if local_name == "trackRevisions" and element.get(WORD_NS + "val", "true") not in {
                    "0", "false", "off",
                }:
                    raise ValueError("原稿开启了跟踪修订。请在另存的基线中关闭跟踪修订。")
                if local_name == "documentProtection" and element.get(WORD_NS + "enforcement") in {
                    "1", "true", "on",
                }:
                    raise ValueError("原稿启用了编辑保护。请使用有权编辑的副本作为基线。")


def required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 必须是非空文字")
    validate_xml_text(value, label)
    return value


def validate_xml_text(value, label):
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
        raise ValueError(f"{label} 含 Word XML 无法保存的字符")


def locate(paragraphs, number, quote, label):
    if type(number) is not int or not 1 <= number <= len(paragraphs):
        raise ValueError(f"{label} 的正文段号超出 1 至 {len(paragraphs)}")
    quote = required_text(quote, label + "的原文片段")
    text = paragraphs[number - 1].text
    start = text.find(quote)
    if start < 0:
        raise ValueError(f"{label} 的原文片段不在第 {number} 段")
    if text.find(quote, start + 1) >= 0:
        raise ValueError(f"{label} 的原文片段在第 {number} 段出现多次，请扩大定位片段")
    return start, start + len(quote)


def collect_error(errors, error):
    if errors is None:
        raise error
    errors.append(str(error))


def compile_edit(edit, paragraphs, label):
    if not isinstance(edit, dict):
        raise ValueError(f"{label} 必须是对象")
    number = edit.get("paragraph")
    start, end = locate(paragraphs, number, edit.get("before"), label)
    if ("after" in edit) == ("insert_after" in edit):
        raise ValueError(f"{label} 须指定 after 或 insert_after 之一")
    if "after" in edit:
        after = edit["after"]
        if not isinstance(after, str) or "\n" in after or "\r" in after:
            raise ValueError(f"{label} 的 after 须为单段文字，新增段落请用 insert_after")
        validate_xml_text(after, label + ".after")
        return number, (start, end, after), None
    added = edit["insert_after"]
    if not isinstance(added, list) or not added or any(
        not isinstance(text, str) or not text.strip() for text in added
    ):
        raise ValueError(f"{label} 的 insert_after 必须含一个或多个非空段落")
    for index, text in enumerate(added):
        if "\n" in text or "\r" in text:
            raise ValueError(f"{label} 的 insert_after[{index}] 含换行，请按 Word 段落拆为有序数组，每个元素填一段文字")
        validate_xml_text(text, f"{label}.insert_after[{index}]")
    return number, None, added


def compile_plan(plan, paragraphs, *, errors=None):
    if not isinstance(plan, dict) or not isinstance(plan.get("issues"), list):
        raise ValueError("修改计划必须含 issues 数组")
    replacements, insertions = {}, {}
    ids = set()
    for position, issue in enumerate(plan["issues"], 1):
        label = f"issues[{position}]"
        if not isinstance(issue, dict):
            collect_error(errors, ValueError(f"{label} 必须是对象"))
            continue
        status = issue.get("status")
        try:
            issue_id = required_text(issue.get("id"), label + " 的意见编号")
            label += f"（{issue_id}）"
            if issue_id in ids:
                raise ValueError(f"{label} 的意见编号重复")
            ids.add(issue_id)
            required_text(issue.get("problem"), label + "的问题")
            required_text(issue.get("reference_fix"), label + "的补充参考改法")
            if not isinstance(status, str) or status not in STATUS_LABELS:
                raise ValueError(f"{label} 的采纳状态无效")
        except ValueError as error:
            collect_error(errors, error)
        try:
            anchor = issue.get("anchor")
            if not isinstance(anchor, dict):
                raise ValueError(f"{label} 缺少原文定位")
            locate(paragraphs, anchor.get("paragraph"), anchor.get("quote"), label + ".anchor")
        except ValueError as error:
            collect_error(errors, error)
        edits = issue.get("edits", [])
        if not isinstance(edits, list):
            collect_error(errors, ValueError(f"{label} 的 edits 必须是数组"))
            continue
        if status != "adopted":
            continue
        if not edits:
            collect_error(errors, ValueError(f"{label} 已采纳，但没有可执行修改"))
        for index, edit in enumerate(edits, 1):
            try:
                number, span, added = compile_edit(edit, paragraphs, f"{label}.edits[{index}]")
                if span is not None:
                    replacements.setdefault(number, []).append(span)
                elif number in insertions:
                    raise ValueError(f"第 {number} 段有多项插入，请按顺序合并为一个 insert_after")
                else:
                    insertions[number] = added
            except ValueError as error:
                collect_error(errors, error)
    for number, spans in replacements.items():
        spans.sort()
        if overlapping(spans):
            collect_error(errors, ValueError(f"第 {number} 段有重叠的已采纳修改，请合并后重新导出"))
    return replacements, insertions


def overlapping(spans):
    return any(first[1] > second[0] for first, second in zip(spans, spans[1:]))


def field_paragraphs(document):
    """Find paragraphs touched by a complex field, including continued field results."""
    protected = set()
    depth = 0
    paragraph_tag, field_tag = qn("w:p"), qn("w:fldChar")
    for paragraph in document.element.body.iter(paragraph_tag):
        if depth:
            protected.add(paragraph)
        for marker in paragraph.iter(field_tag):
            if next(marker.iterancestors(paragraph_tag)) is not paragraph:
                continue
            protected.add(paragraph)
            kind = marker.get(qn("w:fldCharType"))
            if kind == "begin":
                depth += 1
            elif kind == "end" and depth:
                depth -= 1
    return protected


def replacement_parts(paragraph, number, start, end):
    # For editable paragraphs, all characters must be accounted for by direct runs.
    # A bookmark is a zero-width marker between runs and stays in exactly that position.
    simple_tags = {qn("w:rPr"), qn("w:t")}
    field_tags = {qn("w:fldSimple"), qn("w:fldChar"), qn("w:instrText")}
    if any(node.tag in field_tags for node in paragraph._p.iter()):
        raise ValueError(f"第 {number} 段含域代码，请先在 Word 中处理该段")
    runs = {run._r: run for run in paragraph.runs}
    parts, offset = [], 0
    open_bookmark, seen = None, set()
    for child in paragraph._p:
        tag = child.tag
        if tag == qn("w:pPr"):
            continue
        if tag in {qn("w:bookmarkStart"), qn("w:bookmarkEnd")}:
            bookmark_id = child.get(qn("w:id"))
            if tag == qn("w:bookmarkStart"):
                if (not bookmark_id or not child.get(qn("w:name")) or
                        bookmark_id in seen or open_bookmark is not None or
                        qn("w:colFirst") in child.attrib or qn("w:colLast") in child.attrib):
                    raise ValueError(f"第 {number} 段含不支持的书签结构")
                open_bookmark = bookmark_id
                seen.add(bookmark_id)
            elif open_bookmark is None or bookmark_id != open_bookmark:
                raise ValueError(f"第 {number} 段含跨段或不成对的书签")
            else:
                open_bookmark = None
            if start < offset < end:
                raise ValueError(f"第 {number} 段的修改跨越书签边界，请先在 Word 中处理该处")
            continue
        if tag != qn("w:r"):
            kind = "超链接" if tag == qn("w:hyperlink") else "其他复杂 XML 内容"
            raise ValueError(f"第 {number} 段含{kind}，请先在 Word 中处理该段")
        run = runs[child]
        stop = offset + len(run.text)
        if offset < end and stop > start:
            if any(element.tag not in simple_tags for element in child):
                raise ValueError(f"第 {number} 段的修改跨越复杂内容，请先在 Word 中处理该处")
            if offset < stop:
                parts.append((run, max(0, start - offset), min(stop, end) - offset))
        offset = stop
    if open_bookmark is not None:
        raise ValueError(f"第 {number} 段含跨段或不成对的书签")
    if not parts or sum(right - left for _, left, right in parts) != end - start or (
            paragraph.text != "".join(run.text for run in runs.values())):
        raise ValueError(f"第 {number} 段的替换区间无法完整映射到正文文字")
    return parts


def replace_text(paragraph, number, start, end, after, *, parts=None):
    if parts is None:
        parts = replacement_parts(paragraph, number, start, end)
    for index, (run, left, right) in enumerate(parts):
        run.text = run.text[:left] + (after if index == 0 else "") + run.text[right:]


def apply_edits(paragraphs, replacements, insertions):
    for number, spans in replacements.items():
        for start, end, after, parts in reversed(spans):
            replace_text(paragraphs[number - 1], number, start, end, after, parts=parts)
    for number, strings in insertions.items():
        source = paragraphs[number - 1]
        preceding = source._p
        for text in strings:
            element = OxmlElement("w:p")
            preceding.addnext(element)
            added = Paragraph(element, source._parent)
            added.style = source.style
            added.add_run(text)
            preceding = element


def comment_runs(paragraph, number, issue_id):
    runs = [run for run in paragraph.runs if run.text.strip()]
    if not runs:
        raise ValueError(f"{issue_id} 所在第 {number} 段没有可挂载批注的正文")
    return [runs[0], runs[-1]]


def add_review_comments(document, paragraphs, issues):
    for issue in issues:
        number = issue["anchor"]["paragraph"]
        runs = comment_runs(paragraphs[number - 1], number, issue["id"])
        note = "\n".join([
            f"{issue['id']}  {STATUS_LABELS[issue['status']]}",
            f"原稿第 {number} 段 · {issue['anchor']['quote']}",
            f"问题：{issue['problem']}",
            f"补充参考改法：{issue['reference_fix']}",
        ])
        document.add_comment(runs, note, author="专利审稿", initials="IP")


def check_paths(source, plan_path, destinations):
    if source.suffix.lower() != ".docx" or any(p.suffix.lower() != ".docx" for p in destinations):
        raise ValueError("原稿和两份输出都须使用 .docx")
    resolved = [p.resolve() for p in [source, plan_path, *destinations]]
    if len(set(resolved)) != len(resolved):
        raise ValueError("原稿、计划、批注版和清洁版必须使用不同路径")
    for path in destinations:
        if path.exists() or path.is_symlink():
            raise ValueError(f"输出文件已经存在，请指定新路径：{path}")
        if not path.parent.is_dir():
            raise ValueError(f"输出目录不存在：{path.parent}")


def prepare_document(source, plan_path, *, errors=None):
    if not hasattr(WordDocument, "add_comment"):
        raise ValueError('此 python-docx 版本不支持原生批注。请运行 python -m pip install "python-docx==1.2.0"')
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    digest = plan.get("source_sha256") if isinstance(plan, dict) else None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("修改计划须记录原稿的 source_sha256")
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest.lower():
        raise ValueError("原稿与计划记录的版本不一致，请重新核对定位后再导出")
    check_source_package(raw)
    document = Document(io.BytesIO(raw))
    paragraphs = document.paragraphs
    replacements, insertions = compile_plan(plan, paragraphs, errors=errors)
    fields = field_paragraphs(document)
    applicable = {}
    for number, spans in replacements.items():
        paragraph = paragraphs[number - 1]
        if paragraph._p in fields:
            collect_error(errors, ValueError(f"第 {number} 段含域代码或跨段域的结果，请先在 Word 中处理该段"))
            continue
        safe = []
        for start, end, after in spans:
            try:
                parts = replacement_parts(paragraph, number, start, end)
                safe.append((start, end, after, parts))
            except ValueError as error:
                collect_error(errors, error)
        if not overlapping(spans):
            applicable[number] = safe
    for number in list(insertions):
        if paragraphs[number - 1]._p in fields:
            collect_error(errors, ValueError(f"第 {number} 段含域代码或跨段域的结果，插入位置须先在 Word 中核对"))
            del insertions[number]
    apply_edits(paragraphs, applicable, insertions)
    for issue in plan["issues"]:
        anchor = issue.get("anchor") if isinstance(issue, dict) else None
        number = anchor.get("paragraph") if isinstance(anchor, dict) else None
        if type(number) is int and 1 <= number <= len(paragraphs):
            try:
                comment_runs(paragraphs[number - 1], number, issue.get("id"))
            except ValueError as error:
                collect_error(errors, error)
    return document, paragraphs, plan["issues"]


def check_plan(source, plan_path, destinations=()):
    errors = []
    try:
        check_paths(source, plan_path, destinations)
    except ValueError as error:
        if source.suffix.lower() != ".docx":
            raise
        errors.append(str(error))
    prepare_document(source, plan_path, errors=errors)
    return list(dict.fromkeys(errors))


def write_pair(source, plan_path, annotated, clean):
    destinations = [annotated, clean]
    check_paths(source, plan_path, destinations)
    document, paragraphs, issues = prepare_document(source, plan_path)
    with TemporaryFile() as annotated_temp, TemporaryFile() as clean_temp:
        document.save(clean_temp)
        add_review_comments(document, paragraphs, issues)
        document.save(annotated_temp)
        created = []
        try:
            for path, stream in zip(destinations, [annotated_temp, clean_temp]):
                stream.seek(0)
                with path.open("xb") as output:
                    created.append(path)
                    shutil.copyfileobj(stream, output)
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise
    return len(issues), sum(issue["status"] == "adopted" for issue in issues)


def main():
    parser = argparse.ArgumentParser(description="按已确认的审稿计划生成批注版与清洁版 Word")
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--annotated", type=Path)
    parser.add_argument("--clean", type=Path)
    parser.add_argument("--check", action="store_true", help="只读预检并汇总问题，不写 Word 文件")
    args = parser.parse_args()
    if bool(args.annotated) != bool(args.clean) or (not args.check and not args.annotated):
        parser.error("导出须同时指定 --annotated 和 --clean。只读预检可省略两者。")
    try:
        if args.check:
            destinations = (args.annotated, args.clean) if args.annotated else ()
            errors = check_plan(args.source, args.plan, destinations)
            if errors:
                parser.exit(2, f"预检发现 {len(errors)} 项问题：\n" +
                            "".join(f"- {error}\n" for error in errors))
            print("预检通过。未写入 Word 文件。")
            return
        comments, adopted = write_pair(args.source, args.plan, args.annotated, args.clean)
    except (ValueError, OSError, BadZipFile, ElementTree.ParseError) as error:
        action = "预检" if args.check else "导出"
        parser.exit(2, f"{action}失败：{error}\n")
    print(f"导出完成。批注 {comments} 条，采纳意见 {adopted} 条。", file=sys.stdout)


if __name__ == "__main__":
    main()
