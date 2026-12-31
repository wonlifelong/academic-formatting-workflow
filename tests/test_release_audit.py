import json

import pytest
from docx import Document
from docx.oxml.ns import qn
from pydantic import ValidationError

from paperlint.formatting import build_plan
from paperlint.models import RuleSet
from paperlint.review_models import ProposedIssue
from paperlint.workflow import format_document


@pytest.mark.parametrize("extension", ["yaml", "json"])
def test_partial_profile_never_implies_other_edits(tmp_path, extension):
    doc = Document()
    doc.add_heading("Heading", 1)
    doc.add_paragraph("Keep original font and margins")
    path = tmp_path / "paper.docx"
    doc.save(path)
    rules = tmp_path / f"profile.{extension}"
    rules.write_text(json.dumps({"headings": {"1": {"alignment": "center"}}}))
    plan = build_plan(path, RuleSet.load(rules))
    assert [c["rule_id"] for c in plan.changes] == ["heading.alignment"]


def test_character_indent_is_not_zero(tmp_path):
    doc = Document()
    p = doc.add_paragraph("Body")
    p._p.get_or_add_pPr().get_or_add_ind().set(qn("w:firstLineChars"), "200")
    path = tmp_path / "paper.docx"
    doc.save(path)
    plan = build_plan(path, RuleSet(body={"first_line_indent_pt": 24}, page={}))
    assert not plan.changes
    assert any("Unknown effective" in item["reason"] for item in plan.skipped)


@pytest.mark.parametrize("field,value", [("start", False), ("end", "1"), ("confidence", True)])
def test_model_offsets_and_confidence_require_real_numbers(field, value):
    issue = {"paragraph_id": "p", "quote": "x", "start": 0, "end": 1, "issue_code": "overclaim"}
    issue[field] = value
    with pytest.raises(ValidationError):
        ProposedIssue.model_validate(issue)


def test_legacy_margin_cannot_collapse_print_area(tmp_path):
    doc = Document()
    doc.sections[0].page_width = 3600000
    path = tmp_path / "narrow.docx"
    doc.save(path)
    result = format_document(path, None, RuleSet(margin_cm=6), dry_run=True)
    assert not result["changes"]
    assert result["skipped"]

def test_field_middle_paragraph_protected_from_review_and_format(tmp_path):
    from docx.oxml import OxmlElement

    from paperlint.review import review_manuscript

    doc = Document()
    first = doc.add_paragraph()
    doc.add_paragraph("three replicates")
    last = doc.add_paragraph()
    for paragraph, kind in ((first, "begin"), (first, "separate"), (last, "end")):
        marker = OxmlElement("w:fldChar")
        marker.set(qn("w:fldCharType"), kind)
        paragraph.add_run()._r.append(marker)
        if kind == "begin":
            code = OxmlElement("w:instrText")
            code.text = " ADDIN ZOTERO_BIBL {} "
            paragraph.add_run()._r.append(code)
    path = tmp_path / "field.docx"
    doc.save(path)
    assert not build_plan(path, RuleSet(page={}, body={"alignment": "center"})).changes
    report = review_manuscript(path, tmp_path / "review.docx")
    assert report["comments_added"] == 0 and report["unlocated_count"] == 1


def test_malformed_model_response_does_not_echo_provider_data(monkeypatch):
    from paperlint.review_adapters import OpenAICompatibleReviewer
    from paperlint.review_models import ReviewContext

    monkeypatch.setenv("PAPERLINT_API_KEY", "dummy")
    monkeypatch.setenv("PAPERLINT_MODEL", "mock")
    adapter = OpenAICompatibleReviewer(enabled=True, transport=lambda _: {"choices": []})
    with pytest.raises(ValueError, match="Invalid review response schema"):
        adapter.review(ReviewContext(paragraphs=[]))


@pytest.mark.parametrize("value", ["body: null", "body: {space_before_pt: .inf}",
                                   "body: {}\nfont_size_pt: 11", "page: {}\nmargin_cm: 2"])
def test_ambiguous_or_nonfinite_file_rules_rejected(tmp_path, value):
    path = tmp_path / "profile.yaml"
    path.write_text(value)
    with pytest.raises(ValueError):
        RuleSet.load(path)


def test_chinese_prose_and_unit_boundaries(tmp_path):
    from paperlint.parser import parse_document
    from paperlint.rules import lint

    doc = Document()
    doc.add_paragraph("表明样品重30mg，编号A20mg。")
    path = tmp_path / "units.docx"
    doc.save(path)
    assert parse_document(path)["paragraphs"][0]["kind"] == "body"
    found = lint(path, RuleSet(unit_spacing="space"))
    assert [f.original_value for f in found if f.rule_id == "text.unit_spacing"] == ["30mg"]


@pytest.mark.parametrize("filename,text", [
    ("bad.json", '{"page":{"top_cm":1,"top_cm":2}}'),
    ("bad.yaml", 'headings: {1: {}, "1": {alignment: left}}'),
    ("bad.yaml", '? [body, page]\n: {}'),
])
def test_duplicate_or_invalid_mapping_keys(tmp_path, filename, text):
    path = tmp_path / filename
    path.write_text(text)
    with pytest.raises(ValueError):
        RuleSet.load(path)


def test_second_identical_quote_uses_exact_offset(tmp_path):
    from paperlint.review import review_manuscript

    doc = Document()
    p = doc.add_paragraph("😀same / ")
    p.add_run("sa").bold = True
    p.add_run("me.")
    path = tmp_path / "repeat.docx"
    doc.save(path)

    class Reviewer:
        name = "mock"

        def review(self, context):
            paragraph = context.paragraphs[0]
            start = paragraph.text.rindex("same")
            return [{"paragraph_id": paragraph.paragraph_id, "start": start, "end": start + 4,
                         "quote": "same", "issue_code": "overclaim"}]

    out = tmp_path / "result.docx"
    assert review_manuscript(path, out, adapter=Reviewer())["comments_added"] == 1
    marker = Document(out).paragraphs[0]._p.xpath("w:commentRangeStart")[0]
    assert "".join(marker.xpath("preceding-sibling::*[local-name()='r']/*[local-name()='t']/text()")) == "😀same / "


def test_private_output_failure_cleanup_and_exclusive_creation(tmp_path):
    from paperlint.local_output import private_output

    target = tmp_path / "draft.yaml"
    with pytest.raises(OSError, match="simulated"), private_output(target) as stream:
        stream.write("confidential")
        raise OSError("simulated write failure")
    assert not target.exists()
    target.write_text("existing")
    with pytest.raises(FileExistsError), private_output(target):
        pytest.fail("existing target opened")
    assert target.read_text() == "existing"
