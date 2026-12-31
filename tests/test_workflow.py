import pytest
from docx import Document
from docx.shared import Pt
from typer.testing import CliRunner

from paperlint.cli import app
from paperlint.document import inspect_document, verify
from paperlint.models import RuleSet, SemanticSuggestion
from paperlint.rules import lint
from paperlint.workflow import annotate, format_document


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "original.docx"
    doc = Document()
    doc.add_paragraph("Result: 42").runs[0].font.size = Pt(9)
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "0.05"
    doc.save(path)
    return path


def test_format(source, tmp_path):
    original = source.read_bytes()
    output = tmp_path / "formatted.docx"
    result = format_document(source, output, RuleSet())
    assert result["before"] and not any(f["autofixable"] for f in result["after"])
    assert any(f["rule_id"] == "caption.possibly_missing" for f in result["after"])
    assert result["integrity"]["valid"]
    assert source.read_bytes() == original
    assert Document(output).tables[0].cell(0, 0).text == "0.05"


def test_comments(source, tmp_path):
    output = tmp_path / "review.docx"
    result = annotate(source, output, RuleSet(), [SemanticSuggestion(paragraph_index=0, message="Clarify.")])
    assert result["comments"] == 1
    assert "Clarify." in next(iter(Document(output).comments)).text
    assert verify(source, output)["valid"]


def test_changed_text(source, tmp_path):
    output = tmp_path / "changed.docx"
    doc = Document(source)
    doc.paragraphs[0].runs[0].text = "Result: 43"
    doc.save(output)
    assert not verify(source, output)["valid"]


def test_no_overwrite(source):
    with pytest.raises(ValueError):
        format_document(source, source, RuleSet())


def test_cli(source):
    runner = CliRunner()
    assert runner.invoke(app, ["inspect", str(source)]).exit_code == 0
    assert runner.invoke(app, ["lint", str(source)]).exit_code == 1
    assert inspect_document(source)["tables"] == 1
    assert lint(source, RuleSet())

