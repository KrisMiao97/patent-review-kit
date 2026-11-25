"""Extract a reviewable text snapshot from DOCX, PDF, Markdown or UTF-8 text."""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import re
from unicodedata import normalize
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
STRICT_W = "{http://purl.oclc.org/ooxml/wordprocessingml/main}"
DRAFT_EXTENSIONS = (".docx", ".pdf", ".md", ".txt")
PROJECTION = "visible-text-v1"
DIGEST = re.compile(r"[a-fA-F0-9]{64}\Z")
NUMBER = r"[0-9]{1,6}(?![0-9])"
CLAIM_NAME = r"(?:权利要求(?:项)?|权项|权|claims?)"
CLAIM_HEAD = re.compile(
    rf"^\s*(?:(?:权利要求|权项|claim)\s*({NUMBER})(?:\s*[.:、)）]\s*|\s*$|\s+(?!\s*(?:所述|中)))"
    rf"|({NUMBER})\s*[.、)]\s*(?![0-9])|\(\s*({NUMBER})\s*\)\s*)", re.I)
PRINTED = re.compile(r"^\s*\[([0-9]{1,8})\]\s*")
SECTION_TITLES = {
    "claims": ("权利要求书", "权利要求", "权项", "claims", "what is claimed is"),
    "description": ("说明书", "技术领域", "背景技术", "发明内容", "实用新型内容", "具体实施方式",
                    "具体实施例", "实施例", "description", "detailed description", "background",
                    "summary of the invention", "detailed embodiments"),
    "drawings": ("附图", "附图说明", "附图标记", "附图标记说明", "附图标记列表",
                 "drawings", "brief description of drawings", "reference numerals"),
    "abstract": ("摘要", "说明书摘要", "abstract"),
    "disclosure": ("技术交底", "技术交底摘要"),
}
ADDITIONAL_DRAWING_TITLES = ("说明书附图", "附图及说明")
SECTION_TITLES["drawings"] += ADDITIONAL_DRAWING_TITLES
SECTIONS = {title: section for section, titles in SECTION_TITLES.items() for title in titles}
NON_CLAIM_TITLE = re.compile(
    r"^(?:#{1,6}\s|\[\d{1,8}\]|【[^】\n]+】\s*$"
    r"|(?:发明名称|实用新型名称|技术方案|有益效果|结构说明|装配说明|工作原理|附录)(?:\s*[:：])?\s*$"
    r"|图\s*[0-9]+\s*(?:[.:：、]|为|是|$))"
)
CLAIM_CONTINUATION = re.compile(
    r"^(?:所述|上述|其中|其|以及|并|且|或|还|在|wherein\b|whereby\b|the\b|said\b|and\b|further\b)", re.I
)
PLAIN_TITLE = re.compile(r"^[\u3400-\u9fff]{2,28}$")
CLAIM_LEAD = re.compile(
    r"^\s*(?:根据|按照|依照|依据|如|依|从属于)?\s*(?:前述|上述)?\s*(?:权利要求(?:项)?|权项)\s*"
    r"|^\s*[^.;:。；:\n]{0,120}?\b(?:of|according\s+to|as\s+(?:recited|claimed|defined)\s+in)"
    r"\s+(?:(any\s+one\s+of|any\s+of|either)\s+)?(?:the\s+)?claims?\b\s*", re.I)
CLAIM_MENTION = re.compile(r"(?:权利要求|权项|(?<!\w)claims?\b)\s*(?:[0-9]|任|[一二三四五六七八九十]|[上前]|中|所述|$)|\b(?:preceding|previous|earlier)\s+claims?\b", re.I)
UNNUMBERED = re.compile(r"^\s*(?:一种|一类|一项|一件|an?\s)", re.I)
CLAIM_LIKE = re.compile(r"^\s*(?:一种|一类|一项|一件|根据|按照|依照|依据|如权利要求|从属于|an?\s|the\s)", re.I)
SEPARATOR = re.compile(
    rf"\s*(或(?:者)?|或者|和|以及|及|与|、|[,，/]|[至到~–—-]|\b(?:or|and|to|through)\b)"
    rf"\s*(?:(?:权利要求|权项|claims?\b)\s*)?({NUMBER})", re.I)
ALTERNATIVE = re.compile(r"^\s*[,，]?\s*(?:中的?|之)?\s*(?:任(?:意|选)?一(?:项|个)?|any\s+one\b)", re.I)
DANGLING = re.compile(r"^\s*(?:或(?:者)?|和|以及|及|与|、|[至到~–—/-]|\b(?:or|and|to|through)\b)", re.I)
RANGES = {"至", "到", "~", "-", "–", "—", "to", "through"}
ORS = {"或", "或者", "or"}
AND = {"和", "以及", "及", "与", "and"}
MAX_PATHS = 128
MAX_DEPTH = 80


