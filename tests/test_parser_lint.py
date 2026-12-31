import json
from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from typer.testing import CliRunner

from paperlint.cli import app
from paperlint.document import inspect_document
from paperlint.models import RuleSet
from paperlint.rules import lint


def conforming_document():
    doc = Document()
    body = doc.styles["Normal"]
    body.font.name = "Arial"
    body.font.size = Pt(12)
    body.paragraph_format.line_spacing = 1.5
    body.paragraph_format.space_before = Pt(6)
    body.paragraph_format.space_after = Pt(3)
    body.paragraph_format.first_line_indent = Pt(12)
    body.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for section in doc.sections:
        for side in ("top", "bottom", "left", "right"):
            setattr(section, f"{side}_margin", Cm(2.54))
    return doc


def configured():
    return RuleSet(font_name="Arial", space_before_pt=6, space_after_pt=3,
                   first_line_indent_pt=12, alignment="both")


def test_normal_inherited_format(tmp_path):
    path = tmp_path / "normal.docx"
    doc = conforming_document()
    derived = doc.styles.add_style("Academic Body", WD_STYLE_TYPE.PARAGRAPH)
    derived.base_style = doc.styles["Normal"]
    character = doc.styles.add_style("Inherited Character", WD_STYLE_TYPE.CHARACTER)
    base = doc.styles.add_style("Base Character", WD_STYLE_TYPE.CHARACTER)
    base.font.size = Pt(12)
    character.base_style = base
    doc.add_heading("Introduction", 1)
    paragraph = doc.add_paragraph("Material and methods. ", style=derived)
    paragraph.add_run("Measured 12 kg.", style=character)
    doc.save(path)
    assert not lint(path, configured().model_copy(update={"body_style": "Academic Body"}))
    data = inspect_document(path)
    assert data["headings"][0]["level"] == 1
    assert data["paragraphs"][1]["runs"][1]["format"]["font_size_pt"] == 12


def test_anomalies_and_report(tmp_path):
    path = tmp_path / "abnormal.docx"
    doc = conforming_document()
    doc.add_heading("First", 1)
    doc.add_heading("Skipped", 3)
    paragraph = doc.add_paragraph("中文,中文。ABC is used. Mass 5 mg and 6mg. Results [1,3].")
    paragraph.runs[0].font.size = Pt(9)
    paragraph.paragraph_format.line_spacing = 2
    paragraph.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    doc.add_paragraph("Figure 1 First", style="Caption")
    doc.add_paragraph("Figure 1 Duplicate", style="Caption")
    doc.add_paragraph("Figure 3 Third", style="Caption")
    doc.add_paragraph("Table Unknown", style="Caption")
    doc.add_heading("References", 1)
    doc.add_paragraph("[1] First")
    doc.add_paragraph("[2] Second")
    doc.save(path)
    findings = lint(path, configured())
    ids = {item.rule_id for item in findings}
    assert {"heading.level_jump", "caption.duplicate", "caption.discontinuous",
            "caption.number_unknown", "text.punctuation_mixed", "text.unit_spacing",
            "text.abbreviation_first_use", "reference.citation_missing", "reference.uncited",
            "body.font_size_pt", "body.line_spacing", "body.alignment",
            "body.first_line_indent_pt", "body.space_after_pt"} <= ids
    for item in findings:
        assert set(item.model_dump()) >= {"rule_id", "severity", "location", "original_value",
                                           "expected_value", "suggestion", "confidence", "autofixable"}
        if item.status == "needs_review":
            assert not item.autofixable
    runner = CliRunner()
    for kind in ("json", "markdown", "terminal"):
        result = runner.invoke(app, ["lint", str(path), "--format", kind])
        assert result.exit_code == 1
        assert "heading.level_jump" in result.output
        if kind == "json":
            assert json.loads(result.output)[0]["rule_id"]


def test_complex_ooxml(tmp_path):
    path = tmp_path / "complex.docx"
    doc = conforming_document()
    doc.add_heading("Abstract", 1)
    doc.add_paragraph("A study of plants.")
    doc.add_paragraph("Keywords: plant, soil")
    doc.add_heading("Methods", 1)
    paragraph = doc.add_paragraph("Equation ")
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    text = OxmlElement("m:t")
    text.text = "x+1"
    math_run.append(text)
    math.append(math_run)
    paragraph._p.append(math)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "REF figure_one")
    paragraph._p.append(field)
    doc.add_table(rows=1, cols=2).cell(0, 0).text = "value"
    doc.sections[0].header.paragraphs[0].text = "Header"
    doc.sections[0].footer.paragraphs[0].text = "Footer"
    doc.add_section()
    doc.save(path)
    with ZipFile(path, "a") as archive:
        for name in ("footnotes", "endnotes"):
            singular = name[:-1]
            archive.writestr(f"word/{name}.xml", f'<w:{name} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:{singular} w:id="1"><w:p><w:r><w:t>Note text</w:t></w:r></w:p></w:{singular}></w:{name}>')
    data = inspect_document(path)
    assert data["formulas"][0]["text"] == "x+1"
    assert data["cross_references"][0]["instruction"] == "REF figure_one"
    assert data["sections"] == 2 and data["tables"] == 1
    assert data["headers"] and data["footers"]
    assert data["footnotes"][0]["text"] == "Note text"
    assert data["endnotes"][0]["text"] == "Note text"
    assert any(p["kind"] == "abstract_body" for p in data["paragraphs"])
    assert any(p["kind"] == "keywords" for p in data["paragraphs"])
    assert any(p["complex"] for p in data["paragraphs"])
