"""Generate the demo's sample documents, so the repo ships no binaries.

    python examples/make_sample.py

writes four files that between them exercise every `pdf2md` routing path:

    invoice.png            one page as pixels          (image modes)
    invoice.pdf            2 pages, real text layer     → all native, no GPU
    invoice-scanned.pdf    the same 2 pages as images   → all OCR
    invoice-mixed.pdf      page 1 text, page 2 scanned  → one of each, in one pass

The text-layer PDF is written by hand below rather than with a PDF library: it keeps the
example dependency-free, and the writer is short enough to read in one sitting.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
PNG = HERE / "invoice.png"
TEXT_PDF = HERE / "invoice.pdf"
SCANNED_PDF = HERE / "invoice-scanned.pdf"
MIXED_PDF = HERE / "invoice-mixed.pdf"

W, H = 1000, 1300  # PNG size
SCAN_DPI = 150  # what a mediocre office scanner would give you


# ---------------------------------------------------------------- PNG (image modes)


def _font(size: int, bold: bool = False):
    names = ["DejaVuSans-Bold.ttf", "Arial Bold.ttf"] if bold else ["DejaVuSans.ttf", "Arial.ttf"]
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_png() -> None:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    h1, h2, body, small = _font(46, True), _font(26, True), _font(24), _font(20)

    d.text((60, 55), "ACME Corp.", font=h1, fill=(17, 24, 39))
    d.text((60, 115), "123 Market Street · Springfield", font=small, fill=(107, 114, 128))
    d.text((760, 60), "INVOICE", font=h1, fill=(37, 99, 235))
    d.text((760, 120), "No. INV-2026-0042", font=small, fill=(107, 114, 128))
    d.text((760, 148), "Date: 2026-07-08", font=small, fill=(107, 114, 128))

    d.line((60, 200, W - 60, 200), fill=(209, 213, 219), width=2)
    d.text((60, 225), "Bill To:", font=h2, fill=(17, 24, 39))
    d.text((60, 262), "Globex LLC\n456 Enterprise Ave\nSpringfield, IL", font=body, fill=(55, 65, 81))

    top = 380
    cols = [(60, "Item"), (560, "Qty"), (680, "Unit"), (840, "Amount")]
    d.rectangle((60, top, W - 60, top + 44), fill=(37, 99, 235))
    for x, label in cols:
        d.text((x + 8, top + 10), label, font=h2, fill="white")

    rows = [
        ("Widget Pro License", "3", "$120.00", "$360.00"),
        ("Onboarding & Setup", "1", "$250.00", "$250.00"),
        ("Priority Support (yr)", "1", "$180.00", "$180.00"),
    ]
    y = top + 44
    for i, (item, qty, unit, amt) in enumerate(rows):
        if i % 2:
            d.rectangle((60, y, W - 60, y + 46), fill=(243, 244, 246))
        d.text((68, y + 10), item, font=body, fill=(31, 41, 55))
        d.text((568, y + 10), qty, font=body, fill=(31, 41, 55))
        d.text((688, y + 10), unit, font=body, fill=(31, 41, 55))
        d.text((848, y + 10), amt, font=body, fill=(31, 41, 55))
        y += 46

    d.line((60, y + 10, W - 60, y + 10), fill=(209, 213, 219), width=2)
    d.text((680, y + 30), "Subtotal", font=body, fill=(55, 65, 81))
    d.text((848, y + 30), "$790.00", font=body, fill=(31, 41, 55))
    d.text((680, y + 64), "Tax (8%)", font=body, fill=(55, 65, 81))
    d.text((848, y + 64), "$63.20", font=body, fill=(31, 41, 55))
    d.text((680, y + 104), "Total Due", font=h2, fill=(17, 24, 39))
    d.text((848, y + 104), "$853.20", font=h2, fill=(37, 99, 235))

    d.text((60, H - 90), "Thank you for your business!", font=small, fill=(107, 114, 128))
    img.save(PNG)


# ------------------------------------------------- minimal text-layer PDF writer

PT_W, PT_H = 612, 792  # US Letter in PDF points (72 per inch)


def _escape(s: str) -> str:
    return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _text_pdf(pages: list[list[tuple[float, float, int, bool, str]]]) -> bytes:
    """Build a PDF whose pages carry real, selectable text.

    Each page is a list of `(x, y_from_top, font_size, bold, text)` runs. PDF y grows
    upward from the bottom-left, so we flip y here to keep the layout code readable.
    Only what a text layer needs: two Type1 base-14 fonts (no font file to embed), one
    content stream per page, and a classic xref table.
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # PDF object numbers are 1-based

    font_regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    pages_id = len(objects) + 1  # /Pages must be referenced by each page; reserve its slot
    objects.append(b"")

    kids: list[int] = []
    for runs in pages:
        # BT/ET = text object; Tf = font+size; Tm = placement matrix; Tj = show string.
        ops = "\n".join(
            f"BT /{'F2' if bold else 'F1'} {size} Tf 1 0 0 1 {x:.2f} {PT_H - y:.2f} Tm "
            f"({_escape(text)}) Tj ET"
            for x, y, size, bold, text in runs
        )
        stream = ops.encode("latin-1", "replace")
        content_id = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        kids.append(
            add(
                (
                    f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PT_W} {PT_H}] "
                    f"/Resources << /Font << /F1 {font_regular} 0 R /F2 {font_bold} 0 R >> >> "
                    f"/Contents {content_id} 0 R >>"
                ).encode()
            )
        )

    objects[pages_id - 1] = (
        f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>"
    ).encode()
    root_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % num + body + b"\nendobj\n"

    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"  # the mandatory free head entry
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        root_id,
        xref_at,
    )
    return bytes(out)


