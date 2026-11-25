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
CN_PAGE_HEADER = re.compile(r"^(?:CN\s*\d+\s*[A-Z]\d?\s*)?("
                            r"权\s*利\s*要\s*求\s*书|说\s*明\s*书(?:\s*附\s*图)?)"
                            r"\s*\d+\s*/\s*\d+\s*页?$", re.I)
CN_FOLIO = re.compile(r"^\s*\d+\s*$")
CN_PUBLICATION = re.compile(r"^CN\s*\d+\s*[A-Z]\d?$", re.I)


def page_lines(text, page):
    lines = text.splitlines()
    for index in range(min(5, len(lines))):
        match = CN_PAGE_HEADER.fullmatch(normalize("NFKC", lines[index]).strip())
        if match:
            lines[index] = match[1]
            if index and CN_PUBLICATION.fullmatch(lines[index - 1].strip()):
                lines.pop(index - 1)
            if lines and CN_FOLIO.fullmatch(lines[-1]) and lines[-1].strip() == str(page):
                lines.pop()
            break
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
