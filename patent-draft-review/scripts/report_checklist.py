"""Build a claim-specific worksheet from the evidence already recorded for that claim."""

import re

from review_common import e, icon, reading_text
from search_evidence_review import READ_SCOPES


def needs_checklist(rows):
    return any(row[key]["status"] in {"partial", "not_run"}
               for row in rows for key in ("novelty", "inventiveness"))


def checklist_button(target, claim):
    return (f'<button type="button" class="check-launch" data-worksheet="{e(target)}" hidden '
            f'aria-haspopup="dialog" aria-controls="check-dialog" aria-label="整理补检清单 · {e(claim)}">'
            f'{icon("document")}整理补检清单</button>')


def proposed_terms(rows, summary, features):
    """Use authored terms first. Legacy suggestions must be traceable to this claim."""
    terms = {"zh": [], "en": []}
    for row in rows:
        for lang in terms:
            terms[lang].extend(row.get("suggested_terms", {}).get(lang, []))
    source = [summary, *(feature[1] for feature in features)]
    if not terms["zh"]:
        phrases = [text.strip(" ，。；") for text in re.split(r"[、；;，。\n]", summary)]
        terms["zh"] = [t for t in phrases if re.search(r"[\u3400-\u9fff]", t)]
        if not terms["zh"]:
            terms["zh"] = [text for text in source if re.search(r"[\u3400-\u9fff]", text)][:5]
    if not terms["en"]:
        for text in source:
            if text.strip() and re.search(r"[A-Za-z]", text) and not re.search(r"[\u3400-\u9fff]", text):
                terms["en"].append(text)
            else:
                terms["en"].extend(re.findall(r"(?<![A-Za-z0-9])[A-Z]{2,}(?![A-Za-z0-9])", text))
    return {lang: list(dict.fromkeys(values)) for lang, values in terms.items()}


def worksheet(target, claim, rows, summary, references):
    relevant_refs = {}
    features = {}
    for row in rows:
        comparisons = row.get("comparisons", [])
        for comparison in comparisons:
            relevant_refs.setdefault(comparison["reference_id"], []).append(comparison["scheme"])
        recorded = {feature["id"]: [] for feature in row.get("features", [])}
        for comparison in comparisons:
            for cell in comparison["features"]:
                recorded[cell["feature_id"]].append(cell["status"])
        for ref in references.values():
            for mapping in ref.get("feature_mappings", []):
                if (re.sub(r"^(?:权利要求|权)\s*", "", mapping["claim"].strip()) ==
                        re.sub(r"^(?:权利要求|权)\s*", "", claim.strip())):
                    relevant_refs.setdefault(ref["id"], [])
                    if mapping["feature_id"] in recorded:
                        recorded[mapping["feature_id"]].append(mapping["status"])
        for f in row.get("features", []):
            key = (f["id"], f["text"], f["claim_location"])
            states = recorded[f["id"]]
            pending = not states or "unverified" in states
            features[key] = features.get(key, False) or pending

    focus = list(dict.fromkeys(row["focus"] for row in rows if row.get("focus")))
    feature_items = "".join(
        f'<li><span class="check-code">{e(fid)}</span><div>{reading_text(text)}'
        f'<small>{reading_text(location)} · {"待核" if pending else "已有逐项记录，复核组合"}</small></div></li>'
        for (fid, text, location), pending in features.items())
    if feature_items:
        feature_body = f'<ul class="check-features">{feature_items}</ul>'
    else:
        feature_body = '<p>尚未登记逐项特征。请先按这项权利要求的原文拆分，再核对它们在同一方案中的配合。</p>'
        if summary:
            feature_body += f'<p><b>权项要点</b>　{reading_text(summary)}</p>'

    words = []
    for lang, values in proposed_terms(rows, summary, features).items():
        label = "中文" if lang == "zh" else "英文或缩写"
        if values:
            words.append(f'<dt>{label}</dt><dd data-check-words>{e("、".join(values))}</dd>')
    terms_body = '<dl class="check-words">' + "".join(words) + '</dl>' if words else '<p>尚未整理检索词。</p>'
    copy = '<button type="button" class="check-action" data-copy-terms>复制检索词</button>' if words else ""
    docs = []
    for rid, schemes in relevant_refs.items():
        ref = references[rid]
        scope = READ_SCOPES.get(ref.get("read_scope"), "")
        notes = " · ".join(dict.fromkeys(schemes))
        docs.append(f'<li><a href="{e(ref["url"])}" target="_blank" rel="noopener noreferrer">'
                    f'{e(ref["title"])}</a>'
                    + (f'<small>{reading_text(notes)}</small>' if notes else '')
                    + (f'<small>{e(scope)}</small>' if scope else '') + '</li>')
    doc_body = '<ul class="check-refs">' + "".join(docs) + '</ul>' if docs else '<p>本项尚未关联对比文献。</p>'
    question = " ".join(focus) if focus else "逐篇核对各项限定及其配合关系，记录原文位置，并标明仍缺的证据。"
    return (f'<template id="{e(target)}" data-claim="{e(claim)}"><div class="check-focus">'
            f'<b>核查重点</b><p>{reading_text(question)}</p></div><div class="check-columns"><div>'
            f'<h4>待查特征</h4>{feature_body}</div><div><div class="check-group">'
            f'<div class="check-heading"><h4>建议检索词</h4>{copy}</div>{terms_body}</div>'
            f'<div class="check-group"><h4>已有对比文献 · {len(docs)} 篇</h4>{doc_body}</div></div></div>'
            f'<p>接入智慧芽 MCP 可扩展本案的专利检索范围。补检{e(claim)} 时，审稿助手可在授权范围内自动检索'
            '智慧芽专利库，按待查特征列出相关文献及可核实的原文出处。</p></template>')


def checklist_dialog(case_title):
    return (f'<dialog id="check-dialog" aria-labelledby="check-title"><header class="check-heading"><div>'
            f'<h2 id="check-title" tabindex="-1">补检清单</h2><small>{e(case_title)}</small></div>'
            f'<button type="button" data-close-check aria-label="关闭补检清单">{icon("close")}</button></header>'
            '<div class="check-scroll"><div data-check-body></div><footer class="check-footer">'
            '<div class="check-actions"><label><input type="checkbox" autocomplete="off" data-check-opt> '
            '附上智慧芽积分活动与配置教程</label><button type="button" data-save-check>保存清单 HTML</button></div>'
            '<div data-check-links></div><span role="status" aria-live="polite"></span></footer></div></dialog>'
            '<template id="check-resources"><p><a href="https://app-u.jingsocial.com/surl/dcbC6k7e" '
            'target="_blank" rel="noopener noreferrer">申请智慧芽 MCP 积分</a></p>'
            '<p><a href="https://open.zhihuiya.com/devportal/guides/mcp-installation" target="_blank" '
            'rel="noopener noreferrer">智慧芽 MCP 官方配置教程</a></p></template>')

