"""Literal quotation and source-location checks shared by validation and revision review."""

from collections import defaultdict
from dataclasses import dataclass
import re
from unicodedata import normalize

from extract_draft import check_digest, normalized


CLAIM_LOCATION = re.compile(r"(?:(?<![A-Za-z])claims?\s*|权利要求(?:项)?\s*|权项\s*|权\s*)([0-9]+)", re.I)
PARA_LOCATION = re.compile(r"(?:第\s*([0-9]+)\s*段|(?<![A-Za-z])para(?:graph)?\.?\s+([0-9]+))", re.I)
PAGE_RANGE = r"([0-9]{1,8})(?:\s*[-–—至]\s*([0-9]{1,8}))?(?![0-9])"
PAGE_LOCATION = re.compile(rf"(?:第\s*{PAGE_RANGE}\s*页|\b(?:PDF\s*|pages?\s+){PAGE_RANGE})", re.I)
P_LOCATION = re.compile(
    r"(?<![A-Za-z0-9_])p\s*([0-9]+)(?![A-Za-z0-9_])"
    r"(?:\s*[-–—]\s*(?:p\s*)?([0-9]+)(?![A-Za-z0-9_])"
    r"|(?!\s*[-–—]\s*(?:p\s*)?[0-9]))", re.I
)
MAX_PARAGRAPH_SPAN = 500
CJK = r"\u3007\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af"
CJK_PUNCTUATION = r"\u3001\u3002\u3008-\u301f\u2018-\u201d,.;:!?\(\)\[\]"
CJK_SIDE = CJK + CJK_PUNCTUATION + "，．；：！？（）［］｛｝"
CJK_SPACE = re.compile(rf"(?<=[{CJK_SIDE}]) (?=[{CJK_SIDE}A-Za-z0-9])|(?<=[A-Za-z0-9]) (?=[{CJK_SIDE}])")
UNIT_SPACE = re.compile(r"(?<=\d) (?=(?:pF|nF|uF|μF|mF|kHz|MHz|GHz|Hz|mm|cm|nm|kg|mA|kV|mV|MPa|Pa)(?![A-Za-z0-9_]))")
# Preserve punctuation width in primary matching. The second pass translates
# only equivalent width forms, without deleting or replacing a delimiter.
WIDTH_PUNCTUATION = "，．；：！？（）［］｛｝"
WIDTH_FORM = str.maketrans({char: normalize("NFKC", char) for char in WIDTH_PUNCTUATION})
WIDTH_SPLIT = re.compile(f"([{WIDTH_PUNCTUATION}])")
LABEL_LOCATION = re.compile(r"\[([0-9]{1,8})\]")
EXTERNAL = re.compile(r"^(?:外部(?:对比)?文献|对比(?:文献|文件)|现有技术文献|prior[- ]art(?: document)?)(?=[\s0-9:：\[（(]|$)", re.I)
PLACEHOLDER = re.compile(
    r"(?:旧记录未附逐字原文(?:[,，]\s*待补核)?|(?:原稿|原文|材料|本段)?(?:未取得|缺失|未提供)"
    r"|原文摘录待核|无可核引文)\s*[。.]?")


def objects(value):
    """Enumerate object rows with their original 1-based validation indices."""
    if isinstance(value, list):
        yield from ((index, row) for index, row in enumerate(value, 1) if isinstance(row, dict))


def as_text(value):
    return value if isinstance(value, str) else ""


@dataclass(frozen=True)
class Location:
    paragraphs: tuple = ()
    labels: tuple = ()
    claims: tuple = ()
    paragraph_errors: tuple = ()
    pages: tuple = ()
    page_errors: tuple = ()

    @property
    def explicit(self):
        return bool(self.paragraphs or self.labels or self.claims or self.paragraph_errors)


def locations(value):
    text = normalized(as_text(value))
    paragraphs = [int(m[1] or m[2]) for m in PARA_LOCATION.finditer(text)]
    invalid = []
    for match in P_LOCATION.finditer(text):
        start, end = match[1], match[2] or match[1]
        if len(start) > 8 or len(end) > 8 or not (0 < int(start) <= int(end) < int(start) + MAX_PARAGRAPH_SPAN):
            invalid.append(match[0].strip())
        else:
            paragraphs.extend(range(int(start), int(end) + 1))
    pages, page_errors = [], []
    for match in PAGE_LOCATION.finditer(text):
        start = int(match[1] or match[3])
        end = int(match[2] or match[4] or start)
        if 0 < start <= end < start + MAX_PARAGRAPH_SPAN:
            pages.extend(range(start, end + 1))
        else:
            page_errors.append(match[0])
    return Location(tuple(dict.fromkeys(paragraphs)),
                    tuple(dict.fromkeys(LABEL_LOCATION.findall(text))),
                    tuple(dict.fromkeys(int(m[1]) for m in CLAIM_LOCATION.finditer(text))),
                    tuple(dict.fromkeys(invalid)),
                    tuple(dict.fromkeys(pages)), tuple(dict.fromkeys(page_errors)))


