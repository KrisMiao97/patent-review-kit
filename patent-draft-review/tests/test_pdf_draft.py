"""Exercise the PDF CLI, physical pages and optional backends."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from draft_quotes import DraftIndex, locations
from extract_draft import extract, load_snapshot, source_location
from pdf_draft import BACKENDS, describe_page, page_lines, read_pdf


def make_pdf(pages):
    """Build a small text PDF using one standard font and no external fixtures."""
    kids = " ".join(f"{4 + 2 * index} 0 R" for index in range(len(pages)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for index, lines in enumerate(pages):
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents {5 + 2 * index} 0 R"
                        " /Resources << /Font << /F1 3 0 R >> >> >>").encode())
        text = "BT /F1 12 Tf 20 270 Td 16 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
        content = (text + "\n").encode()
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream")
    document = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, data in enumerate(objects, 1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode() + data + b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode())
    document.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(document)


class PDFDraftTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.pdf = self.folder / "draft.pdf"
        self.pdf.write_bytes(make_pdf([
            ["Claims", "1. A housing with a sliding cover"],
            ["Claims", "mounted on two spaced guides.", "2. The housing according to claim 1 with a seal."],
            ["Description", "[0001] The cover closes the opening."],
            ["Fig. 1"],
            [],
        ]))
        self.snapshot = self.folder / "snapshot.json"

    def command(self, *args, stdlib_only=False):
        options = ["-S"] if stdlib_only else []
        return subprocess.run([sys.executable, *options, "-X", "utf8", "-B",
                               str(ROOT / "scripts/extract_draft.py"), str(self.pdf),
                               "--snapshot", str(self.snapshot), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")

    @unittest.skipUnless(any(importlib.util.find_spec(name) for name in BACKENDS), "PDF text library is unavailable")
    def test_physical_pages_claim_continuation_and_quote_location(self):
        prefill = self.folder / "prefill.json"
        result = self.command("--prefill", prefill)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = load_snapshot(self.snapshot)
        self.assertEqual([row["page"] for row in data["pdf_pages"]], [1, 2, 3, 4, 5])
        self.assertEqual(data["pdf_pages"][3]["figures"], ["Fig. 1"])
        self.assertIn("PDF 第 5 页", result.stdout)
        claims = data["claims"]
        self.assertEqual([row["number"] for row in claims], [1, 2])
        self.assertIn("two spaced guides", claims[0]["text"])
        self.assertEqual(claims[1]["paths"], [[2, 1]])
        labelled = next(row for row in data["paragraphs"] if row.get("label") == "0001")
        self.assertIn("PDF 第 3 页", source_location(data, labelled["paragraph"]))
        review = json.loads(prefill.read_bytes())
        self.assertIn("PDF 第 1 页", review["claim_index"][0]["summary"])
        index = DraftIndex(data)
        self.assertIsNone(index.diagnose("The cover closes", locations("PDF 第 3 页 [0001]")))
        self.assertIn("定位不符", index.diagnose("The cover closes", locations("PDF 第 2 页 [0001]")))
        self.assertIsNone(index.diagnose("cover mounted", locations("权1，PDF 第 1–2 页")))
        review["issues"][0]["originals"][0].update(location="PDF 第 2 页 [0001]", quote="The cover closes")
        prefill.write_text(json.dumps(review), encoding="utf-8")
        check = subprocess.run([sys.executable, "-X", "utf8", "-B", str(ROOT / "scripts/schema_helper.py"),
                                "validate", str(prefill), "--source", str(self.pdf)],
                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(check.returncode, 2)
        self.assertIn("issues[1].originals[1].quote", check.stderr)
        self.assertIn("实际命中：PDF 第 3 页", check.stderr)

    def test_missing_backends_fail_cleanly_without_installing(self):
        with patch("pdf_draft.import_module", side_effect=ModuleNotFoundError()):
            with self.assertRaisesRegex(ValueError, "宿主 PDF 解析或 OCR"):
                extract(self.pdf)
        result = self.command(stdlib_only=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("PyMuPDF", result.stderr)
        self.assertIn("宿主 PDF 解析", result.stderr)
        self.assertFalse(self.snapshot.exists())

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "pypdf is unavailable")
    def test_fallback_after_broken_import(self):
        module = importlib.import_module("pypdf")
        with patch("pdf_draft.import_module", side_effect=[ImportError("broken"), AttributeError(), OSError(), module]):
            backend = read_pdf(self.pdf.read_bytes())
        self.assertEqual(backend.name, "pypdf")
        self.assertIn("spaced guides", backend.pages[1])
        with self.assertRaisesRegex(ValueError, "只提取文字"):
            backend.render(self.pdf.read_bytes(), [4])

    @unittest.skipUnless(any(importlib.util.find_spec(name) for name in BACKENDS), "PDF text library is unavailable")
    def test_drawing_page_export_or_explicit_fallback(self):
        figures = self.folder / "figures"
        bad = self.command("--figures-dir", figures, "--figure-pages", 6)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("1–5", bad.stderr)
        self.assertFalse(self.snapshot.exists())
        result = self.command("--figures-dir", figures)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = load_snapshot(self.snapshot)
        drawing = data["pdf_pages"][3]
        if any(row["code"] == "pdf_drawing_export_unavailable" for row in data["parse_warnings"]):
            self.assertIn("从宿主 PDF 查看器逐图核读", result.stdout)
            self.assertFalse(figures.exists())
        else:
            image = figures / "page-004.png"
            self.assertEqual(Path(drawing["image_file"]), image)
            self.assertTrue(image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(list(figures.iterdir()), [image])

    def test_chinese_publication_heading_and_figure_caption(self):
        raw = "CN 123456789 A\n说 明 书 附 图 1/1 页\n图 １\n图 2\n7"
        lines = page_lines(raw, 7)
        self.assertEqual(lines, ["说 明 书 附 图", "图 １", "图 2"])
        self.assertEqual(describe_page(7, lines),
                         {"page": 7, "figures": ["图1", "图2"], "drawing_hint": True})

    def test_chinese_pdf_footer_order_and_standalone_printed_labels(self):
        class ExtractedPDF:
            pages = [
                "摘要\n本申请涉及一种壳体。",
                "1.一种壳体，包括盖板。\n2.根据权利要求1所述的壳体，设有锁扣。\n"
                "权　利　要　求　书\n1/1 页\n2\nCN 123456789 A\n2\n",
                "技术领域\n[0001]\n涉及一种壳体。\n[0002]\n\n1、盖板位于顶部。\n"
                "[0003]\n[0004]锁扣位于侧部。\n说　明　书\n1/1 页\n3\nCN 123456789 A\n3",
            ]

        with patch("pdf_draft.read_pdf", return_value=ExtractedPDF()):
            snapshot = extract(self.pdf)
        self.assertEqual([claim["number"] for claim in snapshot["claims"]], [1, 2])
        self.assertEqual(snapshot["claims"][1]["paths"], [[2, 1]])
        self.assertTrue(all("CN 123456789 A" not in row["text"] for row in snapshot["paragraphs"]))
        index = DraftIndex(snapshot)
        self.assertIsNone(index.diagnose("设有锁扣", locations("权2，PDF 第 2 页")))
        self.assertIsNone(index.diagnose("1、盖板位于顶部", locations("PDF 第 3 页 [0002]")))
        self.assertIn("定位不符", index.diagnose("1、盖板位于顶部", locations("PDF 第 3 页 [0003]")))
        self.assertIn("定位不符", index.diagnose("1、盖板位于顶部", locations("PDF 第 2 页 [0002]")))
