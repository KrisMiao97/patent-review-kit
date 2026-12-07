"""Render the same issue records in the order of their original locations."""

from collections import defaultdict
import re

from draft_quotes import locations
from review_common import e, icon, paragraphs, reading_text


SOURCE_GROUPS = {
    "abstract": "摘要", "claims": "权利要求", "description": "说明书",
    "drawings": "附图", "other": "其他或位置待补核",
}
FIGURE_NUMBER = re.compile(r"图\s*(\d+)(?:\s*[（(]?([a-zA-Z])[）)]?)?")


def source_order(issue, figures):
    section = issue["section"] if issue["section"] in SOURCE_GROUPS else "other"
    originals = issue["originals"]
    places = [locations(row["location"]) for row in originals]
    first = 10**9
    suffix = ""
    display = ""
    if section == "claims":
        claims = [number for row in places for number in row.claims]
        if not claims:
            claims = [number for claim in issue.get("claims", []) for number in locations(claim).claims]
        first = min(claims, default=first)
    elif section == "description":
        labels = [int(label) for row in places for label in row.labels]
        physical = [number for row in places for number in row.paragraphs]
        first = min(labels or physical or [first])
    elif section == "drawings":
        names = [row["figure"] for row in figures if issue["id"] in row["issues"]]
        names.extend(row["location"] for row in originals)
        markers = [(int(m[1]), (m[2] or "").lower()) for name in names for m in FIGURE_NUMBER.finditer(name)]
        first, suffix = min(markers, default=(first, ""))
        if markers:
            display = f"图 {first}{suffix}"
    return section, first, suffix, display


def authorized_review_edits(issue):
    return [edit for edit in issue["edits"] if edit.get("applicability", {}).get("kind") == "review"]


def suggestions(issue, phase):
    edits = issue["edits"]
    if phase == "granted":
        texts = [edit["text"] for edit in authorized_review_edits(issue)]
        return texts or ["核对原文与授权权项，记录对权项解释、稳定性或取证的影响。"]
    if phase in ("before_filing", "pre_filing", "pending"):
        return [edit["text"] for edit in edits]
    return [issue.get("decision", {}).get("next", "请先核对适用阶段和原文。")]


def source_row(issue, section, number, suffix, location, phase):
    sources = "".join(f'<li><b>{reading_text(row["location"])}</b>{paragraphs([row["quote"]])}</li>'
                      for row in issue["originals"])
    return (f'<article class="source-review-row" data-source-kind="{section}" data-source-order="{number}" '
            f'data-source-suffix="{e(suffix)}" data-source-issue="{e(issue["id"])}">'
            f'<h4><a href="#issue-{e(issue["id"])}" class="source-issue-link">{e(issue["id"])}</a>'
            f' {reading_text(issue["title"])}</h4>'
            + (f'<p class="source-figure-location">{reading_text(location)}</p>' if location else "")
            + f'<ul class="source-review-quotes">{sources}</ul>'
            + f'<div class="source-review-advice"><b>{"核查建议" if phase == "granted" else "处理或修改建议"}</b>'
            + paragraphs(suggestions(issue, phase)) + '</div></article>')


def source_groups(groups):
    return "".join(f'<section class="source-review-group" data-source-group="{key}"><h3>{label}</h3>'
                   f'{"".join(groups[key])}</section>' for key, label in SOURCE_GROUPS.items() if groups[key])


def source_review_view(data):
    phase = data.get("phase")
    ordered = [(*source_order(issue, data["figures"]), issue) for issue in data["issues"]]
    rank = {key: index for index, key in enumerate(SOURCE_GROUPS)}
    ordered.sort(key=lambda item: (rank[item[0]], item[1], item[2], item[4]["id"]))
    primary, editorial = defaultdict(list), defaultdict(list)
    for section, number, suffix, place, issue in ordered:
        impact = issue.get("impact", {})
        routine = (phase == "granted" and issue["priority"] == "low"
                   and (issue.get("decision", {}).get("area") == "writing"
                        or section in ("abstract", "description"))
                   and impact.get("claim", "none") == impact.get("effect", "none") == "none")
        (editorial if routine else primary)[section].append(source_row(issue, section, number, suffix, place, phase))
    result = source_groups(primary)
    if editorial:
        result += ('<details class="source-review-editorial" id="source-editorial">'
                   f'<summary>一般文字校对{icon("chevron")}</summary>' + source_groups(editorial) + '</details>')
    return result or '<p class="empty">本轮未单列审核意见。</p>'