def normalized(text):
    return " ".join(normalize("NFKC", text).split())


def warning(code, message, paragraph=None):
    result = {"code": code, "message": message}
    if paragraph is not None:
        result["paragraph"] = paragraph
    return result


def heading(text, *, legacy=False):
    key = re.sub(r"^#{1,6}\s+", "", normalize("NFKC", text).strip())
    key = key.strip("[]【】:： *\t").lower()
    if legacy and key.replace(" ", "") in ADDITIONAL_DRAWING_TITLES:
        return None
    return SECTIONS.get(key) or SECTIONS.get(key.replace(" ", ""))


def mark_paragraphs(texts, *, legacy=False, pages=None):
    section = "other"
    rows = []
    for number, (text, auto_numbered) in enumerate(texts, 1):
        title_section = heading(text, legacy=legacy)
        label = PRINTED.match(normalize("NFKC", text))
        row = {"paragraph": number, "text": text, "section": "heading" if title_section else section}
        if label:
            row["label"] = label[1]
        if auto_numbered:
            row["auto_numbered"] = True
        if pages is not None:
            row["page"] = pages[number - 1]
        rows.append(row)
        if title_section:
            section = title_section
    return rows


def text_blocks(text):
    """Blank-line blocks, split at headings, printed labels and numbered claims."""
    block = []
    for line in text.splitlines():
        candidate = normalize("NFKC", line)
        is_heading = bool(heading(line) or re.match(r"^\s*#{1,6}\s", line))
        if not line.strip() or is_heading or CLAIM_HEAD.match(candidate) or PRINTED.match(candidate):
            if block:
                yield "\n".join(block), False
                block = []
        if is_heading:
            yield line, False
        elif line.strip():
            block.append(line)
    if block:
        yield "\n".join(block), False


def tag_name(node):
    return node.tag.rsplit("}", 1)[-1]


def word_run(run):
    pieces = []
    substitutions = {"tab": "\t", "ptab": "\t", "cr": "\n", "noBreakHyphen": "-"}
    for node in run:
        if not node.tag.startswith(W):
            continue
        name = tag_name(node)
        if name == "t":
            pieces.append(node.text or "")
        elif name == "br":
            if node.get(W + "type", "textWrapping") == "textWrapping":
                pieces.append("\n")
        elif name in substitutions:
            pieces.append(substitutions[name])
    return "".join(pieces)


def word_paragraph(node):
    chunks = []
    for child in node:
        if child.tag == W + "r":
            chunks.append(word_run(child))
        elif child.tag == W + "hyperlink":
            chunks.extend(word_run(run) for run in child.findall(W + "r"))
    return "".join(chunks)


def word_text(raw):
    with ZipFile(io.BytesIO(raw)) as package:
        try:
            root = ET.fromstring(package.read("word/document.xml"))
        except KeyError as error:
            raise ValueError("DOCX 缺少 word/document.xml") from error
        has_other_stories = any(re.match(r"word/(?:header|footer|footnotes|endnotes)[^/]*\.xml$", name)
                                for name in package.namelist())
    if root.tag == STRICT_W + "document":
        raise ValueError("Strict OOXML 正文的命名空间与现有 Word 导出器不兼容。请另存为 Word 文档 (.docx) 后提取。")
    body = root.find(W + "body")
    if body is None:
        raise ValueError("DOCX 缺少可与 Word 导出器对齐的正文 w:body")
    texts, warnings = [], []
    if has_other_stories or any(node.tag not in {W + "p", W + "sectPr"} for node in body):
        warnings.append(warning("docx_non_body", "表格、包裹段落、页眉页脚或注释区文字不计入 Word 正文段号。"))
    complex_content = {W + k for k in ("sdt", "ins", "del", "fldSimple", "fldChar", "instrText", "drawing",
                                        "object", "pict", "sym", "softHyphen", "moveFrom", "moveTo", "smartTag")}
    for index, paragraph in enumerate(body.findall(W + "p"), 1):
        texts.append((word_paragraph(paragraph), paragraph.find(f"{W}pPr/{W}numPr") is not None))
        hidden = sorted({tag_name(node) for node in paragraph.iter() if node.tag in complex_content})
        if hidden:
            warnings.append(warning("docx_complex_content", "段落含复杂节点，投影仅含导出器正文可见文本，请回查 "
                                    + "、".join(hidden), index))
    return texts, warnings


