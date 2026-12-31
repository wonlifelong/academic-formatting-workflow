import json
from zipfile import ZipFile

import pytest
from docx import Document
from lxml import etree
from ooxml_fixture import build_complex, field_marker, instruction, node
from typer.testing import CliRunner

from paperlint.cli import app
from paperlint.integrity import IntegrityError, compare_documents
from paperlint.models import RuleSet
from paperlint.parser import NS, parse_xml
from paperlint.review import review_manuscript
from paperlint.workflow import format_document


@pytest.fixture
def complex_doc(tmp_path):
    return build_complex(tmp_path / "complex.docx")


def rewrite(source, target, edits, *, omit=()):
    with ZipFile(source) as original, ZipFile(target, "w") as result:
        for item in original.infolist():
            if item.filename in omit:
                continue
            data = original.read(item)
            if item.filename in edits:
                data = edits[item.filename](data)
            result.writestr(item, data)


def edit_xml(data, action):
    root = parse_xml(data)
    action(root)
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def find(root, xpath):
    return root.xpath(xpath, namespaces=NS)[0]


def set_text(xpath, text):
    return lambda data: edit_xml(data, lambda root: setattr(find(root, xpath), "text", text))


def set_attr(xpath, key, value):
    return lambda data: edit_xml(data, lambda root: find(root, xpath).set(key, value))


def remove_element(xpath):
    def remove(root):
        element = find(root, xpath)
        element.getparent().remove(element)
    return lambda data: edit_xml(data, remove)


def assert_partition(report):
    assert len(report["expected_changes"]) + len(report["unexpected_changes"]) == len(report["changes"])
    assert all(item["expected"] for item in report["expected_changes"])
    assert all(not item["expected"] and item["risk"] == "high" for item in report["unexpected_changes"])
    assert report["valid"] == (not report["unexpected_changes"])
    assert report["word_rendering"] == {"status": "not_run", "verified": False}
    assert any(item["check_id"] == "word_rendering" for item in report["unsupported_checks"])


def test_complex_end_to_end_and_idempotence(complex_doc, tmp_path):
    original = complex_doc.read_bytes()
    reference = compare_documents(complex_doc, complex_doc, policy="strict")
    assert reference["valid"], reference["unexpected_changes"]
    for stage in ("before", "after"):
        assert all(item["status"] == "passed" for item in reference["package_validation"][stage]["checks"])
    inventory = reference["inventory"]["before"]
    assert inventory["zotero_fields"] == 2
    assert inventory["drawing_objects"] == 2 and inventory["embedded_media_parts"] == 1
    assert inventory["footnote_references"] == inventory["endnote_references"] == 1
    assert inventory["headers"] == inventory["footers"] == 2
    assert inventory["sections"] == 2 and inventory["revisions"] == 2
    assert inventory["comments"] == 1 and inventory["formulas"] == 1 and inventory["tables"] == 2
    formatted, second = tmp_path / "formatted.docx", tmp_path / "twice.docx"
    result = format_document(complex_doc, formatted, RuleSet(margin_cm=3))
    assert result["integrity"]["valid"] and result["change_count"] > 0
    assert result["integrity"]["inventory"]["before"] == result["integrity"]["inventory"]["after"]
    assert complex_doc.read_bytes() == original
    assert_partition(result["integrity"])
    repeated = format_document(formatted, second, RuleSet(margin_cm=3))
    assert repeated["change_count"] == 0
    assert repeated["integrity"]["changes"] == []
    with ZipFile(formatted) as first, ZipFile(second) as next_:
        assert all(first.read(name) == next_.read(name) for name in first.namelist())
    runner = CliRunner()
    for command in ("validate", "diff"):
        invocation = runner.invoke(app, [command, str(complex_doc), str(formatted), "--policy", "format"])
        assert invocation.exit_code == 0, invocation.output
        assert_partition(json.loads(invocation.output))
    # Real user-facing review flow on a package with real note relationships.
    reviewed = tmp_path / "reviewed.docx"
    review = review_manuscript(complex_doc, reviewed)
    assert review["integrity"]["valid"]
    assert_partition(review["integrity"])


