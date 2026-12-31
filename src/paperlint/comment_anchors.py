"""Precise native Word comment range anchoring."""
from copy import deepcopy
from dataclasses import dataclass

from docx.oxml.ns import qn
from docx.text.run import Run

from .review_models import ProposedIssue, paragraph_id

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


@dataclass
class Span:
    run: Run
    start: int
    end: int


def locate(paragraph, issue: ProposedIssue, index: int):
    text = paragraph.text
    if paragraph_id(index, text) != issue.paragraph_id:
        raise ValueError("Paragraph identity or text changed")
    if issue.end > len(text) or text[issue.start:issue.end] != issue.quote:
        raise ValueError("Quote does not match the exact offsets")
    if not issue.quote.strip():
        raise ValueError("Whitespace-only range")
    allowed = {qn("w:pPr"), qn("w:r"), qn("w:bookmarkStart"), qn("w:bookmarkEnd"),
               qn("w:commentRangeStart"), qn("w:commentRangeEnd")}
    if any(child.tag not in allowed for child in paragraph._p):
        raise ValueError("Unsupported paragraph content")
    spans = []
    offset = 0
    for run in paragraph.runs:
        value = run.text
        end = offset + len(value)
        if value and offset < issue.end and end > issue.start:
            payload = [child for child in run._r if child.tag != qn("w:rPr")]
            if len(payload) != 1 or payload[0].tag != qn("w:t"):
                raise ValueError("Range intersects unsupported run content")
            if run._r.xpath("w:rPr/w:rPrChange"):
                raise ValueError("Range intersects tracked formatting")
            spans.append(Span(run, offset, end))
        offset = end
    if offset != len(text) or not spans:
        raise ValueError("Text cannot be mapped to supported runs")
    for run in paragraph.runs:
        if any(child.tag not in {qn("w:rPr"), qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:commentReference")} for child in run._r):
            raise ValueError("Unsupported field, drawing or other run content")
    return spans


def split_run(run, offset):
    """Split a simple w:t while copying its original run properties and attributes."""
    text = run.text
    if not 0 < offset < len(text):
        raise ValueError("Invalid run split boundary")
    right = deepcopy(run._r)
    left_text = run._r.find(qn("w:t"))
    right_text = right.find(qn("w:t"))
    for node, value in ((left_text, text[:offset]), (right_text, text[offset:])):
        node.text = value
        if value[:1].isspace() or value[-1:].isspace():
            node.set(XML_SPACE, "preserve")
    run._r.addnext(right)
    return Run(right, run._parent)


def anchor(doc, paragraph, issue, index, message):
    spans = locate(paragraph, issue, index)
    first, last = spans[0], spans[-1]
    # Split the end first, preserving the first-run offsets even for a single-run selection.
    if issue.end < last.end:
        split_run(last.run, issue.end - last.start)
    first_run = first.run
    last_run = last.run
    if issue.start > first.start:
        first_run = split_run(first.run, issue.start - first.start)
        if first.run._r is last.run._r:
            last_run = first_run
    selected = []
    active = False
    for run in paragraph.runs:
        if run._r is first_run._r:
            active = True
        if active:
            selected.append(run)
        if run._r is last_run._r:
            break
    if "".join(run.text for run in selected) != issue.quote:
        raise RuntimeError("Internal anchor verification failed")
    return doc.add_comment(selected, text=message, author="PaperLint", initials="PL")


def existing_ranges(doc):
    """Map existing comment ranges within top-level paragraphs, including cross-paragraph ranges."""
    active = set()
    ranges = {}
    for index, paragraph in enumerate(doc.paragraphs):
        offset = 0
        starts = {identifier: 0 for identifier in active}
        for node in paragraph._p:
            if node.tag == qn("w:commentRangeStart"):
                identifier = node.get(qn("w:id"))
                active.add(identifier)
                starts[identifier] = offset
            elif node.tag == qn("w:commentRangeEnd"):
                identifier = node.get(qn("w:id"))
                begin = starts.pop(identifier, 0)
                ranges.setdefault(index, []).append((begin, offset))
                active.discard(identifier)
            elif node.tag == qn("w:r"):
                offset += len(Run(node, paragraph).text)
            elif node.tag == qn("w:hyperlink"):
                offset += len("".join(node.xpath(".//w:t/text()")))
        for identifier in active:
            ranges.setdefault(index, []).append((starts.get(identifier, 0), len(paragraph.text)))
    return ranges
