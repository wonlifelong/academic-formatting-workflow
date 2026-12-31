import json
from base64 import b64decode
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from lxml import etree
from typer.testing import CliRunner

from paperlint.cli import app
from paperlint.document import verify
from paperlint.formatting import build_plan, write_plan
from paperlint.integrity import IntegrityError, compare_documents
from paperlint.models import RuleSet
from paperlint.parser import NS, parse_xml
from paperlint.workflow import format_document

PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8foAAAAASUVORK5CYII=")


def element(tag, text=None, attributes=None):
    node = OxmlElement(tag)
    if text is not None:
        node.text = text
    for key, value in (attributes or {}).items():
        node.set(qn(key), value)
    return node


@pytest.fixture
def manuscript(tmp_path):
    path = tmp_path / "original.docx"
    doc = Document()
    p = doc.add_paragraph("Measured value: 42 [1]")
    p.runs[0].font.size = Pt(9)
    p._p.insert(0, element("w:bookmarkStart", attributes={"w:id": "3", "w:name": "value"}))
    p._p.append(element("w:bookmarkEnd", attributes={"w:id": "3"}))
    doc.add_table(rows=1, cols=2).rows[0].cells[0].text = "0.05"
    doc.add_picture(BytesIO(PNG))
    paragraph = doc.add_paragraph("Equation ")
    math = element("m:oMath")
    run = element("m:r")
    run.append(element("m:t", "x+1"))
    math.append(run)
    paragraph._p.append(math)
    paragraph = doc.add_paragraph("External ")
    link = element("w:hyperlink", attributes={
        "r:id": paragraph.part.relate_to("https://example.org/source", RT.HYPERLINK, is_external=True)})
    run = element("w:r")
    run.append(element("w:t", "source"))
    link.append(run)
    paragraph._p.append(link)
    paragraph._p.append(element("w:fldSimple", attributes={"w:instr": "REF value"}))
    paragraph._p.append(element("w:fldSimple", attributes={"w:instr": "CITATION sample \\l 1033"}))
    doc.add_heading("References", 1)
    doc.add_paragraph("[1] Example reference.")
    doc.add_comment(doc.paragraphs[-1].runs, text="Supervisor comment", author="Supervisor")
    doc.sections[0].header.paragraphs[0].text = "Header text"
    doc.save(path)
    return path


def modify_part(source, output, part, transform):
    with ZipFile(source) as original, ZipFile(output, "w") as changed:
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename == part:
                data = transform(data)
            changed.writestr(info, data)


def xml_edit(data, xpath, value, attribute=None):
    root = parse_xml(data)
    node = root.xpath(xpath, namespaces=NS)[0]
    if attribute:
        node.set(qn(attribute), value)
    else:
        node.text = value
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


@pytest.mark.parametrize("part,xpath,value,attribute,category", [
    ("word/document.xml", "//w:body/w:p[1]/w:r/w:t", "Measured value: 43 [1]", None, "text"),
    ("word/document.xml", "//w:tbl//w:t", "0.06", None, "table"),
    ("word/document.xml", "//m:oMath//m:t", "x+2", None, "formula"),
    ("word/document.xml", "//w:fldSimple[contains(@w:instr,'REF')]", "REF invented", "w:instr", "cross_reference"),
    ("word/document.xml", "//w:fldSimple[contains(@w:instr,'CITATION')]", "CITATION fabricated", "w:instr", "citation"),
    ("word/document.xml", "//w:bookmarkStart", "renamed", "w:name", "bookmark"),
    ("word/document.xml", "//w:p[w:r/w:t='[1] Example reference.']/w:r[w:t]/w:t", "[1] Changed reference.", None, "reference"),
    ("word/comments.xml", "//w:comment//w:t", "Modified existing comment", None, "comment"),
    ("word/header1.xml", "//w:t", "Changed header", None, "text"),
])
def test_individual_content_mutations(manuscript, tmp_path, part, xpath, value, attribute, category):
    output = tmp_path / "modified.docx"
    modify_part(manuscript, output, part, lambda data: xml_edit(data, xpath, value, attribute))
    result = compare_documents(manuscript, output)
    assert not result["valid"]
    assert part in result["changed_parts"]
    assert any(item["category"] == category and not item["expected"] for item in result["changes"])


def test_image_and_hyperlink_target_mutations(manuscript, tmp_path):
    image_output = tmp_path / "image.docx"
    with ZipFile(manuscript) as archive:
        image = next(name for name in archive.namelist() if name.startswith("word/media/"))
    modify_part(manuscript, image_output, image, lambda data: data + b"changed")
    image_result = compare_documents(manuscript, image_output)
    assert not image_result["valid"]
    assert any(item["category"] == "image" and item["location"] == image for item in image_result["changes"])
    hyperlink_output = tmp_path / "links.docx"
    modify_part(manuscript, hyperlink_output, "word/_rels/document.xml.rels",
                lambda data: data.replace(b"https://example.org/source", b"https://example.org/changed"))
    link_result = compare_documents(manuscript, hyperlink_output)
    assert not link_result["valid"]
    assert any(item["category"] == "hyperlink" and not item["expected"] for item in link_result["changes"])


