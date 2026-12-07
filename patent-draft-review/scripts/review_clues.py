"""Build source-checking clues from a draft snapshot, separately from review data."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from unicodedata import normalize

from extract_draft import MAX_DEPTH, MAX_PATHS, PROJECTION, check_digest, normalized, references, source_location


FORMAT_VERSION = 1
CLAIM_COVERAGE_WARNINGS = {
    "claim_candidate_uncertain", "claim_number_unknown", "claim_number_duplicate",
    "claims_unavailable", "docx_non_body", "draft_empty", "heading_missing", "pdf_page_no_text",
}
REPLACED_WARNINGS = {"claim_path_unresolved", "legend_name_conflict"}
SENTENCE = re.compile(r"[^。！？；;\n]+[。！？；;]?")
VAGUE = re.compile(r"优选|最好|一般|通常|大致|基本上|相当|适当|(?:大)?约(?!束|定|款|期|会|谈|请|稿|合)")
ATTRIBUTE = re.compile(r"的(?P<attribute>[\u3400-\u9fffA-Za-z0-9]{1,22}?)(?=[，,。；;）)\s]|$)")
REFERENT = re.compile(
    r"所述\s*(?!的)(?P<term>[\u3400-\u9fffA-Za-z0-9_-]{1,24}?)"
    r"(?=$|[^\u3400-\u9fffA-Za-z0-9_-]|所述|的|与|和|及|包括|包含|设于|设置|设有|位于|"
    r"上设|下设|连接于|连接至|连接到|通过|用于|具有|固定于|朝向|抵接|"
    r"可拆卸|可移动|可转动|可滑动|能够|可以|为)"
)


class Sources:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.ids = {}
        self.records = {}

    def add(self, paragraph, quote):
        key = (paragraph, quote)
        if key not in self.ids:
            ident = f"S{len(self.ids) + 1}"
            self.ids[key] = ident
            self.records[ident] = {
                "paragraph": paragraph, "location": source_location(self.snapshot, paragraph), "quote": quote,
            }
        return self.ids[key]

    def claim(self, item):
        return [self.add(seg["paragraph"], seg["text"]) for seg in item["segments"]]


def reference_edges(snapshot):
    items = snapshot["claims"]
    counts = Counter(item["number"] for item in items)
    by_number = {item["number"]: item for item in items
                 if item["number"] is not None and counts[item["number"]] == 1}
    unreliable = {item["paragraph"] for item in snapshot["parse_warnings"]
                  if item["code"] == "docx_complex_content"}
    unreliable.update(row["paragraph"] for row in snapshot["paragraphs"] if row.get("auto_numbered"))
    edges = {
        number: tuple(target for (target,) in item["branches"])
        for number, item in by_number.items() if unreliable.isdisjoint(item["paragraphs"])
    }
    complete = bool(items) and [item["number"] for item in items] == list(range(1, len(items) + 1))
    complete = complete and not unreliable.intersection(
        paragraph for item in items for paragraph in item["paragraphs"]
    ) and not any(row["code"] in CLAIM_COVERAGE_WARNINGS for row in snapshot["parse_warnings"])
    return counts, by_number, edges, complete


def closed_chains(edges):
    """Report observed back edges with their actual closed route, even outside capped paths."""
    done = set()
    for start in sorted(edges):
        if start in done:
            continue
        chain, positions = [start], {start: 0}
        stack = [iter(edges[start])]
        while stack:
            target = next(stack[-1], None)
            if target is None:
                finished = chain.pop()
                positions.pop(finished)
                done.add(finished)
                stack.pop()
            elif target in positions:
                loop = chain[positions[target]:]
                first = loop.index(min(loop))
                loop = loop[first:] + loop[:first]
                yield [*loop, loop[0]]
            elif target in edges and target not in done:
                positions[target] = len(chain)
                chain.append(target)
                stack.append(iter(edges[target]))


def reference_clues(counts, by_number, edges, complete, sources):
    formal, limitations = defaultdict(list), defaultdict(list)
    findings = formal if complete else limitations
    for number in sorted(by_number):
        branches = edges.get(number, ())
        for target in branches:
            path = [number, target]
            if target not in edges:
                row = {"path": path, "sources": sources.claim(by_number[number])}
                if not counts[target] and complete:
                    formal["reference_missing", target].append(row)
                else:
                    limitations["reference_target_uncertain", target].append(row)
                continue
            forward = target > number
            multiple = len(branches) > 1 and len(edges[target]) > 1
            if forward or multiple:
                row = {"path": path, "sources": [*sources.claim(by_number[number]), *sources.claim(by_number[target])]}
                if forward:
                    findings["reference_forward", target].append(row)
                if multiple:
                    findings["multiple_depends_on_multiple", target].append(row)
    for path in closed_chains(edges):
        quotes = list(dict.fromkeys(ref for number in path[:-1] for ref in sources.claim(by_number[number])))
        findings["reference_cycle", None].append({"path": path, "sources": quotes})
    return formal, limitations


def claim_paths(by_number, edges, limits):
    """Reuse complete snapshot paths and recover partial paths over earlier claims."""
    paths, incomplete, alternative = {}, set(), set()
    for number, item in sorted(by_number.items()):
        branches = edges.get(number, ())
        if len(branches) > 1 or any(target in alternative for target in branches):
            alternative.add(number)
        if number not in edges or (not branches and item["claim_type"] != "independent"):
            incomplete.add(number)
            paths[number] = []
            continue
        if item["paths"] and not any(target in incomplete for target in branches):
            paths[number] = item["paths"]
            continue
        paths[number] = []
        for target in branches:
            prefix = [number, target]
            if target >= number or target not in edges:
                incomplete.add(number)
                limits["path_unchecked_edge", target].append({"prefix": prefix, "checked_paths": 0})
                continue
            if target in incomplete:
                incomplete.add(number)
            start = len(paths[number])
            skipped = {}
            for parent_path in paths[target]:
                if len(parent_path) >= MAX_DEPTH:
                    code = "path_depth_limit"
                elif len(paths[number]) >= MAX_PATHS:
                    code = "path_count_limit"
                else:
                    paths[number].append([number, *parent_path])
                    continue
                if code not in skipped:
                    skipped[code] = {"omitted_known_paths": 0, "first_omitted_path": [number, *parent_path]}
                skipped[code]["omitted_known_paths"] += 1
            checked = len(paths[number]) - start
            for code, entry in skipped.items():
                incomplete.add(number)
                limits[code, target].append({"prefix": prefix, "checked_paths": checked, **entry})
            if target in incomplete:
                limits["path_parent_incomplete", target].append({"prefix": prefix, "checked_paths": checked})
    return paths, incomplete, alternative


def has_text_match(text, term):
    if term[0].isascii():
        token = rf"(?<![a-z0-9_-]){re.escape(term)}(?![a-z0-9_-])"
    else:
        token = re.escape(term)
    return any(not text[max(0, match.start() - 12):match.start()].rstrip().endswith(("所述", "所述的"))
               for match in re.finditer(token, text))


def wording_clues(snapshot, by_number, paths, incomplete, sources):
    clues = defaultdict(list)
    searchable = {number: normalized(item["body"]).lower() for number, item in by_number.items()}
    for item in snapshot["claims"]:
        number = item["number"]
        check_paths = by_number.get(number) is item and item["direct_references"] and paths[number]
        vague, referents = defaultdict(dict), defaultdict(dict)
        preceding = ""
        for seg in item["segments"]:
            p = seg["paragraph"]
            joined = re.sub(r"(?<=[\u3400-\u9fff])\s*\n\s*(?=[\u3400-\u9fff])", "", seg["text"])
            for sentence in SENTENCE.finditer(joined):
                quote = sentence[0]
                for match in VAGUE.finditer(quote):
                    vague["约" if match[0] == "大约" else match[0]][p, quote] = None
                if check_paths:
                    for match in REFERENT.finditer(quote):
                        term = normalize("NFKC", match["term"]).lower()
                        before = normalized(preceding + quote[:match.start()]).lower()
                        if has_text_match(before, term):
                            continue
                        attribute = ATTRIBUTE.match(quote[match.end():])
                        referents[term][p, seg["text"]] = attribute["attribute"] if attribute else ""
                    preceding += quote + "\n"
        for term, quotes in vague.items():
            clues["claim_wording", term].append(
                {"claim": number, "scope": "claims", "sources": [sources.add(p, quote) for p, quote in quotes]})
        for term, quotes in referents.items():
            missing = [path for path in paths[number] if not any(
                has_text_match(searchable[parent], term) for parent in path[1:])]
            for (p, quote), attribute in quotes.items():
                if attribute and len(missing) < len(paths[number]):
                    clues["referent_scope_check", term].append({
                        "claim": number, "attribute": attribute,
                        "reason": f"「所述」可能修饰已引入的「{term}」，「{attribute}」可在本项首次限定。逐路径核对对象。",
                        "sources": [sources.add(p, quote)],
                    })
            if missing:
                clues["antecedent_text_unmatched", term].append({
                    "claim": number, "missing_paths": missing, "checked_paths": len(paths[number]),
                    "all_paths_checked": number not in incomplete,
                    "sources": [sources.add(p, quote) for p, quote in quotes],
                })

    names = defaultdict(list)
    for row in snapshot["figure_legend_candidates"]:
        names[row["mark"]].append(row)
    for mark, rows in names.items():
        if len(rows) < 2:
            continue
        for row in rows:
            refs = []
            for p in row["paragraphs"]:
                text = snapshot["paragraphs"][p - 1]["text"]
                matches = [part[0] for part in SENTENCE.finditer(text)
                           if row["name"] in normalized(part[0])
                           and re.search(rf"(?<!\d){mark}(?!\d)", normalized(part[0]))]
                refs.extend(sources.add(p, quote) for quote in (matches or [text]))
            clues["mark_names", mark].append({"name": row["name"], "sources": refs})
    return clues



CLAIM_LEAD = re.compile(r"^根据.{1,120}?所述[^，,。;；]+[，,][ \t]*(?:其中[，,])?")
INTRO_STYLE = re.compile(r"^(根据前述|根据权利要求)[^。；，,]{1,90}?所述")
CLAUSE = re.compile(r"[^，,。；;]+")
DUPLICATE_PHRASE = re.compile(r"([\u3400-\u9fff]{2,4})\1")
ABBREVIATION = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2,8})(?![A-Za-z0-9])")
ABBREVIATION_EXCLUDED = {"CN", "WO", "US", "EP", "JP", "PDF", "PCT"}
TERMS = (
    ("驱动电路", "驱动器电路", False),
    ("功率因数", "功率因子", True),
    ("低侧开关", "低压侧开关", True),
)
SUMMARY_IDS = re.compile(r"(?:本文|本发明|本申请)(?:所)?(?:公开|描述)的"
                         r"(?P<name>[\u3400-\u9fff]{2,10})(?P<ids>\d+(?:[、，,]\s*\d+){1,30})")
FIGURE_INTRO = re.compile(r"图\s*\d+[^。]{0,42}?实施例[^。]{0,22}?")


def limit_key(text):
    """Compare phrasing after removing connective filler, retaining technical terms."""
    text = re.sub(r"([\u3400-\u9fff]{2,8})中的相应一个\1", r"\1", text)
    text = text.replace("每一个", "每个")
    return re.sub(r"^\s*(?:其中|并且|以及|而且)\s*|所述|相应的|\s+", "", text)


def claim_limits(item):
    text = CLAIM_LEAD.sub("", normalized(item["body"]), count=1)
    return {limit_key(match[0]): match[0] for match in CLAUSE.finditer(text) if len(limit_key(match[0])) >= 12}


def alternative_limits(text):
    if text.count("或") != 1:
        return set()
    left, right = text.split("或")
    variants = set()
    for size in range(2, min(12, len(left)) + 1):
        first = left[-size:]
        if not left[:-size].endswith(("与", "为", "是", "于", "用", "有", "选")):
            continue
        for end in range(2, min(12, len(right)) + 1):
            second = right[:end]
            if first != second and first[-2:] == second[-2:]:
                variants.update((left + right[end:], left[:-size] + right))
    return variants


def scan_claim_structure(by_number, paths, clues, sources):
    clauses = {number: claim_limits(item) for number, item in by_number.items()}
    indexed = defaultdict(list)
    templates = defaultdict(list)
    for number, item in by_number.items():
        parents = tuple(sorted(set(item["direct_references"])))
        if not parents or not paths[number]:
            continue
        common = set.intersection(*(set(path[1:]) for path in paths[number]))
        for parent in sorted(common):
            for key in sorted(clauses[number].keys() & clauses[parent].keys()):
                clues["claim_redundant_limitation", clauses[number][key]].append({
                    "claim": number, "ancestor": parent,
                    "sources": [*sources.claim(item), *sources.claim(by_number[parent])],
                })
        if len(clauses[number]) == 1:
            indexed[parents, next(iter(clauses[number]))].append(number)
        if len(parents) > 1 and (match := INTRO_STYLE.match(normalized(item["body"]))):
            templates[re.sub(r"\d+", "N", match[0])].append(number)

    for number, item in by_number.items():
        parents = tuple(sorted(set(item["direct_references"])))
        if not parents or not paths[number] or len(clauses[number]) != 1:
            continue
        key = next(iter(clauses[number]))
        for variant in sorted(alternative_limits(key)):
            for sibling in indexed.get((parents, variant), ()):
                clues["claim_subsumed_by_sibling", None].append({
                    "claim": sibling, "covering_claim": number,
                    "reason": "同一引用组合下存在相近择一分支，仍需核对累计限定和法律范围。",
                    "sources": [*sources.claim(by_number[sibling]), *sources.claim(item)],
                })
    if len(templates) > 1:
        for style, numbers in templates.items():
            clues["citation_style_inconsistent", style].append({
                "claims": numbers, "sources": [ref for number in numbers for ref in sources.claim(by_number[number])],
            })


def scan_document_wording(paragraphs, clues, sources):
    visible = []
    for row in paragraphs:
        text = normalized(row["text"])
        text = re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", text)
        scope = row["section"]
        if (scope == "other" and ("(57)摘要" in text or text.startswith("摘要"))) or scope == "abstract":
            scope = "abstract"
        if scope in ("abstract", "claims", "description"):
            visible.append((row, text, scope))
    seen = set()
    for row, text, scope in visible:
        p, original = row["paragraph"], row["text"]
        for match in DUPLICATE_PHRASE.finditer(text):
            # Exclude deliberate repeated-character words, such as 反反复复.
            term = match[1]
            if len(set(term)) > 1:
                clues["duplicate_phrase", term * 2].append({"scope": scope, "sources": [sources.add(p, original)]})
        for match in ABBREVIATION.finditer(text):
            term = match[1]
            if term in ABBREVIATION_EXCLUDED or term in seen:
                continue
            seen.add(term)
            before, after = text[:match.start()], text[match.end():]
            if not (re.search(r"[\u3400-\u9fff]{2,}\s*\($", before) and after.startswith(")")
                    or re.match(r"\s*\([\u3400-\u9fff]{2,20}\)", after)):
                clues["abbr_without_chinese", term].append({"scope": scope, "sources": [sources.add(p, original)]})
        if scope == "description":
            for term in dict.fromkeys(match[0] for match in VAGUE.finditer(text)):
                clues["description_wording", term].append({"scope": scope, "sources": [sources.add(p, original)]})

    for standard, variant, known in TERMS:
        stable = [row for row, text, _ in visible if standard in text]
        drifting = [row for row, text, _ in visible if variant in text]
        if drifting and (stable or known):
            use = [*stable[:1], *drifting[:3]]
            clues["term_inconsistent", variant].append({
                "preferred": standard, "sources": list(dict.fromkeys(
                    sources.add(row["paragraph"], row["text"]) for row in use)),
            })

    descriptions = [(row, text) for row, text, scope in visible if scope == "description"]
    for row, text in descriptions:
        for group in SUMMARY_IDS.finditer(text):
            ids = set(re.findall(r"\d+", group["ids"]))
            label = group["name"]
            name = re.escape(label).replace("驱动电路", "驱动器?电路")
            pattern = re.compile(FIGURE_INTRO.pattern + name + r"\s*(\d+)")
            missing = {}
            for other, excerpt in descriptions:
                for number in pattern.findall(excerpt):
                    if number not in ids:
                        missing[number] = other
            if missing:
                clues["embodiment_list_gap", label].append({
                    "omitted": sorted(missing, key=int),
                    "reason": "对照前文实施例编号，先确认本句是否意在列全。",
                    "sources": [sources.add(row["paragraph"], row["text"]),
                                *(sources.add(other["paragraph"], other["text"]) for other in missing.values())],
                })


def group(records, key):
    return [{"code": code, **({key: label} if label is not None else {}), "affected": affected}
            for (code, label), affected in records.items()]


def build_clues(snapshot, snapshot_bytes):
    sources = Sources(snapshot)
    counts, by_number, edges, complete = reference_edges(snapshot)
    formal, limitations = reference_clues(counts, by_number, edges, complete, sources)
    paths, incomplete, _ = claim_paths(by_number, edges, limitations)
    for item in snapshot["claims"]:
        if item["direct_references"] and not item["branches"]:
            ranges = []
            references(item["body"], overlong_ranges=ranges)
            for bounds in ranges:
                limitations["reference_range_limit", None].append({
                    "claim": item["number"], "range": bounds, "sources": sources.claim(item),
                })
    # Keep the snapshot's original diagnostics for legacy readers; the sidecar
    # replaces the generic path and name warnings with the structured findings.
    for row in snapshot["parse_warnings"]:
        if row["code"] not in REPLACED_WARNINGS:
            p = row.get("paragraph")
            evidence = [sources.add(p, snapshot["paragraphs"][p - 1]["text"])] if p else []
            limitations[row["code"], None].append({"message": row["message"], "sources": evidence})
    wording = wording_clues(snapshot, by_number, paths, incomplete, sources)
    scan_claim_structure(by_number, paths, wording, sources)
    scan_document_wording(snapshot["paragraphs"], wording, sources)
    return {
        "clues_version": FORMAT_VERSION,
        "source_file": snapshot["source_file"],
        "source_sha256": snapshot["source_sha256"],
        "snapshot_sha256": sha256(snapshot_bytes).hexdigest(),
        "projection": snapshot["projection"],
        "path_limits": {"count": MAX_PATHS, "depth": MAX_DEPTH},
        "numbering_complete": complete,
        "formal_candidates": group(formal, "reference_target"),
        "limitations": group(limitations, "reference_target"),
        "wording_clues": group(wording, "term"),
        "sources": sources.records,
    }


def verify_pair(snapshot_path, clues_path):
    raw = snapshot_path.read_bytes()
    clues = json.loads(clues_path.read_text(encoding="utf-8-sig"))
    snapshot = json.loads(raw)
    if (not isinstance(clues, dict) or not isinstance(snapshot, dict)
            or snapshot.get("projection") != PROJECTION
            or clues.get("clues_version") != FORMAT_VERSION
            or clues.get("snapshot_sha256") != sha256(raw).hexdigest()
            or any(clues.get(key) != snapshot.get(key)
                   for key in ("source_sha256", "source_file", "projection"))):
        raise ValueError("线索与快照版本或指纹不匹配，请使用同一次提取的文件")
    check_digest(snapshot.get("source_sha256"), "snapshot.source_sha256")
    return clues


def main():
    parser = argparse.ArgumentParser(description="核对独立事实线索与原稿快照是否配对")
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("clues", type=Path)
    args = parser.parse_args()
    try:
        verify_pair(args.snapshot, args.clues)
    except (OSError, ValueError) as error:
        parser.exit(2, f"配对失败：{error}\n")
    print("线索与原稿快照指纹一致。")


if __name__ == "__main__":
    main()