def quote_normalized(text):
    raw = "".join(part if part in WIDTH_PUNCTUATION else normalize("NFKC", part)
                  for part in WIDTH_SPLIT.split(text))
    return UNIT_SPACE.sub("", CJK_SPACE.sub("", " ".join(raw.split())))


def contiguous_excerpt(quote, source):
    if quote not in source:
        return False
    word = r"[A-Za-z0-9_]"
    before = rf"(?<!{word})" if re.match(word, quote[0]) else ""
    after = rf"(?!{word})" if re.match(word, quote[-1]) else ""
    return re.search(before + re.escape(quote) + after, source) is not None


def base_issue_locations(issue):
    yield as_text(issue.get("location"))
    for _, row in objects(issue.get("originals")):
        if not is_external(row):
            yield as_text(row.get("location"))


def is_external(row):
    return (row.get("external") is True or row.get("source_scope") in ("external", "prior_art")
            or row.get("kind") == "external" or bool(EXTERNAL.match(normalized(as_text(row.get("location"))))))


def skip_reason(row):
    if is_external(row):
        return "明确标记为外部对比文献"
    text = normalized(as_text(row.get("quote")))
    if row.get("quote_status") in ("unavailable", "placeholder") or PLACEHOLDER.fullmatch(text):
        return "原文未取得或待补摘录"
    return None


@dataclass(frozen=True)
class Quote:
    path: str
    group: str
    text: str
    location: Location
    skipped: str | None = None


def evidence_location(row):
    place = locations(row.get("location"))
    claim = normalized(as_text(row.get("claim")))
    numbers = (int(claim),) if re.fullmatch(r"[0-9]{1,6}", claim) else locations(claim).claims
    return Location(place.paragraphs, place.labels, numbers or place.claims, place.paragraph_errors,
                    place.pages, place.page_errors)


def review_quotes(review):
    if not isinstance(review, dict):
        return
    for index, issue in objects(review.get("issues")):
        for position, row in objects(issue.get("originals")):
            yield Quote(f"issues[{index}].originals[{position}].quote", "issues", as_text(row.get("quote")),
                        locations(row.get("location")), skip_reason(row))
    for index, row in objects(review.get("evidence")):
        yield Quote(f"evidence[{index}].quote", "evidence", as_text(row.get("quote")),
                    evidence_location(row), skip_reason(row))
    for index, amendment in objects(review.get("amendment_options")):
        for position, row in objects(amendment.get("sources")):
            if row.get("kind") in ("description", "claim"):
                yield Quote(f"amendment_options[{index}].sources[{position}].quote", "amendment_options",
                            as_text(row.get("quote")), locations(row.get("location")), skip_reason(row))


