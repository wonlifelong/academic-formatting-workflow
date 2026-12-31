"""Source extraction for Rule Builder. No OCR or inferred text."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from docx import Document
from pypdf import PdfReader


@dataclass(frozen=True)
class Segment:
    location: str
    text: str


def extract(path: Path):
    raw = path.read_bytes()
    source = {"file": str(path), "sha256": sha256(raw).hexdigest(),
              "format": path.suffix.lower().lstrip(".")}
    segments = []
    limitations = []
    ext = path.suffix.lower()
    if ext in {".txt", ".md", ".markdown"}:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError("Text guidelines must use UTF-8 encoding") from error
        segments = [Segment(f"line:{i}", line) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    elif ext == ".docx":
        doc = Document(BytesIO(raw))
        for index, paragraph in enumerate(doc.paragraphs, 1):
            if paragraph.text.strip():
                segments.append(Segment(f"paragraph:{index}", paragraph.text))
        for table_index, table in enumerate(doc.tables, 1):
            for row_index, row in enumerate(table.rows, 1):
                text = " | ".join(cell.text for cell in row.cells)
                if text.strip(" |"):
                    segments.append(Segment(f"table:{table_index}/row:{row_index}", text))
        if doc.inline_shapes or doc._element.xpath(".//w:drawing | .//w:pict | .//w:txbxContent"):
            limitations.append("DOCX contains visual or text-box content; only extracted text is analyzed.")
    elif ext == ".pdf":
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF is unsupported")
        for page_index, page in enumerate(reader.pages, 1):
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001 - a failed PDF page is reported and excluded
                limitations.append(f"page:{page_index}: text extraction failed; no rules generated for this page.")
                continue
            readable = [c for c in text if c.isalnum()]
            if not readable or "\ufffd" in text or len(readable) < 5:
                limitations.append(f"page:{page_index}: no reliable text layer (possibly scanned); OCR is not performed.")
                continue
            resources = page.get("/Resources")
            resources = resources.get_object() if resources is not None else {}
            objects = resources.get("/XObject") if resources else None
            objects = objects.get_object() if objects is not None else {}
            if any(obj.get_object().get("/Subtype") == "/Image" for obj in objects.values()):
                limitations.append(f"page:{page_index}: includes images; image-only requirements may be missing.")
            for line_index, line in enumerate(text.splitlines(), 1):
                if line.strip():
                    segments.append(Segment(f"page:{page_index}/line:{line_index}", line))
    else:
        raise ValueError("Supported guideline formats: DOCX, PDF, TXT, Markdown")
    if not segments:
        limitations.append("No reliable extractable guideline text; no rules generated.")
    return source, segments, limitations