def references(body, *, overlong_ranges=None):
    """Return confirmed type, named reference candidates, explicit branches and ambiguity."""
    body = normalize("NFKC", body).strip()
    if not body:
        return None, [], [], "权项正文为空。"
    lead = CLAIM_LEAD.match(body)
    if not lead:
        if CLAIM_MENTION.search(body):
            return None, [], [], "正文内出现权项引用字样，引用关系未能从权项起始句确认。"
        return "independent", [], [], None
    tail = body[lead.end():]
    first = re.match(NUMBER, tail)
    if not first:
        return "dependent", [], [], "未能识别从属权项所引用的编号。"
    previous = int(first[0])
    targets, operators = [previous], []
    cursor = first.end()
    while link := SEPARATOR.match(tail, cursor):
        operator, current = link[1].lower(), int(link[2])
        if operator in RANGES:
            if not previous < current <= previous + MAX_PATHS:
                if overlong_ranges is not None and current > previous + MAX_PATHS:
                    overlong_ranges.append([previous, current])
                return "dependent", list(dict.fromkeys([*targets, current])), [], "引用范围倒置或超出可展开数量。"
            targets.extend(range(previous + 1, current + 1))
        else:
            targets.append(current)
        operators.append(operator)
        previous, cursor = current, link.end()
    targets = list(dict.fromkeys(targets))
    suffix = tail[cursor:]
    if DANGLING.match(suffix) or re.match(r"^\s*,\s*(?:权利要求|claims?\b)", suffix, re.I):
        return "dependent", targets, [], "引用连接词后缺少可确认的权项编号。"
    alternative = bool(lead[1] or ALTERNATIVE.match(suffix) or set(operators) & ORS)
    if operators and (not alternative or set(operators) & AND):
        return "dependent", targets, [], "多项引用的择一或共同限定关系未明确，需人工核对。"
    return "dependent", targets, [[target] for target in targets], None


def claim_parts(row):
    """Split printed starts within one paragraph without changing its Word number."""
    for line in row["text"].splitlines() or [""]:
        trimmed = line.lstrip()
        match = CLAIM_HEAD.match(normalize("NFKC", trimmed))
        if match:
            # Only the printed prefix is normalized for parsing. Keep the actual wording.
            end = next(i for i in range(1, len(trimmed) + 1)
                       if len(normalize("NFKC", trimmed[:i])) >= match.end())
            yield int(next(group for group in match.groups() if group is not None)), line, trimmed[end:].lstrip()
        else:
            yield None, line, line


def parse_claims(paragraphs, warnings, *, legacy=False):
    entries, current = [], None
    explicit_zone = any(heading(row["text"], legacy=legacy) == "claims" for row in paragraphs)
    inferred_zone_closed = False
    separated = False

    def add(number, raw, body, row):
        item = {"number": number, "claim": f"权 {number}" if number is not None else "未解析权项",
                "paragraphs": [row["paragraph"]], "segments": [{"paragraph": row["paragraph"], "text": raw}],
                "text": raw, "body": body}
        entries.append(item)
        return item

    for row in paragraphs:
        section = row["section"]
        in_claims = section == "claims"
        if ("page" in row and section == "heading" and current is not None
                and heading(row["text"], legacy=legacy) == "claims"):
            continue
        if not in_claims:
            if legacy or explicit_zone or section != "other":
                current = None
            if explicit_zone or section != "other" or inferred_zone_closed:
                continue
            if not legacy:
                text = row["text"].strip()
                if not text:
                    separated = True
                    continue
                if (separated and current is not None and current["body"].rstrip().endswith(("。", ".", "！", "？"))
                        and PLAIN_TITLE.fullmatch(text) and not CLAIM_CONTINUATION.match(text)):
                    inferred_zone_closed = True
                    current = None
                    continue
        separated = False
        for position, (number, raw, body) in enumerate(claim_parts(row)):
            if not raw.strip():
                continue
            if not legacy and not in_claims and (
                    heading(raw) is not None or NON_CLAIM_TITLE.match(normalize("NFKC", raw).strip())):
                # A title before the first numbered claim can still be the document title.
                inferred_zone_closed = bool(entries)
                current = None
                break
            if number is not None:
                if not in_claims and not CLAIM_LIKE.match(normalized(body)):
                    if not legacy:
                        current = None
                    warnings.append(warning("claim_candidate_uncertain", "区外编号段用途不明，需核对是否属于权利要求。", row["paragraph"]))
                    continue
                if not in_claims:
                    warnings.append(warning("heading_missing", "未找到权利要求标题，保留明确起始句作为权项候选。", row["paragraph"]))
                current = add(number, raw, body, row)
            elif position == 0 and (in_claims or (not legacy and current is not None)) and (
                    current is None or row.get("auto_numbered") or
                    (in_claims and current["body"].strip() and
                     (UNNUMBERED.match(normalized(raw)) or CLAIM_LEAD.match(normalized(raw))))):
                current = add(None, raw, body, row) if in_claims else None
                warnings.append(warning("claim_number_unknown", "权利要求区有未解析编号的段落，请核对自动编号或漏号。", row["paragraph"]))
            elif current is not None and (in_claims or not legacy):
                for field in ("text", "body"):
                    current[field] += "\n" + raw
                if row["paragraph"] not in current["paragraphs"]:
                    current["paragraphs"].append(row["paragraph"])
                    current["segments"].append({"paragraph": row["paragraph"], "text": raw})
                else:
                    current["segments"][-1]["text"] += "\n" + raw
    if not entries:
        warnings.append(warning("claims_unavailable", "未识别到权项，请回查原稿中的权利要求区。"))
    numbers = Counter(item["number"] for item in entries)
    for item in entries:
        number = item["number"]
        kind, direct, branches, reason = references(item["body"])
        item.update(claim_type=kind if number is not None else None, direct_references=direct,
                    branches=branches, paths=[])
        if reason:
            warnings.append(warning("claim_reference_uncertain", f'{item["claim"]}：{reason}', item["paragraphs"][0]))
        if number is not None and numbers[number] > 1:
            warnings.append(warning("claim_number_duplicate", f'{item["claim"]} 编号重复，保留全部候选。', item["paragraphs"][0]))
    resolve_paths(entries, numbers, warnings)
    return entries


