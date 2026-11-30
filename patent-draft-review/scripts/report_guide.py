"""Evidence-bound visuals and optional local sources for the offline reading guide."""
import base64
import json
import re
from collections import Counter
from pathlib import Path

from review_common import e, icon, paragraphs, reading_text, table


def page_number(row):
    match = re.search(r"PDF\s*第\s*(\d+)\s*页", row["source"] + " " + row["label"], re.I)
    return match[1] if match else None


def drawing_records(data, folder):
    root = folder.resolve()
    pages = data.get("drawing_pages", [])
    numbers = Counter(page_number(row) for row in pages)
    result = {}
    total = 0
    for i, row in enumerate(pages, 1):
        path = (root / row["file"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("附图路径不得越过输入数据目录")
        with path.open("rb") as stream:
            payload = stream.read(16 * 1024 * 1024 + 1)
        total += len(payload)
        if len(payload) > 16 * 1024 * 1024 or total > 64 * 1024 * 1024:
            raise ValueError("附图单张最多 16 MiB，合计最多 64 MiB")
        if payload.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "png"
        elif payload.startswith(b"\xff\xd8\xff"):
            mime = "jpeg"
        else:
            raise ValueError(f"不是有效的 PNG/JPEG 图片：{row['file']}")
        num = page_number(row)
        target = "page-" + num if num and numbers[num] == 1 else f"sheet-{i}"
        result[row["file"]] = dict(row, anchor=target, src="data:image/" + mime + ";base64," + base64.b64encode(payload).decode("ascii"))
    return result


FIGURE_LABEL = re.compile(r"图\s*(\d+[a-z]?)(?![\da-z]|\s*/\s*\d)", re.I)


def figure_ids(text):
    return set(FIGURE_LABEL.findall(text))


def guide_modes(data, images):
    summary = data.get("mechanism_summary") or {}
    if "modes" in summary:
        return summary["modes"]
    # Legacy reports may explicitly identify modes and cite their drawings in the operating records.
    modes = []
    for row in data.get("conditions", []):
        if not re.search(r"模式|状态", row["condition"]):
            continue
        refs = figure_ids(row["source"]) | figure_ids(row["behavior"])
        ranked = [(len(refs & figure_ids(img["label"])), file) for file, img in images.items()]
        best = max((score for score, _ in ranked), default=0)
        candidates = [file for score, file in ranked if score == best]
        if not best or len(candidates) != 1:
            return []
        modes.append(dict(label=row["condition"], text=row["behavior"], figure=candidates[0]))
    return modes if len(modes) == 2 and modes[0]["figure"] != modes[1]["figure"] else []


def visual(img, target):
    caption = img["label"]
    figures = ["图 " + number for number in FIGURE_LABEL.findall(caption)]
    short = "、".join(dict.fromkeys(figures)) or caption
    return (f'<a class="guide-figure" href="#{e(target)}" data-photo="{e(target)}">'
            f'<span class="diagram-frame"><img class="guide-image" data-drawing-file="{e(img["file"])}" '
            f'data-figure-count="{len(figures)}" data-sheet="{str(bool(page_number(img))).lower()}" src="{img["src"]}" alt="{e(caption)}"></span>'
            f'<span>{e(short)} <span class="enlarge">放大 {icon("expand")}</span></span></a>')


def guide_and_gallery(data, images, details):
    info = data.get("mechanism_summary") or {}
    modes = guide_modes(data, images)
    purpose = info.get("purpose") or next(iter(data.get("case_intro") or data.get("technology") or []), "")
    scope = info.get("claim_scope", "")
    if not scope:
        scope = "；".join(row["claim"] + " · " + row["subject"] for row in data.get("claim_index", [])
                         if row.get("claim_type") == "independent" and row.get("subject"))
    steps = "".join(f'<li>{reading_text(step)}</li>' for step in info.get("steps", []))
    lead = f'<p class="guide-purpose">{reading_text(purpose)}</p>' if purpose else ""
    work = f'<h3>工作原理</h3><ol>{steps}</ol>' if steps else ""
    scope_html = f'<div class="guide-scope"><h3>独权核心保护什么</h3>{paragraphs([scope])}</div>' if scope else ""
    core_file = info.get("figure")
    source_file = info.get("figure_page")
    # A different registered full sheet is an alternate source only when the guide asset is a crop.
    core_is_crop = bool(source_file and core_file and not page_number(images[core_file]))
    panels = []
    displayed_crops = {}
    for mode in modes:
        image = images[mode["figure"]]
        target = images[mode.get("figure_page", mode["figure"])]["anchor"]
        if mode.get("figure_page") and mode["figure"] != mode["figure_page"] and not page_number(image):
            displayed_crops[mode["figure"]] = target
        label = mode["label"]
        concise = re.search(r"[（(]([^（）()]+(?:模式|状态))[）)]$",label)
        heading = concise[1] if concise else label
        panels.append(f'<article class="mode-panel"><h3 title="{e(label)}">{e(heading)}</h3>'
                      f'<p>{reading_text(mode["text"])}</p>{visual(image,target)}</article>')
    if panels:
        guide = lead + '<div class="mode-pair">' + "".join(panels) + '</div>' + scope_html
        full_modes = "".join("<h4>"+e(m["label"])+"</h4>"+paragraphs([m["text"]]) for m in modes)
        guide += details("mechanism-steps", "查看两种模式的工作过程", full_modes + work)
    else:
        image = images.get(core_file) or next(iter(images.values()), None)
        target = images[source_file]["anchor"] if core_is_crop else image["anchor"] if image else ""
        if core_is_crop:
            displayed_crops[core_file] = target
        figure = '<div id="mechanism-figure">' + visual(image,target) + '</div>' if image else ""
        guide = '<div class="guide-grid"><div>' + (lead or '<p>本轮未单列技术导读。</p>') + work + scope_html + '</div>' + figure + '</div>'
    if panels:
        guide = '<div id="mechanism-figure">' + guide + '</div>'
    gallery = []
    for file, img in images.items():
        if file in displayed_crops and img["anchor"] not in displayed_crops.values():
            img["source_anchor"] = displayed_crops[file]
            continue
        caption = img["label"] + " · " + img["source"]
        gallery.append(f'<figure class="source-sheet" id="{img["anchor"]}" tabindex="-1">'
                       f'<a href="#{img["anchor"]}" data-photo="{img["anchor"]}"><img class="sheet" '
                       f'data-drawing-file="{e(file)}" src="{img["src"]}" alt="{e(caption)}"></a><figcaption>{e(caption)}</figcaption></figure>')
    body = '<div class="review-gallery">' + "".join(gallery) + '</div>'
    return guide, details("drawing-pages", f"原始附图页（{len(gallery)} 页）", body) if gallery else ""


def sidecar(folder, name, limit):
    if Path(name).name != name:
        return None
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.is_file() or path.stat().st_size > limit:
        return None
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None


def claim_texts(data, folder):
    texts = {}
    digest = data.get("source_sha256")
    if isinstance(digest, str) and re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        for name in ("原稿快照.json", "draft-extract.json"):
            raw = sidecar(folder, name, 16 * 1024 * 1024)
            if not raw:
                continue
            try:
                snapshot = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if not isinstance(snapshot, dict) or snapshot.get("source_sha256") != digest:
                continue
            if not isinstance(snapshot.get("claims"), list):
                continue
            for row in snapshot["claims"]:
                if isinstance(row, dict) and isinstance(row.get("text"), str) and isinstance(row.get("number"), int):
                    texts[f'权 {row["number"]}'] = row["text"]
            break
    for row in data.get("claim_index", []):
        if isinstance(row.get("text"), str) and row["text"].strip():
            texts[row["claim"]] = row["text"]
    return texts


def feature_record(data, folder):
    """Embed only the manifest-listed matrix for this source, as escaped Markdown tables."""
    digest = data.get("source_sha256") or ""
    for row in data.get("deliverables", []):
        name = row.get("file") or row["name"]
        if not name.lower().endswith(".md") or "特征矩阵" not in name:
            continue
        raw = sidecar(folder, name, 2 * 1024 * 1024)
        if not raw or not re.fullmatch(r"[a-fA-F0-9]{64}",digest) or digest not in raw:
            continue
        result, rows = [], []
        def flush():
            if rows:
                result.append('<div class="table-wrap">' + table(tuple(e(v) for v in rows[0]), [
                    (tuple(reading_text(v) for v in line),"") for line in rows[1:]], "") + '</div>')
                rows.clear()
        for line in raw.splitlines():
            line=line.strip()
            if line.startswith("|") and line.endswith("|"):
                cells=[v.strip() for v in line[1:-1].split("|")]
                if not all(re.fullmatch(r":?-{2,}:?",v) for v in cells):
                    rows.append(cells)
            else:
                flush()
                if line.startswith("#"):
                    result.append('<h4>'+e(line.lstrip("# "))+'</h4>')
                elif line:
                    result.append(paragraphs([line]))
        flush()
        return "".join(result)
    return ""