@pytest.mark.parametrize("part,change,category", [
    ("word/document.xml", set_text("//w:instrText[contains(text(),'citationID')]", '{"citationID":"changed"}'), "zotero_field"),
    ("word/document.xml", set_text("//w:instrText[contains(text(),'ZOTERO_BIBL')]", " ADDIN ZOTERO_BIBL changed "), "zotero_field"),
    ("word/footnotes.xml", set_text("//w:footnote[@w:id='1']//w:t", "Changed footnote"), "footnote"),
    ("word/endnotes.xml", set_text("//w:endnote[@w:id='1']//w:t", "Changed endnote"), "endnote"),
    ("word/document.xml", remove_element("//w:footnoteReference"), "footnote_reference"),
    ("word/document.xml", remove_element("//w:endnoteReference"), "endnote_reference"),
    ("word/document.xml", remove_element("//w:pPr/w:sectPr"), "section"),
    ("word/document.xml", set_text("//w:del//w:delText", "Altered revision"), "revision"),
    ("word/document.xml", remove_element("//w:drawing"), "image"),
    ("word/footer1.xml", set_text("//w:t", "Changed footer"), "footer"),
])
def test_complex_regression_mutations(complex_doc, tmp_path, part, change, category):
    candidate = tmp_path / "changed.docx"
    rewrite(complex_doc, candidate, {part: change})
    report = compare_documents(complex_doc, candidate)
    assert not report["valid"]
    assert_partition(report)
    assert any(item["category"] == category for item in report["unexpected_changes"])
    result = CliRunner().invoke(app, ["validate", str(complex_doc), str(candidate)])
    assert result.exit_code == 1


def relationship_edit(action):
    return lambda data: edit_xml(data, action)


def rel_by_type(root, suffix):
    return next(item for item in root if item.get("Type", "").endswith("/" + suffix))


def duplicate_relationship(root):
    root.append(etree.fromstring(etree.tostring(root[0])))


def remove_jpeg_default(root):
    node = next(item for item in root if item.get("Extension") == "jpeg")
    root.remove(node)


def duplicate_type(root):
    root.append(etree.fromstring(etree.tostring(root[0])))