def resolve_paths(entries, counts, warnings):
    by_number = {item["number"]: item for item in entries
                 if item["number"] is not None and counts[item["number"]] == 1}
    cache = {}

    # Only earlier claim numbers can contribute a path. Processing numerically makes
    # every parent available before its children and also blocks cycles.
    for number, item in sorted(by_number.items()):
        try:
            if item["claim_type"] == "independent":
                cache[number] = [[number]]
            else:
                result = []
                for (target,) in item["branches"]:
                    if target >= number:
                        raise ValueError(f"指向同号或在后编号的权 {target}，请核对引用顺序或环路")
                    if target not in by_number:
                        raise ValueError(f"权 {target} 未登记或有重复编号")
                    children = cache.get(target)
                    if not children:
                        raise ValueError(f"权 {target} 的引用路径尚未确认")
                    if any(len(path) >= MAX_DEPTH for path in children):
                        raise ValueError("引用路径超过展开深度")
                    result.extend([number, *child] for child in children)
                    if len(result) > MAX_PATHS:
                        raise ValueError("择一引用超过展开条数")
                cache[number] = result
            item["paths"] = cache[number]
        except ValueError as error:
            warnings.append(warning("claim_path_unresolved", f'{item["claim"]}：{error}。', item["paragraphs"][0]))


NAME = r"(?:[\u3400-\u9fff]{1,24}|[A-Za-z][A-Za-z_-]{1,24})"
MARK_PREFIX = rf"(?:^|[\n、,，;；。])\s*({NUMBER})\s*"
LEGACY_MARK_FIRST = re.compile(rf"{MARK_PREFIX}[-—–:]\s*({NAME})")
MARK_FIRST = re.compile(rf"{MARK_PREFIX}(?:[-—–:]|为|是|表示|代表)\s*({NAME})")
NAME_FIRST = re.compile(rf"({NAME})\s*(?:\(\s*({NUMBER})\s*\)|({NUMBER})(?![\d.]))")
FIGURE_REF = re.compile(rf"(?:附图|图)\s*\(?\s*{NUMBER}\)?(?:\s*[-—–至~、及和]\s*{NUMBER})*")
LEGACY_CONNECTOR = re.compile(r"设置于|设置在|安装在|安装于|位于|装在|接至|连接于|连接到|包括|读取|驱动|控制所述|所述|参见|如图|见图|低于|高于|等于")
CONNECTOR = re.compile(rf"(?:{LEGACY_CONNECTOR.pattern})|设于|装于|置于|布置于|固接于|连接至|固定于|"
                       r"朝向|远离|贴靠(?:于|在)?|压合于|压紧于|抵靠|"
                       r"绕过|绕开|靠近|越过|落在|流经|延伸至|延伸到|"
                       r"^(?:在|由|从|至|向|对|将|把|使|其|该|与)+")
