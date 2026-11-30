"""Read patent PDF pages with an available host PDF library."""

from dataclasses import dataclass
from importlib import import_module
from io import BytesIO
import re
from unicodedata import normalize


BACKENDS = ("pymupdf", "fitz", "pdfplumber", "pypdf")
DRAWING_CAPTION = re.compile(r"^(?:图\s*|fig(?:ure)?\.?\s*)(\d+[a-z]?(?:[-‐]\d+[a-z]?)?)\s*$", re.I)
DRAWING_HEADER = re.compile(r"^(?:CN\s*\d+\s*[A-Z]\d?\s*)?(?:说\s*明\s*书\s*)?附\s*图"
                            r"(?:\s*\d+\s*/\s*\d+\s*页?)?$", re.I)
CN_PUBLICATION = r"CN\s*\d+\s*[A-Z]\d?"
CN_SECTION = r"权\s*利\s*要\s*求\s*书|说\s*明\s*书(?:\s*附\s*图)?"
FRACTION = r"\d+\s*/\s*\d+\s*页?"
CN_PAGE_HEADER = re.compile(rf"(?:{CN_PUBLICATION}\s*)?({CN_SECTION})\s*{FRACTION}", re.I)
CN_PAGE_COUNT = re.compile(rf"(?:{CN_PUBLICATION}\s*)?{FRACTION}", re.I)
PRINTED_LABEL = re.compile(r"\[\d{1,8}\]")


def cn_page_order(lines, page):
    """Move a CN page header out of the text stream when a page counter confirms it."""
    trimmed = [normalize("NFKC", line).strip() for line in lines]
    occupied = [i for i, line in enumerate(trimmed) if line]
    margin = dict.fromkeys(occupied[:5] + occupied[-8:])
    positions = {index: pos for pos, index in enumerate(occupied)}

    def running_metadata(index):
        return trimmed[index] == str(page) or re.fullmatch(CN_PUBLICATION, trimmed[index], re.I)

    for index in margin:
        match = CN_PAGE_HEADER.fullmatch(trimmed[index])
        section = match[1] if match else trimmed[index]
        start = end = index
        if not match:
            if not re.fullmatch(CN_SECTION, section):
                continue
            pos = positions[index] + 1
            if pos == len(occupied) or not CN_PAGE_COUNT.fullmatch(trimmed[occupied[pos]]):
                continue
            end = occupied[pos]
        while start and (not trimmed[start - 1] or running_metadata(start - 1)):
            start -= 1
        while end + 1 < len(lines) and (not trimmed[end + 1] or running_metadata(end + 1)):
            end += 1
        if trimmed and trimmed[-1] == str(page) and end < len(lines) - 1:
            lines = lines[:-1]
        return [section, *lines[:start], *lines[end + 1:]]
    return lines


def page_lines(text, page):
    lines = []
    for line in cn_page_order(text.splitlines(), page):
        if lines and PRINTED_LABEL.fullmatch(normalize("NFKC", lines[-1]).strip()):
            next_text = normalize("NFKC", line).strip()
            if not next_text:
                continue
            if (not PRINTED_LABEL.match(next_text) and not re.fullmatch(CN_SECTION, next_text)
                    and not DRAWING_CAPTION.fullmatch(next_text)):
                lines[-1] += " " + line.lstrip()
                continue
        lines.append(line)
    return lines


def describe_page(number, lines):
    figures = []
    drawings = False
    for line in lines:
        text = normalize("NFKC", line).strip()
        match = DRAWING_CAPTION.fullmatch(text)
        if match:
            prefix = "图" if text.startswith("图") else "Fig. "
            figures.append(prefix + match[1])
        drawings |= bool(DRAWING_HEADER.fullmatch(text))
    return {"page": number, "figures": list(dict.fromkeys(figures)), "drawing_hint": drawings or bool(figures)}


@dataclass
class PDFDraft:
    module: object
    name: str
    pages: list

    def render(self, raw, pages):
        if self.name in ("pymupdf", "fitz"):
            with self.module.open(stream=raw, filetype="pdf") as document:
                return {number: document[number - 1].get_pixmap(dpi=150, alpha=False).tobytes("png")
                        for number in pages}
        if self.name == "pdfplumber":
            with self.module.open(BytesIO(raw)) as document:
                output = {}
                for number in pages:
                    with BytesIO() as buffer:
                        document.pages[number - 1].to_image(resolution=150).original.save(buffer, format="PNG")
                        output[number] = buffer.getvalue()
                return output
        raise ValueError("当前 pypdf 后端只提取文字，请用宿主 PDF 查看器导出附图页")


def read_pages(module, name, raw):
    if name in ("pymupdf", "fitz"):
        with module.open(stream=raw, filetype="pdf") as document:
            if document.needs_pass:
                raise ValueError("PDF 需要密码，请提供已解密副本")
            return [page.get_text() for page in document]
    if name == "pdfplumber":
        with module.open(BytesIO(raw)) as document:
            return [page.extract_text() or "" for page in document.pages]
    return [page.extract_text() or "" for page in module.PdfReader(BytesIO(raw)).pages]


def read_pdf(raw):
    blank = None
    errors = []
    for name in BACKENDS:
        try:
            module = import_module(name)
            # A separate package named fitz also exists. It is not PyMuPDF.
            if name in ("pymupdf", "fitz") and not hasattr(module, "open"):
                continue
        except Exception as error:
            if not isinstance(error, ModuleNotFoundError) or error.name != name:
                errors.append(f"{name} 载入失败（{type(error).__name__}）")
            continue
        try:
            pages = read_pages(module, name, raw)
            if not pages:
                raise ValueError("PDF 没有页面")
        except Exception as error:
            errors.append(f"{name}：{error}")
            continue
        result = PDFDraft(module, name, pages)
        if any(page.strip() for page in pages):
            return result
        if blank is None:
            blank = result
    if blank is not None:
        return blank
    detail = "；".join(errors) or "未检测到可用的 PyMuPDF（pymupdf/fitz）、pdfplumber 或 pypdf"
    raise ValueError(f"无法提取 PDF：{detail}。可复用宿主 PDF 解析或 OCR 能力，"
                     "按 PDF 页码保留原文、段号和图号；如导出为 TXT/Markdown，须回到原 PDF 核对。")