@pytest.mark.parametrize("part,change,check", [
    ("word/_rels/document.xml.rels", relationship_edit(lambda root: rel_by_type(root, "footnotes").set("Target", "missing.xml")), "relationships"),
    ("word/_rels/document.xml.rels", relationship_edit(duplicate_relationship), "relationships"),
    ("[Content_Types].xml", relationship_edit(remove_jpeg_default), "content_types"),
    ("[Content_Types].xml", relationship_edit(duplicate_type), "content_types"),
    ("word/document.xml", set_attr("//a:blip", "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed", "rIdMissing"), "relationship_references"),
    ("word/document.xml", set_attr("//w:footnoteReference", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}id", "999"), "note_references"),
    ("word/document.xml", remove_element("//w:fldChar[@w:fldCharType='end']"), "field_structure"),
    ("word/document.xml", remove_element("//w:bookmarkEnd"), "bookmark_pairs"),
    ("_rels/.rels", relationship_edit(lambda root: root.remove(rel_by_type(root, "officeDocument"))), "relationships"),
])
def test_unchanged_invalid_package_fails(complex_doc, tmp_path, part, change, check):
    candidate = tmp_path / "invalid.docx"
    rewrite(complex_doc, candidate, {part: change})
    report = compare_documents(candidate, candidate)
    assert not report["valid"], report
    assert_partition(report)
    assert any(item.get("check_id") == check and item["stage"] == "both" for item in report["unexpected_changes"])
    assert not report["package_validation"]["after"]["valid"]
    result = CliRunner().invoke(app, ["validate", str(candidate), str(candidate)])
    assert result.exit_code == 1


def test_invalid_section_relationship_and_malformed_xml(complex_doc, tmp_path):
    candidate = tmp_path / "wrong-section.docx"
    def wrong(root):
        header = find(root, "//w:headerReference")
        footer = find(root, "//w:footerReference")
        header.set(f"{{{NS['r']}}}id", footer.get(f"{{{NS['r']}}}id"))
    rewrite(complex_doc, candidate, {"word/document.xml": lambda data: edit_xml(data, wrong)})
    report = compare_documents(candidate, candidate)
    assert any(item.get("check_id") == "section_references" for item in report["unexpected_changes"])
    malformed = tmp_path / "malformed.docx"
    rewrite(complex_doc, malformed, {"word/settings.xml": lambda data: b"<broken"})
    report = compare_documents(malformed, malformed)
    assert not report["valid"]
    assert any(item.get("check_id") == "xml_well_formed" for item in report["unexpected_changes"])


def test_duplicate_zip_and_broken_document_reports(complex_doc, tmp_path):
    duplicate = tmp_path / "duplicate.docx"
    with ZipFile(complex_doc) as original, ZipFile(duplicate, "w") as output:
        for info in original.infolist():
            output.writestr(info, original.read(info))
        with pytest.warns(UserWarning, match="Duplicate"):
            output.writestr("word/document.xml", original.read("word/document.xml"))
    report = compare_documents(complex_doc, duplicate)
    assert not report["valid"] and report["comparison_status"] == "not_run"
    assert any(item.get("check_id") == "zip_container" for item in report["unexpected_changes"])
    malformed = tmp_path / "bad.docx"
    rewrite(complex_doc, malformed, {"word/document.xml": lambda data: b"<invalid"})
    report = compare_documents(complex_doc, malformed)
    assert not report["valid"]
    assert report["comparison_status"] == "not_run"
    assert report["package_validation"]["before"]["valid"]
    assert any(item.get("check_id") == "xml_well_formed" for item in report["unexpected_changes"])


def test_invalid_source_prevents_publication(complex_doc, tmp_path):
    broken = tmp_path / "broken.docx"
    rewrite(complex_doc, broken, {"word/_rels/document.xml.rels":
            relationship_edit(lambda root: rel_by_type(root, "footnotes").set("Target", "missing.xml"))})
    target = tmp_path / "unsafe.docx"
    with pytest.raises(IntegrityError) as error:
        format_document(broken, target, RuleSet())
    assert not target.exists()
    assert not error.value.report["valid"]


def test_report_unsupported_and_partial_checks(tmp_path):
    source = tmp_path / "tracked.docx"
    doc = Document()
    p = doc.add_paragraph()
    field_marker(p, "begin")
    instruction(p, " ADDIN ZOTERO_ITEM CSL_CITATION {} ")
    field_marker(p, "separate")
    p.add_run("Cached")
    field_marker(p, "end")
    ins = node("w:ins", id="1", author="Reviewer")
    for run in list(p._p):
        p._p.remove(run)
        ins.append(run)
    p._p.append(ins)
    doc.save(source)
    report = compare_documents(source, source)
    assert report["valid"]
    assert any(item["check_id"] == "field_structure" and item["status"] == "partial"
               for item in report["package_validation"]["after"]["checks"])
    assert any(item["check_id"] == "field_structure" and item["status"] == "not_run"
               for item in report["unsupported_checks"])
    for fmt in ("markdown", "html"):
        result = CliRunner().invoke(app, ["validate", str(source), str(source), "--format", fmt])
        assert result.exit_code == 0
        assert "word_rendering" in result.output and "not_run" in result.output

def test_ref_target_and_image_inventory(complex_doc, tmp_path):
    report = compare_documents(complex_doc, complex_doc)
    inventory = report["inventory"]["before"]
    assert inventory["image_instances"] == 2
    assert inventory["footnotes"] == inventory["endnotes"] == 1
    assert inventory["footnote_entries"] == inventory["endnote_entries"] == 3
    candidate = tmp_path / "bad-ref.docx"
    change = set_text("//w:instrText[contains(text(),'REF experiment')]", " REF nonexistent ")
    rewrite(complex_doc, candidate, {"word/document.xml": change})
    invalid = compare_documents(candidate, candidate)
    assert not invalid["valid"]
    assert any(item.get("check_id") == "cross_reference_targets" for item in invalid["unexpected_changes"])


def test_invalid_source_does_not_reach_review_adapter(complex_doc, tmp_path):
    candidate, output = tmp_path / "invalid.docx", tmp_path / "reviewed.docx"
    rewrite(complex_doc, candidate, {"word/_rels/document.xml.rels":
            relationship_edit(lambda root: rel_by_type(root, "footnotes").set("Target", "missing.xml"))})
    class NeverCalled:
        name = "mock"
        def review(self, context):
            raise AssertionError("Invalid package reached reviewer")
    with pytest.raises(IntegrityError) as caught:
        review_manuscript(candidate, output, adapter=NeverCalled())
    assert not output.exists()
    assert caught.value.report["comparison_status"] == "not_run"
    assert caught.value.report["published"] is False
    assert caught.value.report["package_validation"]["before"]["valid"] is False


def test_invalid_content_type_and_traversal(complex_doc, tmp_path):
    wrong = tmp_path / "wrong-type.docx"
    def malformed_mime(root):
        item = next(item for item in root if item.get("PartName") == "/word/footnotes.xml")
        item.set("ContentType", "invalid/ type")
    rewrite(complex_doc, wrong, {"[Content_Types].xml": lambda data: edit_xml(data, malformed_mime)})
    assert any(item.get("check_id") == "content_types" for item in compare_documents(wrong, wrong)["unexpected_changes"])
    traversal = tmp_path / "traversal.docx"
    rewrite(complex_doc, traversal, {"word/_rels/document.xml.rels":
            relationship_edit(lambda root: rel_by_type(root, "footnotes").set("Target", "../../word/footnotes.xml"))})
    assert any(item.get("check_id") == "relationships" for item in compare_documents(traversal, traversal)["unexpected_changes"])