NARRATIVE_PREFIX = re.compile(
    r"的|设|于|在|由|从|至|对|将|把|使|其|该|与|沿|过|用|[上下]方|[内外]侧|"
    r"自|围绕|环绕|时向|检查|且|两者|之间|依次|示出|连接|当|表示|随|同时|所示|背向|两个|"
    r"依靠|围住|落到|贴合|留有|到达|则|增加|配置|供|布置|以|嵌入|滴到|落到|确定|引导|或|"
    r"因而|因此|更换|按|若|相应|再|最后|形成|带动|接触|观察|启闭时|开启时|关闭时|装配时|运行时|工作时"
)
PART_QUALIFIER = re.compile(r"(?:[左右上下内外前后](?:侧|部)?|[主副]|第[一二三四五六七八九十0-9]+)$")
UNITS = re.compile(r"^\s*(?:lx|lm|mm|cm|kg|kPa|MPa|°C|℃|V|W|Hz|%|度|毫米|厘米|克|秒)\b", re.I)
NOT_COMPONENTS = {"图", "第", "权利要求", "権利要求", "权项", "实施例", "段", "页", "figure", "fig", "claim", "step"}


def narrative_name(raw, known):
    """Strip prose around a corroborated name without merging qualified part names."""
    if raw in known:
        return raw
    aliases = defaultdict(set)
    for name in known:
        if "的" in name:
            short = name.rsplit("的", 1)[1]
            if len(short) > 1 and short not in known:
                aliases[short].add(name)
    spellings = {name: name for name in known}
    spellings.update((short, next(iter(full))) for short, full in aliases.items() if len(full) == 1)
    for spelling in sorted(spellings, key=lambda name: (-len(name), name)):
        if raw.endswith(spelling):
            prefix = raw[:-len(spelling)]
            qualifier = PART_QUALIFIER.search(prefix)
            context = prefix[:qualifier.start()] if qualifier else prefix
            if not context or NARRATIVE_PREFIX.search(context) or CONNECTOR.search(context):
                return qualifier[0] + spelling if qualifier else spellings[spelling]
    return CONNECTOR.split(raw)[-1].strip()


def legend_candidates(paragraphs, warnings, *, legacy=False):
    occurrences, declared = [], defaultdict(set)
    for row in paragraphs:
        if row["section"] not in ("description", "drawings"):
            continue
        text = "\n".join(line for line in row["text"].splitlines() if not line.lstrip().startswith("!["))
        text = PRINTED.sub("", normalize("NFKC", text), count=1)
        position = row["paragraph"]
        figure_digits = set()
        if not legacy:
            for ref in FIGURE_REF.finditer(text):
                figure_digits.update(ref.start() + m.start() for m in re.finditer(r"[0-9]+", ref[0]))
        for match in (LEGACY_MARK_FIRST if legacy else MARK_FIRST).finditer(text):
            occurrences.append((match[1], match[2], position, True))
            declared[match[1]].add(match[2])
        for match in NAME_FIRST.finditer(text):
            if match.start(2 if match[2] else 3) in figure_digits or (not match[2] and UNITS.match(text[match.end():])):
                continue
            name = match[1]
            preceding = text[max(0, match.start() - 8):match.start()].rstrip()
            if preceding and preceding[-1].isdigit() and name.startswith(("与", "和", "及")):
                name = name[1:]
            occurrences.append((match[2] or match[3], name, position, False))

    groups = {}
    # For labels without a definition table, an independently seen shorter name
    # can also disambiguate a longer occurrence containing prose.
    seen_names = defaultdict(set)
    if not legacy:
        for mark, raw, _, explicit in occurrences:
            if not explicit and not declared[mark]:
                candidate = CONNECTOR.split(raw)[-1].strip()
                if candidate and candidate.lower() not in NOT_COMPONENTS:
                    seen_names[mark].add(candidate)
    for mark, raw, position, explicit in occurrences:
        if legacy:
            name = LEGACY_CONNECTOR.split(raw)[-1].strip()
        elif explicit:
            name = raw
        else:
            base = CONNECTOR.split(raw)[-1].strip()
            names = declared[mark] or (seen_names[mark] - {raw, base})
            name = narrative_name(raw, names)
        if not name or (name if legacy else name.lower()) in NOT_COMPONENTS:
            continue
        places = groups.setdefault((mark, name), [])
        if position not in places:
            places.append(position)
    by_mark = defaultdict(list)
    for mark, name in groups:
        by_mark[mark].append(name)
    for mark, names in by_mark.items():
        if len(names) > 1:
            first = min(groups[mark, name][0] for name in names)
            warnings.append(warning("legend_name_conflict", f'标号 {mark} 对应多个名称：{"、".join(names)}。', first))
    return [{"mark": mark, "name": name, "paragraphs": places}
            for (mark, name), places in groups.items()]


def derive(paragraphs, *, legacy=False):
    warnings = []
    labels = defaultdict(list)
    for row in paragraphs:
        if "label" in row:
            labels[row["label"]].append(row["paragraph"])
    for label, places in labels.items():
        if len(places) > 1:
            warnings.append(warning("paragraph_label_duplicate", f"印刷段号 [{label}] 重复：{places}。", places[0]))
    claims = parse_claims(paragraphs, warnings, legacy=legacy)
    legends = legend_candidates(paragraphs, warnings, legacy=legacy)
    return claims, legends, warnings


