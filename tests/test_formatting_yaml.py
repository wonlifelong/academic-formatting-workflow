import json
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from typer.testing import CliRunner
from yaml.constructor import ConstructorError

from paperlint.cli import app
from paperlint.document import verify
from paperlint.formatting import build_plan
from paperlint.models import RuleSet
from paperlint.workflow import format_document


def test_yaml_rules(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text("name: Example\nbody:\n  font_size_pt: 11.5\nheadings:\n  1:\n    alignment: center\n", encoding="utf-8")
    rules = RuleSet.load(path)
    assert rules.body.font_size_pt == 11.5
    assert rules.headings[1].alignment == "center"
    path.write_text("body: {}\nbody: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        RuleSet.load(path)
    path.write_text("!!python/object/apply:os.system ['echo test']", encoding="utf-8")
    with pytest.raises(ConstructorError):
        RuleSet.load(path)


def test_plan_format_idempotence(tmp_path):
    source = tmp_path / "source.docx"
    output = tmp_path / "formatted.docx"
    second = tmp_path / "second.docx"
    doc = Document()
    doc.add_heading("Title", 0)
    doc.add_heading("Introduction", 1)
    doc.add_paragraph("摘要：测试。")
    doc.add_paragraph("中文和 English text").runs[0].font.size = Pt(9)
    doc.add_paragraph("关键词：测试").runs[0].font.size = Pt(9)
    doc.add_paragraph("Main body").runs[0].font.size = Pt(9)
    doc.add_paragraph("Figure 1 Label", style="Caption")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "42"
    doc.add_heading("References", 1)
    doc.add_paragraph("[1] Example")
    doc.save(source)
    original = source.read_bytes()
    rules = RuleSet.load(__import__("pathlib").Path("rules/university.example.yaml"))
    planned = format_document(source, None, rules, dry_run=True)
    assert planned["change_count"] > 0
    assert not output.exists()
    expected = {"page.width_cm", "body.font_size_pt", "heading.font_size_pt",
                "caption.alignment", "table.alignment", "table.border.top",
                "reference_entry.font_size_pt", "keywords.font_size_pt"}
    # The abstract context ends with keywords, so add body after keywords below if needed.
    ids = {item["rule_id"] for item in planned["changes"]}
    assert expected <= ids
    result = format_document(source, output, rules)
    assert result["changes"] == planned["changes"]
    assert source.read_bytes() == original
    assert result["integrity"]["valid"]
    assert build_plan(output, rules).changes == []
    result2 = format_document(output, second, rules)
    assert result2["change_count"] == 0
    with ZipFile(output) as a, ZipFile(second) as b:
        assert all(a.read(name) == b.read(name) for name in a.namelist())
    with pytest.raises(ValueError):
        format_document(source, output, rules)


def test_preservation_complex_and_existing_comment(tmp_path):
    source, target = tmp_path / "complex.docx", tmp_path / "out.docx"
    doc = Document()
    plain = doc.add_paragraph("Annotated data: 42")
    doc.add_comment(plain.runs, text="Existing comment", author="Author")
    bookmark_start = OxmlElement("w:bookmarkStart")
    bookmark_start.set(qn("w:id"), "1")
    bookmark_start.set(qn("w:name"), "data")
    bookmark_end = OxmlElement("w:bookmarkEnd")
    bookmark_end.set(qn("w:id"), "1")
    plain._p.insert(0, bookmark_start)
    plain._p.append(bookmark_end)
    p = doc.add_paragraph("Complex")
    for tag in ("w:hyperlink", "w:fldSimple", "m:oMath", "w:drawing"):
        node = OxmlElement(tag)
        if tag == "w:fldSimple":
            node.set(qn("w:instr"), "REF data")
        p._p.append(node)
    doc.save(source)
    result = format_document(source, target, RuleSet())
    assert result["skipped"]
    assert verify(source, target, preserve_comments=True)["valid"]
    assert next(iter(Document(target).comments)).text == "Existing comment"
    with ZipFile(source) as a, ZipFile(target) as b:
        assert set(a.namelist()) == set(b.namelist())
        for name in a.namelist():
            if name != "word/document.xml":
                assert a.read(name) == b.read(name)


def test_cli_format_commands(tmp_path):
    runner = CliRunner()
    source, output = tmp_path / "source.docx", tmp_path / "output.docx"
    doc = Document()
    doc.add_paragraph("A paragraph")
    doc.save(source)
    rules = tmp_path / "rules.yml"
    rules.write_text("body:\n  font_size_pt: 14\n  line_spacing: 2\n", encoding="utf-8")
    args = ["--rules", str(rules)]
    check = runner.invoke(app, ["check", str(source), *args])
    assert check.exit_code == 1
    dry = runner.invoke(app, ["format", str(source), *args, "--dry-run"])
    assert dry.exit_code == 0 and json.loads(dry.output)["change_count"] > 0
    result = runner.invoke(app, ["format", str(source), *args, "--output", str(output)])
    assert result.exit_code == 0, result.exception
    assert output.exists()
    assert runner.invoke(app, ["check", str(output), *args]).exit_code == 0


def test_real_image_and_hyperlink_preservation(tmp_path):
    from base64 import b64decode
    from io import BytesIO

    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    doc = Document()
    doc.add_paragraph("Ordinary text").runs[0].font.size = Pt(8)
    png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8foAAAAASUVORK5CYII=")
    doc.add_picture(BytesIO(png))
    p = doc.add_paragraph("Link: ")
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), p.part.relate_to("https://example.org", RT.HYPERLINK, is_external=True))
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "example"
    run.append(text)
    link.append(run)
    p._p.append(link)
    source, output = tmp_path / "image.docx", tmp_path / "result.docx"
    doc.save(source)
    result = format_document(source, output, RuleSet())
    assert result["integrity"]["valid"]
    assert Document(output).inline_shapes
    assert Document(output).paragraphs[-1].hyperlinks[0].url == "https://example.org"
    with ZipFile(source) as before, ZipFile(output) as after:
        for name in before.namelist():
            if name != "word/document.xml":
                assert before.read(name) == after.read(name)


def test_invalid_rules_and_no_overwrite(tmp_path):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        RuleSet.model_validate({"headings": {10: {"font_size_pt": 12}}})
    with pytest.raises(ValidationError):
        RuleSet.model_validate({"page": {"width_cm": 10, "left_cm": 6, "right_cm": 6}})
    source = tmp_path / "original.docx"
    Document().save(source)
    original = source.read_bytes()
    with pytest.raises(ValueError):
        format_document(source, source, RuleSet())
    assert source.read_bytes() == original