INVOICE_PAGE = [
    (60, 70, 24, True, "ACME Corp."),
    (60, 96, 10, False, "123 Market Street - Springfield"),
    (430, 70, 24, True, "INVOICE"),
    (430, 96, 10, False, "No. INV-2026-0042"),
    (430, 112, 10, False, "Date: 2026-07-08"),
    (60, 150, 14, True, "Bill To:"),
    (60, 172, 11, False, "Globex LLC, 456 Enterprise Ave, Springfield, IL"),
    (60, 230, 12, True, "Item"),
    (330, 230, 12, True, "Qty"),
    (400, 230, 12, True, "Unit"),
    (490, 230, 12, True, "Amount"),
    (60, 252, 11, False, "Widget Pro License"),
    (330, 252, 11, False, "3"),
    (400, 252, 11, False, "$120.00"),
    (490, 252, 11, False, "$360.00"),
    (60, 272, 11, False, "Onboarding & Setup"),
    (330, 272, 11, False, "1"),
    (400, 272, 11, False, "$250.00"),
    (490, 272, 11, False, "$250.00"),
    (60, 292, 11, False, "Priority Support (yr)"),
    (330, 292, 11, False, "1"),
    (400, 292, 11, False, "$180.00"),
    (490, 292, 11, False, "$180.00"),
    (400, 330, 11, False, "Subtotal"),
    (490, 330, 11, False, "$790.00"),
    (400, 348, 11, False, "Tax (8%)"),
    (490, 348, 11, False, "$63.20"),
    (400, 376, 14, True, "Total Due"),
    (490, 376, 14, True, "$853.20"),
    (60, 720, 10, False, "Thank you for your business!"),
]

TERMS_PAGE = [
    (60, 70, 20, True, "Terms & Conditions"),
    (60, 110, 11, False, "1. Payment is due within 30 days of the invoice date."),
    (60, 130, 11, False, "2. Late payments accrue interest at 1.5% per month."),
    (60, 150, 11, False, "3. Licenses are per-seat and non-transferable."),
    (60, 170, 11, False, "4. Support covers the twelve months following activation."),
    (60, 210, 14, True, "Remittance"),
    (60, 232, 11, False, "ACME Corp. - Account 0042-991 - Routing 110000000"),
]


def make_text_pdf() -> None:
    TEXT_PDF.write_bytes(_text_pdf([INVOICE_PAGE, TERMS_PAGE]))


# ------------------------------------------------------ scanned + mixed variants


def make_scanned_pdf() -> None:
    """Rasterize the text PDF and re-wrap the bitmaps — i.e. destroy the text layer,
    exactly as a scanner or a photocopier does."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(TEXT_PDF))
    try:
        images = [doc[i].render(scale=SCAN_DPI / 72).to_pil().convert("RGB") for i in range(len(doc))]
    finally:
        doc.close()
    images[0].save(SCANNED_PDF, save_all=True, append_images=images[1:])


def make_mixed_pdf() -> None:
    """Page 1 from the text PDF, page 2 from the scanned one — the case `--strategy auto`
    exists for: pdf-inspector reads page 1 for free, only page 2 costs GPU time."""
    import pypdfium2 as pdfium

    out = pdfium.PdfDocument.new()
    text_doc = pdfium.PdfDocument(str(TEXT_PDF))
    scan_doc = pdfium.PdfDocument(str(SCANNED_PDF))
    try:
        out.import_pages(text_doc, [0])
        out.import_pages(scan_doc, [1])
        out.save(str(MIXED_PDF))
    finally:
        scan_doc.close()
        text_doc.close()
        out.close()


def main() -> None:
    make_png()
    make_text_pdf()
    make_scanned_pdf()  # derives from invoice.pdf
    make_mixed_pdf()  # derives from both
    for path, note in (
        (PNG, "page image — for the image modes"),
        (TEXT_PDF, "text layer on both pages — converts with no GPU"),
        (SCANNED_PDF, "no text layer — every page needs OCR"),
        (MIXED_PDF, "page 1 text, page 2 scanned — one of each"),
    ):
        print(f"wrote {path.relative_to(HERE.parent)}  ({note})")
    print("\ntry:  deepseek-ocr inspect examples/invoice-mixed.pdf")


if __name__ == "__main__":
    main()