def test_formats_and_annotation_policy(manuscript, tmp_path):
    formatted = tmp_path / "formatted.docx"
    # The original bookmarked paragraph is skipped, but the margin rule is applied.
    report = format_document(manuscript, formatted, RuleSet(margin_cm=3))["integrity"]
    assert report["valid"] and report["summary"]["formatting"] > 0
    assert report["summary"]["content"] == 0
    assert not compare_documents(manuscript, formatted, policy="strict")["valid"]
    edited = tmp_path / "bold.docx"
    doc = Document(manuscript)
    doc.paragraphs[0].runs[0].bold = True
    doc.save(edited)
    broad = compare_documents(manuscript, edited, policy="general")
    assert broad["valid"] and broad["summary"]["formatting"] > 0
    assert not compare_documents(manuscript, edited, policy="format")["valid"]
    assert not compare_documents(manuscript, edited, policy="review")["valid"]
    annotated = tmp_path / "annotated.docx"
    doc = Document(manuscript)
    new = doc.add_comment(doc.paragraphs[0].runs, text="New review note", author="Reviewer")
    doc.save(annotated)
    review = compare_documents(manuscript, annotated, policy="review", expected_comment_ids=[new.comment_id])
    assert review["valid"] and review["summary"]["annotation"] > 0
    assert not compare_documents(manuscript, annotated, policy="format")["valid"]
    assert not compare_documents(manuscript, annotated, policy="review", expected_comment_ids=[])["valid"]


def test_mixed_format_and_text_report_and_block(tmp_path, monkeypatch):
    source, output = tmp_path / "source.docx", tmp_path / "out.docx"
    doc = Document()
    doc.add_paragraph("Original experiment 42").runs[0].font.size = Pt(9)
    doc.save(source)
    plan = build_plan(source, RuleSet())
    plan.root.xpath("//w:t", namespaces=NS)[0].text = "Changed experiment 43"
    with pytest.raises(IntegrityError) as caught:
        write_plan(source, output, plan)
    result = caught.value.report
    assert not output.exists() and result["published"] is False
    assert result["summary"]["formatting"] > 0 and result["summary"]["content"] > 0
    assert any(item["classification"] == "formatting" and item["expected"] for item in result["changes"])
    assert any(item["classification"] == "content" and not item["expected"] for item in result["changes"])

    # Verify that the CLI writes an inspection report even if DOCX publication is blocked.
    from paperlint import formatting
    original_builder = formatting.build_plan
    def compromised(path, rules):
        candidate = original_builder(path, rules)
        candidate.root.xpath("//w:t", namespaces=NS)[0].text = "Unexpected content"
        return candidate
    monkeypatch.setattr(formatting, "build_plan", compromised)
    report_file = tmp_path / "blocked.html"
    run = CliRunner().invoke(app, ["format", str(source), "--output", str(output), "--diff-report", str(report_file)])
    assert run.exit_code == 1 and not output.exists()
    assert "BLOCKED" in report_file.read_text(encoding="utf-8")


def test_reports_cli_and_escaping(tmp_path):
    before, after = tmp_path / "before.docx", tmp_path / "after.docx"
    doc = Document()
    doc.add_paragraph("Original")
    doc.save(before)
    doc.paragraphs[0].runs[0].text = "<script>alert(1)</script>|changed"
    doc.save(after)
    runner = CliRunner()
    for kind, suffix in (("json", ".json"), ("markdown", ".md"), ("html", ".html")):
        path = tmp_path / ("report" + suffix)
        result = runner.invoke(app, ["diff", str(before), str(after), "--format", kind, "--output", str(path)])
        assert result.exit_code == 1, result.output
        text = path.read_text(encoding="utf-8")
        if kind == "json":
            assert json.loads(text)["summary"]["unexpected"] > 0
        else:
            assert "BLOCKED" in text and "&lt;script&gt;" in text and "<script>" not in text
    assert runner.invoke(app, ["verify", str(before), str(before)]).exit_code == 0
    formatted = tmp_path / "formatted.docx"
    report_file = tmp_path / "format-report.md"
    result = runner.invoke(app, ["format", str(before), "--output", str(formatted), "--diff-report", str(report_file)])
    assert result.exit_code == 0, result.exception
    assert formatted.exists() and "PASS" in report_file.read_text(encoding="utf-8")


