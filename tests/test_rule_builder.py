import json
from hashlib import sha256

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from typer.testing import CliRunner

from paperlint.cli import app
from paperlint.formatting import build_plan
from paperlint.models import RuleSet
from paperlint.rule_builder import (
    approved_rules,
    build_guideline,
    confirm_bundle,
    read_bundle,
    save_bundle,
    validate_bundle,
)


def pdf_with_text(path, line=None):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    if line:
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 700 Td ({line}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as handle:
        writer.write(handle)


def test_all_input_formats_and_provenance(tmp_path):
    txt, md, docx, pdf = [tmp_path / name for name in ("school.txt", "journal.md", "layout.docx", "guide.pdf")]
    txt.write_text("正文：宋体，小四，1.5倍行距，首行缩进24磅。\n页面：上边距2.5厘米，左边距30毫米。", encoding="utf-8")
    md.write_text("# 一级标题：字号16 pt，居中\n关键词：Arial，字号11 pt", encoding="utf-8")
    doc = Document()
    doc.add_paragraph("摘要：字号11磅，段后6磅")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "参考文献"
    table.cell(0, 1).text = "字号10.5磅"
    doc.save(docx)
    pdf_with_text(pdf, "Body: font size 12 pt; Times New Roman")
    bundle = build_guideline([txt, md, docx, pdf])
    assert bundle.status == "draft" and bundle.revision == 1
    by_path = {e.path: e.value for e in bundle.evidence if e.path}
    assert by_path["body.east_asia_font"] == "宋体"
    assert by_path["body.font_size_pt"] == 12
    assert by_path["body.line_spacing"] == 1.5
    assert by_path["body.first_line_indent_pt"] == 24
    assert by_path["page.left_cm"] == 3
    assert by_path["headings.1.font_size_pt"] == 16
    assert by_path["keywords.font_name"] == "Arial"
    assert by_path["abstract.space_after_pt"] == 6
    assert by_path["references.font_size_pt"] == 10.5
    assert by_path["body.font_name"] == "Times New Roman"
    assert {s.format for s in bundle.sources} == {"txt", "md", "docx", "pdf"}
    assert any(e.location.startswith("page:1/") for e in bundle.evidence)
    assert any(e.location.startswith("table:1/") for e in bundle.evidence)
    for e in bundle.evidence:
        assert e.matched_text in e.original_requirement
        assert e.needs_confirmation and e.decision == "pending"
        assert e.source_sha256 == sha256(__import__("pathlib").Path(e.source_file).read_bytes()).hexdigest()


def test_conflict_ambiguity_exception_and_scan(tmp_path):
    a, b = tmp_path / "first.txt", tmp_path / "second.txt"
    a.write_text("正文：字号12磅\n摘要：字号11磅，但英文摘要除外\n正文：首行缩进2字符\n页面：A4", encoding="utf-8")
    b.write_text("正文：字号14磅\n正文：行距约 1.5倍\n表格：单线边框", encoding="utf-8")
    draft = build_guideline([a, b])
    info = validate_bundle(draft)
    assert any(group["path"] == "body.font_size_pt" for group in info["conflicts"])
    assert {"exception", "unsupported", "ambiguous", "orientation_unspecified"} <= {e.issue for e in draft.evidence}
    assert not info["ready_for_formatting"]
    scan = tmp_path / "scan.pdf"
    pdf_with_text(scan)
    scanned = build_guideline([scan])
    assert not scanned.evidence
    assert any("possibly scanned" in x for x in scanned.limitations)


def test_approval_gate_version_and_no_implicit_defaults(tmp_path):
    source = tmp_path / "spec.txt"
    source.write_text("正文：字号14磅", encoding="utf-8")
    draft_path, approved_path = tmp_path / "draft.yaml", tmp_path / "approved.yaml"
    runner = CliRunner()
    result = runner.invoke(app, ["rules", "build", str(source), "--output", str(draft_path)])
    assert result.exit_code == 0, result.exception
    assert json.loads(result.output)["status"] == "draft"
    with pytest.raises(ValueError, match="draft"):
        RuleSet.load(draft_path)
    blocked = runner.invoke(app, ["rules", "confirm", str(draft_path), "--output", str(approved_path)])
    assert blocked.exit_code != 0 and not approved_path.exists()
    approval = runner.invoke(app, ["rules", "confirm", str(draft_path), "--output", str(approved_path), "--accept-clear"])
    assert approval.exit_code == 0, approval.output
    approved = read_bundle(approved_path)
    assert approved.status == "approved" and approved.revision == 2
    assert approved.previous_sha256 == sha256(draft_path.read_bytes()).hexdigest()
    rules = RuleSet.load(approved_path)
    manuscript = tmp_path / "paper.docx"
    doc = Document()
    doc.add_paragraph("Text")
    doc.save(manuscript)
    changes = build_plan(manuscript, rules).changes
    assert {change["rule_id"] for change in changes} == {"body.font_size_pt"}
    assert runner.invoke(app, ["rules", "validate", str(approved_path)]).exit_code == 0
    explanation = runner.invoke(app, ["rules", "explain", str(approved_path)])
    assert "Requirement: 正文：字号14磅" in explanation.output
    # An edit after confirmation invalidates the approval digest.
    raw = approved_path.read_text(encoding="utf-8")
    approved_path.write_text(raw.replace("value: 14.0", "value: 15.0"), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        RuleSet.load(approved_path)


def test_explicit_conflict_resolution_and_revision(tmp_path):
    source = tmp_path / "conflict.txt"
    source.write_text("正文：字号12磅\n正文：字号14磅\n正文：适当缩进", encoding="utf-8")
    draft = build_guideline([source])
    ids = [item.id for item in draft.evidence if item.path == "body.font_size_pt"]
    with pytest.raises(ValueError, match="conflicting"):
        confirm_bundle(draft, "0"*64, accept=ids, reject=[], reject_unselected=True)
    chosen = confirm_bundle(draft, "0"*64, accept=[ids[0]], reject=[], reject_unselected=True)
    assert approved_rules(chosen).body.font_size_pt == 12
    path = tmp_path / "approved.yml"
    save_bundle(chosen, path)
    rebuilt = build_guideline([source], previous=path)
    assert rebuilt.revision == 3 and rebuilt.status == "draft"
    assert rebuilt.previous_sha256 == sha256(path.read_bytes()).hexdigest()


def test_unconfigured_border_width_and_existing_output(tmp_path):
    source = tmp_path / "guide.txt"
    source.write_text("表格：单线边框", encoding="utf-8")
    draft = build_guideline([source])
    assert "explicit border width" in validate_bundle(draft)["compile_error"]
    with pytest.raises(ValueError, match="explicit border width"):
        confirm_bundle(draft, "0"*64, accept=[], reject=[], accept_clear=True)
    output = tmp_path / "existing.yaml"
    output.write_text("existing", encoding="utf-8")
    result = CliRunner().invoke(app, ["rules", "build", str(source), "--output", str(output)])
    assert result.exit_code != 0
    assert output.read_text() == "existing"

def test_negative_and_scoped_requirements_not_executable(tmp_path):
    path = tmp_path / "restrictions.txt"
    path.write_text("正文：不得采用宋体\n正文：字号12-14磅\n图题：居中\n摘要正文：字号12磅\n正文：字号14磅", encoding="utf-8")
    draft = build_guideline([path])
    assert {"prohibition", "ambiguous", "narrow_caption_scope", "narrow_abstract_scope"} <= {item.issue for item in draft.evidence}
    assert not any(item.path == "body.east_asia_font" and item.issue is None for item in draft.evidence)
    clear = [item for item in draft.evidence if not item.issue and item.path]
    assert len(clear) == 1 and clear[0].value == 14
    approved = confirm_bundle(draft, "0"*64, accept=[clear[0].id], reject=[], reject_unselected=True)
    assert approved_rules(approved).body.font_size_pt == 14


def test_public_guideline_partial_coverage(tmp_path):
    path = tmp_path / "public.txt"
    path.write_text("Manuscript text should be double-spaced.\nDo not format text in multiple columns.")
    bundle = build_guideline([path])
    assert bundle.status == "draft" and not validate_bundle(bundle)["ready_for_formatting"]
    spacing, columns = bundle.evidence
    assert (spacing.path, spacing.value, spacing.location) == ("body.line_spacing", 2, "line:1")
    assert "Partial coverage" in spacing.note and spacing.needs_confirmation
    assert columns.path is None and columns.issue == "prohibition"


@pytest.mark.parametrize("line", [
    "Manuscript text should be double-spaced except captions.",
    "Main text should not be single-spaced.",
    "Manuscript text should be double-spaced for revised submissions only.",
])
def test_venue_conditions_do_not_become_unconditional(tmp_path, line):
    path = tmp_path / "guide.txt"
    path.write_text(line)
    bundle = build_guideline([path])
    assert bundle.evidence and not any(e.path and not e.issue for e in bundle.evidence)
