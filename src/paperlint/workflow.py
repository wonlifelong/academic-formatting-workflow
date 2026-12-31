from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory

from .document import open_document
from .integrity import IntegrityError, require_integrity, require_valid_source
from .models import RuleSet
from .rules import lint


def save_verified(source: Path, output: Path, doc, *, new_comment_ids=()) -> dict:
    if output.suffix.lower() != ".docx":
        raise ValueError("Output must be .docx")
    if source.resolve() == output.resolve() or output.exists():
        raise ValueError("Output must be a new file")
    with TemporaryDirectory() as directory:
        temporary = Path(directory) / "result.docx"
        doc.save(temporary)
        try:
            result = require_integrity(source, temporary, policy="review", expected_comment_ids=new_comment_ids)
        except IntegrityError as error:
            error.report.update(after=str(output), published=False)
            raise
        result.update(after=str(output), published=True)
        with temporary.open("rb") as reader, output.open("xb") as writer:
            copyfileobj(reader, writer)
    return result


def format_document(source: Path, output: Path | None, rules: RuleSet, *, dry_run=False) -> dict:
    from .formatting import build_plan, write_plan
    require_valid_source(source, output or source.with_name(source.stem + ".formatted.docx"), policy="format")
    plan = build_plan(source, rules)
    result = plan.report()
    result["dry_run"] = dry_run
    result["before"] = [f.model_dump() for f in lint(source, rules)]
    if dry_run:
        return result
    if output is None:
        output = source.with_name(source.stem + ".formatted.docx")
    result["integrity"] = write_plan(source, output, plan)
    result["output"] = str(output)
    result["after"] = [f.model_dump() for f in lint(output, rules)]
    return result

def annotate(source: Path, output: Path, rules: RuleSet, suggestions=()) -> dict:
    require_valid_source(source, output, policy="review")
    doc = open_document(source)
    messages = {}
    for finding in lint(source, rules):
        if finding.paragraph_index is not None:
            messages.setdefault(finding.paragraph_index, []).append(
                f"{finding.rule}: {finding.message} (expected {finding.expected})"
            )
    for suggestion in suggestions:
        if suggestion.paragraph_index >= len(doc.paragraphs):
            raise ValueError("Suggestion paragraph index out of range")
        messages.setdefault(suggestion.paragraph_index, []).append(suggestion.message)
    new_ids = []
    from .comment_anchors import existing_ranges
    from .parser import parse_document
    protected = existing_ranges(doc)
    paragraphs = parse_document(source)["paragraphs"]
    skipped = []
    for index, notes in sorted(messages.items()):
        if paragraphs[index]["complex"] or index in protected:
            skipped.append(index)
            continue
        runs = doc.paragraphs[index].runs
        if runs:
            comment = doc.add_comment(runs, text="\n".join(notes), author="PaperLint", initials="PL")
            new_ids.append(comment.comment_id)
    return {"comments": len(new_ids), "skipped": skipped, "integrity": save_verified(source, output, doc, new_comment_ids=new_ids)}