def extract(path, *, figures_dir=None, figure_pages=(), image_outputs=None):
    if figures_dir is not None and image_outputs is None:
        raise ValueError("导出附图需提供图像输出列表")
    extension = path.suffix.lower()
    if extension not in DRAFT_EXTENSIONS:
        raise ValueError("原稿格式须为 .docx、.pdf、.md 或 .txt")
    raw = path.read_bytes()
    if extension == ".docx":
        try:
            texts, warnings = word_text(raw)
        except (BadZipFile, ET.ParseError) as error:
            raise ValueError(f"无法解析 DOCX 正文：{error}") from error
    elif extension != ".pdf":
        texts, warnings = text_blocks(raw.decode("utf-8-sig")), []
    extra, pages = {}, None
    if extension == ".pdf":
        from pdf_draft import describe_page, page_lines, read_pdf

        pdf = read_pdf(raw)
        texts, pages, warnings, records = [], [], [], []
        for number, content in enumerate(pdf.pages, 1):
            lines = page_lines(content, number)
            records.append(describe_page(number, lines))
            blocks = list(text_blocks("\n".join(lines)))
            texts.extend(blocks)
            pages.extend([number] * len(blocks))
            if not blocks:
                warnings.append(warning("pdf_page_no_text", f"PDF 第 {number} 页未取得文字，请查看原页，必要时使用 OCR。"))
        extra["pdf_pages"] = records
        if figures_dir is not None:
            selected = sorted(set(figure_pages)) if figure_pages else [
                row["page"] for row in records if row["drawing_hint"]]
            if any(not 1 <= number <= len(records) for number in selected):
                raise ValueError(f"--figure-pages 须为 1–{len(records)} 的 PDF 物理页码")
            if selected:
                try:
                    images = pdf.render(raw, selected)
                except Exception as error:
                    warnings.append(warning("pdf_drawing_export_unavailable",
                                            f"附图页未导出：{error}。请从宿主 PDF 查看器逐图核读。"))
                else:
                    for row in records:
                        number = row["page"]
                        if number in images:
                            destination = figures_dir / f"page-{number:03d}.png"
                            row["image_file"] = str(destination)
                            image_outputs.append((destination, images[number]))
            else:
                warnings.append(warning("pdf_drawing_pages_unidentified",
                                        "未定位到附图页候选。请查原 PDF，并用 --figure-pages 指定要导出的物理页。"))
    paragraphs = mark_paragraphs(texts, pages=pages)
    if not any(row["text"].strip() for row in paragraphs):
        warnings.append(warning("draft_empty", "正文没有可抽取文字，请核对源文件和文字层。"))
    claims, legends, parsed = derive(paragraphs)
    return {"schema_version": 1, "projection": PROJECTION, "source_file": path.name,
            "source_sha256": hashlib.sha256(raw).hexdigest(), "paragraphs": paragraphs,
            "claims": claims, "figure_legend_candidates": legends, "parse_warnings": [*warnings, *parsed], **extra}


def check_digest(value, path="source_sha256"):
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise ValueError(f"{path} 必须是 64 位 SHA-256")
    return value.lower()


