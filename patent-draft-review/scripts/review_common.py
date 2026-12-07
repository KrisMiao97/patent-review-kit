"""Shared field checks and HTML primitives for the offline report."""

import html
import re


SUPPORT = {
    "supported": "有依据", "partial": "部分有依据", "gap": "依据有缺口",
    "unverified": "待核验", "na": "不适用",
}
APPLICABILITY = {
    "current_draft": "当前稿件可考虑",
    "review": "本轮可做的核查",
    "future_draft": "后续新稿参考",
    "procedure_check": "先核对适用程序",
}
LABELS = {
    "reviewed": "good", "partial": "warn", "missing": "warn", "unread": "warn",
    "seen": "good", "unclear": "warn", "supported": "good", "gap": "warn",
    "unverified": "warn", "pending": "warn", "resolved": "good", "ready": "good",
    "high": "danger", "medium": "warn", "unavailable": "warn", "risk": "warn",
    "insufficient": "warn", "legacy": "warn",
}
ISSUE_ID = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,47}\Z")
MAX_ROWS = 2000
MAX_TEXT = 4000


def record(value, path, fields=(), choices=None):
    if not isinstance(value, dict):
        raise ValueError(f"{path} 必须是对象")
    for field in fields:
        item = value.get(field)
        if not isinstance(item, str) or not item.strip() or len(item) > MAX_TEXT:
            raise ValueError(f"{path}.{field} 必须是 1–{MAX_TEXT} 字的非空文本")
    for field, options in (choices or {}).items():
        item = value.get(field)
        if not isinstance(item, str) or item not in options:
            raise ValueError(f"{path}.{field} 无效，可选 {', '.join(options)}")
    return value


def rows(data, field):
    value = data.get(field)
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise ValueError(f"{field} 必须是最多含 {MAX_ROWS} 行的数组")
    return ((item, f"{field}[{index}]") for index, item in enumerate(value, 1))


def issue_rows(issue, field, path, fields, required=True):
    value = issue.get(field)
    if not isinstance(value, list) or len(value) > MAX_ROWS or (required and not value):
        minimum = 1 if required else 0
        raise ValueError(f"{path}.{field} 必须包含 {minimum}–{MAX_ROWS} 条记录")
    for index, item in enumerate(value, 1):
        item_path = f"{path}.{field}[{index}]"
        yield record(item, item_path, fields), item_path


def require_unique(values, field):
    if len(set(values)) != len(values):
        raise ValueError(f"{field} 不得重复")


def check_links(item, path, issue_ids):
    links = item.get("issues")
    if not isinstance(links, list) or len(links) > MAX_ROWS:
        raise ValueError(f"{path}.issues 必须是意见编号数组")
    if any(not isinstance(link, str) or link not in issue_ids for link in links):
        raise ValueError(f"{path}.issues 含未定义的意见编号")
    require_unique(links, f"{path}.issues")


def source_links(value, allowed, path):
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise ValueError(f"{path} 必须是引用编号数组")
    if any(not isinstance(item, str) or item not in allowed for item in value):
        raise ValueError(f"{path} 含未定义的引用编号")
    require_unique(value, path)


# Paths from the approved offline report specimen, drawn on a 24-unit grid.
ICON_PATHS = {
    "document": "M5 2.5h9l4 4v15H5zM14 3v5h4M8 12h7M8 16h6",
    "warning": "M12 3 22 20H2zM12 9v5M12 16.5v.8",
    "forward": "m9 5 7 7-7 7",
    "expand": "M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5",
    "chevron": "m5.5 9 6.5 6 6.5-6",
    "book": "M3 4h6q3 0 3 3 0-3 3-3h6v15h-6q-3 0-3 2 0-2-3-2H3zM12 7v14",
    "folder": "M3 6h7l2 2h9v12H3z",
    "up": "m6 12 6-6 6 6M12 6v14",
    "down": "m6 12 6 6 6-6M12 18V4",
    "close": "M6 6l12 12M18 6 6 18",
}


def icon(name):
    """Decorative icon next to a text label; never a separate focus target."""
    return (f'<svg class="icon icon-{name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" '
            f'aria-hidden="true" focusable="false"><path d="{ICON_PATHS[name]}"></path></svg>')


def e(value):
    return html.escape(str(value), quote=True)


def reading_text(value):
    # Keep short patent references together without affecting longer paragraphs.
    escaped = e(value)
    return re.sub(r"(?:权(?:利要求)?|图|PDF)[ \t]{0,2}[0-9]{1,4}(?:[–—-][0-9]{1,4})?(?![0-9])", r'<span class="keep">\g<0></span>', escaped)


def chip(status, labels):
    return f'<span class="chip {LABELS.get(status, "neutral")}">{labels[status]}</span>'


def text_cell(value):
    return f'<span class="copy">{reading_text(value)}</span>'


def issue_link(issue_id, label=None):
    return f'<a class="issue-link" href="#issue-{e(issue_id)}">{e(label or issue_id)}</a>'


def issue_links(ids):
    return " ".join(issue_link(issue_id) for issue_id in ids) or "—"


def table(headers, records, empty):
    if not records:
        return f'<p class="empty">{e(empty)}</p>'
    head = "".join(f'<th scope="col" role="columnheader">{e(header)}</th>' for header in headers)
    body = []
    for cells, attributes in records:
        formatted = "".join(
            f'<td role="cell"><span class="cell-label" aria-hidden="true">{e(header)}</span><div>{cell}</div></td>'
            for header, cell in zip(headers, cells)
        )
        body.append(f'<tr role="row"{attributes}>{formatted}</tr>')
    return (f'<table role="table"><thead role="rowgroup"><tr role="row">{head}</tr></thead>'
            f'<tbody role="rowgroup">{"".join(body)}</tbody></table>')


def edit_scope(edit, structured):
    if not structured:
        return '<p class="stage-note"><b>适用阶段待补核</b> 此建议来自旧记录。</p>'
    scope = edit["applicability"]
    return f'<p class="stage-note"><b>{APPLICABILITY[scope["kind"]]}</b> {e(scope["note"])}</p>'


def section(section_id, title, content, classes=""):
    return (f'<section id="{section_id}" class="section {classes}" aria-labelledby="{section_id}-title">'
            f'<h2 id="{section_id}-title">{title}</h2>{content}</section>')


def paragraphs(values):
    return "".join(f'<p class="copy">{reading_text(text)}</p>' for text in values)