class DraftIndex:
    def __init__(self, snapshot):
        self.text = {}
        self.label_by_paragraph = {}
        self.labels = defaultdict(list)
        self.claims = defaultdict(list)
        self.pages = {}
        self.page_count = len(snapshot.get("pdf_pages", ()))
        for row in snapshot["paragraphs"]:
            number = row["paragraph"]
            self.text[number] = quote_normalized(row["text"])
            if "page" in row:
                self.pages[number] = row["page"]
            if "label" in row:
                self.labels[row["label"]].append(number)
                self.label_by_paragraph[number] = row["label"]
        for row in snapshot["claims"]:
            if row["number"] is not None:
                fragments = tuple((part["paragraph"], part["text"]) for part in row["segments"])
                self.claims[row["number"]].append((fragments, quote_normalized(row["text"])))

    def paragraph_numbers(self, place):
        numbers = set(place.paragraphs)
        labelled = {number for label in place.labels for number in self.labels.get(label, ())}
        if place.paragraphs and place.labels:
            return numbers & labelled
        if place.labels:
            return labelled
        return numbers

    def describe(self, numbers, claim_numbers=()):
        known = sorted(set(numbers))
        parts = [f"权 {number}" for number in sorted(set(claim_numbers))]
        for number in known:
            page = f"PDF 第 {self.pages[number]} 页 · " if number in self.pages else ""
            label = f" [{self.label_by_paragraph[number]}]" if number in self.label_by_paragraph else ""
            parts.append(f"{page}第{number}段{label}")
        return "、".join(parts)

    def _locate_in_claims(self, quote, claim_numbers, allowed=None, fold=lambda text: text):
        matches = []
        for number in claim_numbers:
            for segments, whole in self.claims.get(number, ()):
                if allowed is None or all(p in allowed for p, _ in segments):
                    if contiguous_excerpt(quote, fold(whole)):
                        matches.append((number, tuple(p for p, _ in segments)))
                else:
                    # A range can cover only part of a claim. Keep consecutive
                    # segments together and never join over an excluded segment.
                    group = []
                    for paragraph, part in (*segments, (None, "")):
                        if paragraph in allowed:
                            group.append((paragraph, part))
                        elif group:
                            if contiguous_excerpt(quote, fold(quote_normalized("\n".join(item[1] for item in group)))):
                                matches.append((number, tuple(item[0] for item in group)))
                            group = []
        return matches

    def diagnose(self, quote, place, *, warnings=None):
        """Allow equivalent punctuation only after an exact, scoped match fails."""
        text = quote_normalized(quote)
        problem = self._diagnose(text, place)
        if problem and problem.startswith("原稿未连续命中"):
            fallback = self._diagnose(text.translate(WIDTH_FORM), place,
                                      lambda value: value.translate(WIDTH_FORM))
            if fallback is None:
                if warnings is not None:
                    warnings.append("仅全半角标点二级匹配通过，请回查原件标点")
                return None
        return problem

    def _diagnose(self, text, place, fold=lambda value: value):
        if place.paragraph_errors:
            spans = "、".join(place.paragraph_errors)
            return f"物理段号或范围无效（{spans}），每个范围最多 {MAX_PARAGRAPH_SPAN} 段"
        if not text:
            return "摘录为空，无法逐字校验"
        page_scope = bool(self.page_count and place.pages)
        if self.page_count and place.page_errors:
            return "PDF 物理页码或范围无效（" + "、".join(place.page_errors) + "）"
        if page_scope and any(not 1 <= page <= self.page_count for page in place.pages):
            return f"PDF 物理页码越界，须在 1–{self.page_count} 页内"
        has_paragraph_scope = bool(place.paragraphs or place.labels)
        numbers = self.paragraph_numbers(place) if has_paragraph_scope else set()
        if page_scope:
            numbers = {number for number, page in self.pages.items()
                       if page in place.pages and (not has_paragraph_scope or number in numbers)}
            has_paragraph_scope = True
        if place.claims:
            scope = self._locate_in_claims(text, place.claims, numbers if has_paragraph_scope else None, fold=fold)
            if len(scope) == 1:
                return None
            if len(scope) > 1:
                return "指定权项存在多处连续命中，定位待核（" + self.describe(
                    (p for _, spans in scope for p in spans), (n for n, _ in scope)) + "）"
        elif has_paragraph_scope:
            hits = [number for number in sorted(numbers) if contiguous_excerpt(text, fold(self.text.get(number, "")))]
            if len(hits) == 1:
                return None
            if len(hits) > 1:
                scope = "指定位置" if page_scope else "指定段号"
                return scope + "存在多处连续命中，定位待核（" + self.describe(hits) + "）"
            scoped_claims = self._locate_in_claims(text, self.claims, numbers, fold=fold)
            if len(scoped_claims) == 1:
                return None
            if len(scoped_claims) > 1:
                return "指定段号内多条权项命中，定位待核（" + self.describe(
                    (p for _, spans in scoped_claims for p in spans), (n for n, _ in scoped_claims)) + "）"
        paragraphs = [number for number, content in self.text.items() if contiguous_excerpt(text, fold(content))]
        claim_hits = self._locate_in_claims(text, self.claims, fold=fold)
        if not paragraphs and not claim_hits:
            return "原稿未连续命中，摘录疑似改字、漏字或来自不同版本"
        for _, group in claim_hits:
            if not any(number in paragraphs for number in group):
                paragraphs.extend(group)
        actual = self.describe(paragraphs, (number for number, _ in claim_hits))
        if place.explicit or page_scope:
            return f"原文存在但定位不符（疑似位置标错），实际命中：{actual}"
        duplicate_claims = len(claim_hits) > 1
        if duplicate_claims or (len(paragraphs) > 1 and not (len(claim_hits) == 1
                and set(paragraphs) == set(claim_hits[0][1]))):
            return f"原文有多处连续命中，需补明确位置：{actual}"
        return None


def check_review_quotes(review, snapshot, sections=None, *, warnings=None):
    diagnostics, skipped = [], []
    if not isinstance(review, dict):
        return diagnostics, skipped
    if "source_sha256" in review:
        try:
            expected = check_digest(review["source_sha256"])
            if expected != check_digest(snapshot["source_sha256"]):
                diagnostics.append("source_sha256：审稿记录所绑定的原稿指纹与本次来源不一致")
        except ValueError as error:
            diagnostics.append(str(error))
    index = DraftIndex(snapshot)
    for row in review_quotes(review):
        if sections and row.group not in sections:
            continue
        if row.skipped:
            skipped.append(f"{row.path}：{row.skipped}")
            continue
        notices = []
        problem = index.diagnose(row.text, row.location, warnings=notices)
        if warnings is not None:
            warnings.extend(f"{row.path}：{notice}" for notice in notices)
        if problem:
            diagnostics.append(f"{row.path}：{problem}")
    return diagnostics, skipped