def test_unknown_package_part_and_comment_anchor_tampering(manuscript, tmp_path):
    unknown = tmp_path / "unknown.docx"
    modify_part(manuscript, unknown, "word/settings.xml",
                lambda data: data.replace(b"</w:settings>", b"<w:doNotTrackMoves/></w:settings>"))
    assert not compare_documents(manuscript, unknown)["valid"]
    anchored = tmp_path / "anchor.docx"
    def shift(data):
        root = parse_xml(data)
        marker = root.xpath("//w:commentRangeStart", namespaces=NS)[0]
        paragraph = marker.getparent()
        paragraph.remove(marker)
        paragraph.append(marker)
        return etree.tostring(root, encoding="UTF-8")
    modify_part(manuscript, anchored, "word/document.xml", shift)
    result = verify(manuscript, anchored)
    assert not result["valid"]
    assert any(item["category"] == "comment_anchor" and not item["expected"] for item in result["changes"])


def test_damaged_package_report(tmp_path):
    source = tmp_path / "source.docx"
    Document().save(source)
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip file")
    result = compare_documents(source, broken)
    assert not result["valid"]
    assert result["changes"][0]["category"] == "package_integrity"
    report = tmp_path / "broken.json"
    invocation = CliRunner().invoke(app, ["diff", str(source), str(broken), "--report", str(report)])
    assert invocation.exit_code == 1
    assert not json.loads(report.read_text(encoding="utf-8"))["valid"]


def test_whitespace_and_out_of_scope_formatting(tmp_path):
    source, whitespace, cell_style = [tmp_path / n for n in ("source.docx", "space.docx", "cell.docx")]
    doc = Document()
    doc.add_paragraph("  preserve spaces ")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Data"
    doc.save(source)
    def remove_preserve(data):
        root = parse_xml(data)
        node = root.xpath("//w:body/w:p/w:r/w:t", namespaces=NS)[0]
        node.attrib.pop("{http://www.w3.org/XML/1998/namespace}space", None)
        return etree.tostring(root, encoding="UTF-8")
    modify_part(source, whitespace, "word/document.xml", remove_preserve)
    assert not compare_documents(source, whitespace)["valid"]
    doc.tables[0].cell(0, 0).paragraphs[0].runs[0].font.size = Pt(20)
    doc.save(cell_style)
    assert compare_documents(source, cell_style, policy="general")["valid"]
    assert not compare_documents(source, cell_style, policy="format")["valid"]


def test_removal_and_invalid_new_comment(manuscript, tmp_path):
    removed = tmp_path / "removed.docx"
    with ZipFile(manuscript) as source, ZipFile(removed, "w") as target:
        for info in source.infolist():
            if info.filename != "word/comments.xml":
                target.writestr(info, source.read(info))
    assert not compare_documents(manuscript, removed)["valid"]
    added = tmp_path / "added.docx"
    doc = Document(manuscript)
    comment = doc.add_comment(doc.paragraphs[0].runs, text="Extra", author="Reviewer")
    doc.save(added)
    invalid = tmp_path / "invalid.docx"
    def remove_marker(data):
        root = parse_xml(data)
        marker = root.xpath("//w:commentRangeEnd[@w:id=$id]", namespaces=NS, id=str(comment.comment_id))[0]
        marker.getparent().remove(marker)
        return etree.tostring(root, encoding="UTF-8")
    modify_part(added, invalid, "word/document.xml", remove_marker)
    assert not compare_documents(manuscript, invalid, policy="review")["valid"]

def test_review_writer_rejects_content_change(tmp_path, monkeypatch):
    import paperlint.review as review_module
    from paperlint.review import review_manuscript
    from paperlint.review_adapters import OfflineReviewer
    source, output = tmp_path / "source.docx", tmp_path / "review.docx"
    doc = Document()
    doc.add_paragraph("The experiment used three replicates.")
    doc.save(source)
    original = review_module.anchor
    def compromised(*args, **kwargs):
        comment = original(*args, **kwargs)
        paragraph = args[1]
        paragraph.runs[0].text = "Unexpected result "
        return comment
    monkeypatch.setattr(review_module, "anchor", compromised)
    with pytest.raises(IntegrityError) as error:
        review_manuscript(source, output, adapter=OfflineReviewer())
    assert error.value.report["published"] is False
    assert error.value.report["summary"]["content"] > 0
    assert not output.exists()
    assert Document(source).paragraphs[0].text == "The experiment used three replicates."


def test_annotation_writer_rejects_content_change(tmp_path):
    from paperlint.workflow import save_verified
    source, output = tmp_path / "source.docx", tmp_path / "annotated.docx"
    doc = Document()
    doc.add_paragraph("Original experiment data")
    doc.save(source)
    doc.paragraphs[0].runs[0].text = "Replaced data"
    with pytest.raises(IntegrityError):
        save_verified(source, output, doc)
    assert not output.exists()