def load_snapshot(path):
    from render_review import unique_fields

    snapshot = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    if (not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int
            or snapshot["schema_version"] != 1 or snapshot.get("projection") != PROJECTION):
        raise ValueError("原稿快照 schema_version 或文本投影策略不受支持")
    if not isinstance(snapshot.get("source_file"), str) or not snapshot["source_file"].strip():
        raise ValueError("快照缺少 source_file")
    check_digest(snapshot.get("source_sha256"), "snapshot.source_sha256")
    paragraphs = snapshot.get("paragraphs")
    if not isinstance(paragraphs, list):
        raise ValueError("snapshot.paragraphs 必须是段落数组")
    for index, row in enumerate(paragraphs, 1):
        if (not isinstance(row, dict) or type(row.get("paragraph")) is not int or row["paragraph"] != index
                or not isinstance(row.get("text"), str) or type(row.get("auto_numbered", False)) is not bool):
            raise ValueError(f"snapshot.paragraphs[{index}] 的段号、文本或自动编号标记无效")
    pages = None
    if "pdf_pages" in snapshot:
        pdf_pages = snapshot["pdf_pages"]
        if (not isinstance(pdf_pages, list) or not pdf_pages
                or any(not isinstance(row, dict) or type(row.get("page")) is not int or row["page"] != number
                       or not isinstance(row.get("figures"), list)
                       or not all(isinstance(figure, str) for figure in row["figures"])
                       or type(row.get("drawing_hint")) is not bool
                       or ("image_file" in row and not isinstance(row["image_file"], str))
                       for number, row in enumerate(pdf_pages, 1))):
            raise ValueError("snapshot.pdf_pages 必须按 PDF 物理页序记录连续页码与图号候选")
        pages = [row.get("page") for row in paragraphs]
        if any(type(page) is not int or not 1 <= page <= len(pdf_pages) for page in pages) or pages != sorted(pages):
            raise ValueError("snapshot.paragraphs[].page 须按 PDF 物理页排序，并指向 snapshot.pdf_pages 中的页")
    texts = [(row["text"], row.get("auto_numbered", False)) for row in paragraphs]
    current_paragraphs = mark_paragraphs(texts, pages=pages)
    current_claims, current_legends, current_warnings = derive(current_paragraphs)
    cached = (snapshot.get("claims"), snapshot.get("figure_legend_candidates"))
    logged = snapshot.get("parse_warnings")
    if (not isinstance(logged, list) or any(not isinstance(item, dict)
            or not all(isinstance(item.get(field), str) for field in ("code", "message"))
            or ("paragraph" in item and (type(item["paragraph"]) is not int or not 1 <= item["paragraph"] <= len(paragraphs)))
            for item in logged)):
        raise ValueError("snapshot.parse_warnings 缺失或无效")
    if paragraphs == current_paragraphs and cached == (current_claims, current_legends):
        if any(item not in logged for item in current_warnings):
            raise ValueError("snapshot.parse_warnings 缺失或无效")
        return snapshot
    # The visible-text projection did not change. Check the complete historical
    # cache before replacing only the fields derived from that projection.
    if paragraphs != mark_paragraphs(texts, legacy=True, pages=pages):
        raise ValueError("snapshot.paragraphs 的章节或印刷段号与段落原文不一致")
    old_claims, old_legends, old_warnings = derive(paragraphs, legacy=True)
    if cached != (old_claims, old_legends):
        raise ValueError("快照的权项或附图标记候选与段落文本不一致")
    if any(item not in logged for item in old_warnings):
        raise ValueError("snapshot.parse_warnings 缺失或无效")
    retained = [item for item in logged if item not in old_warnings]
    return {**snapshot, "paragraphs": current_paragraphs, "claims": current_claims,
            "figure_legend_candidates": current_legends, "parse_warnings": [*retained, *current_warnings]}


def read_draft(path):
    return load_snapshot(path) if path.suffix.lower() == ".json" else extract(path)


def source_location(snapshot, paragraph):
    row = snapshot["paragraphs"][paragraph - 1]
    label = f' [{row["label"]}]' if "label" in row else ""
    page = f'PDF 第 {row["page"]} 页 · ' if "page" in row else ""
    return f"{page}第{paragraph}段{label}"


