"""Academic review orchestration, separate from deterministic formatting."""
import re
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from docx import Document
from pydantic import ValidationError

from .comment_anchors import anchor, existing_ranges, locate
from .document import inspect_document
from .integrity import IntegrityError, require_valid_source
from .local_output import publish_copy
from .review_adapters import OfflineReviewer
from .review_integrity import verify_review
from .review_models import (
    CATALOG,
    ProposedIssue,
    ReviewAdapter,
    ReviewContext,
    ReviewParagraph,
    comment_message,
    fingerprint,
    paragraph_id,
)


def review_context(doc, structure, paragraphs, profile):
    """Minimize adapter input. Do not flatten auxiliary stories into the prompt."""
    def eligible(node):
        return not node.xpath(".//w:vanish | .//w:webHidden | .//w:specVanish | .//w:txbxContent"
                              " | .//w:ins | .//w:del | .//w:moveFrom | .//w:moveTo")

    allowed = {i for i, p in enumerate(doc.paragraphs) if eligible(p._p)}
    tables = []
    for i, table in enumerate(doc.tables):
        if not eligible(table._tbl):
            continue
        # Read physical cells once. Merged cells must not duplicate or shift data.
        rows = [["".join(cell.xpath("./w:p/w:r/w:t/text()")) for cell in row.xpath("./w:tc")]
                for row in table._tbl.xpath("./w:tr")]
        tables.append({"location": f"table:{i}", "rows": rows})
    return ReviewContext(profile=profile,
                         paragraphs=[p for p in paragraphs if p.index in allowed],
                         tables=tables,
                         captions=[c for c in structure["captions"] if c["index"] in allowed])


def review_manuscript(source: Path, output: Path, *, profile="academic",
                      adapter: ReviewAdapter | None = None) -> dict:
    if source.suffix.lower() != ".docx" or output.suffix.lower() != ".docx":
        raise ValueError("Review requires DOCX input and output")
    if not output.parent.is_dir() or output.is_symlink():
        raise ValueError("Review requires an existing output directory and a new regular file")
    if source.resolve() == output.resolve() or output.exists():
        raise ValueError("Output must be a new file")
    if profile != "academic":
        raise ValueError("Unknown review profile")
    adapter = adapter if adapter is not None else OfflineReviewer()
    snapshot = source.read_bytes()
    with TemporaryDirectory() as directory:
        original = Path(directory) / "original.docx"
        original.write_bytes(snapshot)
        try:
            require_valid_source(original, output, policy="review")
        except IntegrityError as error:
            error.report["before"] = str(source)
            raise
        with ZipFile(BytesIO(snapshot)) as archive:
            if any(name.startswith("_xmlsignatures/") for name in archive.namelist()):
                raise ValueError("Digitally signed documents are not supported")
        doc = Document(BytesIO(snapshot))
        structure = inspect_document(original)
        paragraphs = [
            ReviewParagraph(paragraph_id=paragraph_id(i, p.text), index=i, text=p.text,
                            kind=structure["paragraphs"][i]["kind"])
            for i, p in enumerate(doc.paragraphs)
        ]
        context = review_context(doc, structure, paragraphs, profile)
        records = adapter.review(context)
        if not isinstance(records, list):
            raise TypeError("Review adapter must return a list of issues")
        if len(records) > 2000:
            raise ValueError("Review response exceeds the maximum number of issues")
        by_id = {p.paragraph_id: p for p in context.paragraphs}
        report = {"profile": profile, "provider": adapter.name, "output": str(output),
                  "document_sha256": sha256(snapshot).hexdigest(),
                  "paragraph_count": len(paragraphs), "reviewed_paragraphs": len(context.paragraphs), "localized": [], "unlocated": [],
                  "duplicates": [], "received": len(records)}
        existing = set()
        for comment in doc.comments:
            if comment.author == "PaperLint":
                existing.update(re.findall(r"(?m)^PaperLint-ID: ([0-9a-f]{64})$", comment.text))
        ranges = existing_ranges(doc)
        new_ids = []
        seen = set(existing)
        for record_index, record in enumerate(records):
            try:
                issue = ProposedIssue.model_validate(record)
            except ValidationError:
                report["unlocated"].append({"record_index": record_index, "reason": "Invalid issue schema"})
                continue
            details = issue.model_dump()
            # Invalid model quotes and IDs are untrusted, even in diagnostics.
            rejected = {"record_index": record_index, "issue_code": issue.issue_code,
                        "start": issue.start, "end": issue.end}
            p = by_id.get(issue.paragraph_id)
            if p is None:
                report["unlocated"].append({**rejected, "reason": "Unknown or stale paragraph ID"})
                continue
            try:
                if structure["paragraphs"][p.index]["in_field"]:
                    raise ValueError("Unsupported field range")
                locate(doc.paragraphs[p.index], issue, p.index)
            except ValueError as error:
                report["unlocated"].append({**rejected, "reason": str(error)})
                continue
            identity = fingerprint(issue)
            if identity in seen:
                report["duplicates"].append(details)
                continue
            if any(issue.start < end and issue.end > start for start, end in ranges.get(p.index, [])):
                report["unlocated"].append({**rejected, "reason": "Overlapping existing comment range"})
                continue
            comment = anchor(doc, doc.paragraphs[p.index], issue, p.index, comment_message(issue))
            new_ids.append(comment.comment_id)
            seen.add(identity)
            ranges.setdefault(p.index, []).append((issue.start, issue.end))
            dimension, suggestion = CATALOG[issue.issue_code]
            report["localized"].append({**details, "dimension": dimension, "suggestion": suggestion,
                                         "comment_id": comment.comment_id})
        candidate = Path(directory) / "reviewed.docx"
        if new_ids:
            doc.save(candidate)
        else:
            candidate.write_bytes(snapshot)
        report["integrity"] = verify_review(original, candidate, new_ids)
        report["integrity"].update(before=str(source), after=str(output), published=False)
        if not report["integrity"]["valid"]:
            raise IntegrityError(report["integrity"])
        if source.read_bytes() != snapshot:
            raise ValueError("Source changed during review")
        publish_copy(candidate, output)
        report["integrity"]["published"] = True
        report["comments_added"] = len(new_ids)
        report["unlocated_count"] = len(report["unlocated"])
        report["duplicate_count"] = len(report["duplicates"])
        return report