def prefill(snapshot):
    from render_review import validate
    from review_common import MAX_ROWS, MAX_TEXT
    from schema_helper import prefill_placeholder, skeleton

    data = skeleton()
    digest, source = snapshot["source_sha256"], snapshot["source_file"]
    data["source_sha256"] = digest
    data["version"] = f"待核原稿：{source}"
    data["conclusion"] = "已生成原稿提取候选。权项、技术因果、图文和现有技术仍需核查。"
    data["draft_extract"] = {"source_file": source, "verified": False, "parse_warnings": []}
    pending = "已取得原稿，待回查"
    for row in data["coverage"]:
        row["note"] = pending
    for gap in data["gaps"]:
        gap["note"] = pending
    issue, action = prefill_placeholder()
    data["issues"], data["actions"] = [issue], [action]
    causal = data["causal_review"]
    causal["scope"] = f"已提取 {source} 的正文候选，技术因果待核。"
    problem = causal["problems"][0]
    problem.update(statement="待提取技术问题", location="原稿背景和技术问题待定位")
    chain = causal["chains"][0]
    for row in chain["evidence"]:
        row.update(location="原稿对应位置待核", quote="无可核引文。", reason="本环节证据待回查。")
    chain["gaps"] = ["逐项核对技术问题、方案作用过程及效果的原文依据。"]
    chain.update(dict.fromkeys(("scenario", "failure", "cause", "features", "mechanism",
                               "effect", "limits", "countercheck"), pending))
    counts = Counter(item["number"] for item in snapshot["claims"])
    data["claim_index"] = []
    targets, chains = [], []
    for item in snapshot["claims"]:
        number = item["number"]
        kind = item["claim_type"]
        if number is None or counts[number] != 1 or kind is None:
            continue
        location = "、".join(source_location(snapshot, p) for p in item["paragraphs"][:4])
        paths = [" → ".join(map(str, path)) for path in item["paths"]] or [f"{number}（引用路径待核）"]
        if len(targets) + len(paths) > MAX_ROWS:
            data["draft_extract"]["parse_warnings"].append(warning(
                "prefill_capacity", f'{item["claim"]} 未写入预填草稿，请从原稿快照补登记。', item["paragraphs"][0]))
            continue
        displayed = " / ".join(paths)
        if len(displayed) > MAX_TEXT:
            displayed = f"{number}（{len(paths)} 条候选路径，见因果目标和原稿快照）"
        data["claim_index"].append({"claim": item["claim"], "kind": kind, "claim_type": kind,
                                    "path": displayed, "summary": f"{location}。抽取候选，待原文复核。"})
        for path in paths:
            order = len(targets) + 1
            targets.append({"id": f"T-{order}", "claim": item["claim"], "path": path, "kind": kind})
            chains.append({**deepcopy(chain), "id": f"C-{order}", "target_id": f"T-{order}"})
    if targets:
        causal.update(targets=targets, chains=chains)
    else:
        causal["targets"][0].update(claim="权项待确认", path="待回原稿登记编号及引用路径")
    counts = Counter(row["mark"] for row in snapshot["figure_legend_candidates"])
    data["figure_audit"]["legend"] = [
        {"mark": row["mark"], "name": row["name"],
         "source": "、".join(source_location(snapshot, pos) for pos in row["paragraphs"][:4]),
         "not_located_reason": "原文抽取候选，待与附图逐引注核对。"}
        for row in snapshot["figure_legend_candidates"] if counts[row["mark"]] == 1
    ]
    return validate(data)


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_outputs(*outputs):
    """Exclusively create the selected outputs and roll back on a partial failure."""
    destinations = [path.resolve() for path, _ in outputs]
    if len(set(destinations)) != len(destinations):
        raise ValueError("各输出文件须使用不同路径")
    for path, _ in outputs:
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"输出文件已存在：{path}")
        if not path.parent.is_dir():
            raise ValueError(f"输出目录不存在：{path.parent}")
    created = []
    try:
        for path, content in outputs:
            with path.open("xb") as stream:
                created.append(path)
                stream.write(content)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description="提取原稿正文、权项和附图标记候选")
    parser.add_argument("source", type=Path, help="DOCX、PDF、Markdown 或 UTF-8 TXT 原稿")
    parser.add_argument("--snapshot", type=Path, required=True, help="新原稿快照 JSON")
    parser.add_argument("--prefill", type=Path, help="新 Schema 5 预填草稿 JSON")
    parser.add_argument("--clues", type=Path, help="新事实线索 JSON，预填时默认在其目录生成 review-clues.json")
    parser.add_argument("--figures-dir", type=Path, help="将 PDF 附图页导出为 PNG 到指定目录")
    parser.add_argument("--figure-pages", type=int, nargs="+", metavar="页码",
                        help="导出指定的 PDF 物理页码（从 1 起，以空格分隔），省略时使用附图页候选")
    args = parser.parse_args()
    try:
        if args.figure_pages and args.figures_dir is None:
            raise ValueError("--figure-pages 须与 --figures-dir 一起使用")
        if args.figures_dir is not None and args.source.suffix.lower() != ".pdf":
            raise ValueError("--figures-dir 仅支持 PDF 原件")
        images = []
        snapshot = extract(args.source, figures_dir=args.figures_dir, figure_pages=args.figure_pages or (),
                           image_outputs=images)
        snapshot_bytes = json_bytes(snapshot)
        outputs = [(args.snapshot, snapshot_bytes)]
        clues_path = args.clues
        if args.prefill:
            outputs.append((args.prefill, json_bytes(prefill(snapshot))))
            clues_path = clues_path or args.prefill.with_name("review-clues.json")
        if clues_path:
            from review_clues import build_clues

            outputs.append((clues_path, json_bytes(build_clues(snapshot, snapshot_bytes))))
        if images:
            args.figures_dir.mkdir(parents=True, exist_ok=True)
        write_outputs(*outputs, *images)
    except FileExistsError as error:
        parser.exit(2, f"提取失败：{error}。请使用新目录或指定不同的输出文件名。\n")
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"提取失败：{error}\n")
    print(f'已提取 {len(snapshot["paragraphs"])} 段、{len(snapshot["claims"])} 条权项候选，'
          f'有 {len(snapshot["parse_warnings"])} 条解析提示。请回查原稿。')
    if clues_path:
        print(f"事实线索：{clues_path}")
    for entry in snapshot["parse_warnings"]:
        if entry["code"].startswith("pdf_"):
            print(entry["message"])


if __name__ == "__main__":
    main()
