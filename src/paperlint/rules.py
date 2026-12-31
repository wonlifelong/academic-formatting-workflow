import re
from collections import defaultdict
from pathlib import Path

from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from .document import inspect_document
from .models import Finding, RuleSet

CJK = r"[\u3400-\u9fff]"
UNIT = re.compile(r"(?<![A-Za-z0-9_.])([+-]?\d+(?:\.\d+)?)([ \u00a0\u202f]*)(kg|mg|µg|μg|g|km|cm|mm|µm|μm|nm|mL|ml|L|m|s|ms|h|Hz|kHz|MPa|Pa|°C)(?![A-Za-z])")
ABBR = re.compile(r"\b[A-Z][A-Z0-9]{1,7}\b")
CITATION = re.compile(r"\[\s*(\d+(?:\s*[-–,，]\s*\d+)*)\s*\]")
REFERENCE = re.compile(r"^\s*\[(\d+)\]")


def eligible(paragraph, rules: RuleSet) -> bool:
    return (paragraph.style.name == rules.body_style and bool(paragraph.text.strip())
        and all(child.tag in {qn("w:pPr"), qn("w:r")} for child in paragraph._p)
        and all(child.tag in {qn("w:rPr"), qn("w:t"), qn("w:tab"), qn("w:br")}
                for run in paragraph.runs for child in run._r))


def finding(rule, item, actual, expected, suggestion, *, candidate=False, unknown=False, fix=False):
    return Finding(rule_id=rule, location=item["location"], paragraph_index=item.get("index"),
                   original_value=actual, expected_value=expected, suggestion=suggestion,
                   confidence=0.4 if unknown else 0.65 if candidate else 1,
                   status="unknown" if unknown else "needs_review" if candidate else "confirmed",
                   severity="info" if unknown else "warning",
                   autofixable=fix and not (candidate or unknown))


def compare(rule, item, actual, expected, *, fix=False, tolerance=0.01):
    if expected is None:
        return None
    equal = abs(actual - expected) <= tolerance if isinstance(actual, (int, float)) and isinstance(expected, (int, float)) else actual == expected
    if equal:
        return None
    return finding(rule, item, actual, expected, "Review effective formatting against the configured rule.",
                   unknown=actual is None, fix=fix)


def format_findings(parsed, rules):
    for item in parsed["paragraphs"]:
        if item["style"] != rules.body_style or item["kind"] not in {"body", "unknown"}:
            continue
        if not item["text"].strip():
            continue
        fmt = item["format"]
        can_fix = not item["complex"]
        for attr in ("line_spacing", "space_before_pt", "space_after_pt", "first_line_indent_pt", "alignment"):
            expected = getattr(rules, attr)
            if expected == "justify":
                expected = "both"
            issue = compare(f"body.{attr}", item, fmt[attr], expected,
                            fix=can_fix and attr == "line_spacing")
            if issue:
                yield issue
        for run in item["runs"]:
            text = run["text"]
            if not text:
                continue
            loc = {**item, "location": f"{item['location']}/run:{run['index']}"}
            fmt = run["format"]
            for attr in ("font_size_pt", "font_name", "east_asia_font"):
                if attr == "east_asia_font" and not re.search(CJK, text):
                    continue
                if attr == "font_name" and not re.search(r"[A-Za-z0-9]", text):
                    continue
                issue = compare(f"body.{attr}", loc, fmt[attr], getattr(rules, attr),
                                fix=can_fix and attr == "font_size_pt")
                if issue:
                    yield issue
    for section in parsed["section_items"]:
        for side, actual in section["margins_cm"].items():
            issue = compare(f"page.margin.{side}", section, actual, rules.margin_cm, fix=True)
            if issue:
                yield issue


def structure_findings(parsed, rules):
    previous = 0
    for heading in parsed["headings"]:
        if heading["index"] is None:
            continue
        level = heading["level"]
        if level > previous + 1:
            yield finding("heading.level_jump", heading, level, previous + 1,
                          "Review skipped heading levels.")
        previous = level
    groups = defaultdict(list)
    for item in parsed["captions"]:
        if item["index"] is None:
            continue
        if not item["number"] or not item["type"]:
            yield finding("caption.number_unknown", item, item["text"], "Explicit figure/table number",
                          "Review caption label or field.", candidate=True)
            continue
        groups[item["type"]].append(item)
    for kind, objects in (
        ("figure", [obj for obj in parsed["images"] if obj["part"] == "word/document.xml"]),
        ("table", [obj for obj in parsed["table_items"] if obj["part"] == "word/document.xml"]),
    ):
        caption_count = len(groups[kind])
        if len(objects) > caption_count:
            yield finding("caption.possibly_missing", objects[0], caption_count, len(objects),
                          f"Review {kind} caption coverage; grouped objects and decorative images may share or omit captions.",
                          candidate=True)
    for kind, entries in groups.items():
        seen = set()
        expected = rules.caption_start
        for item in entries:
            number = item["number"]
            if number in seen:
                yield finding("caption.duplicate", item, number, "Unique number",
                              f"Review duplicate {kind} number.", candidate=item["status"] != "identified")
            seen.add(number)
            if not number.isdecimal():
                yield finding("caption.sequence_unknown", item, number, "Configured numbering scheme",
                              "Review chapter-based or composite numbering.", unknown=True)
                continue
            actual = int(number)
            if actual != expected:
                yield finding("caption.discontinuous", item, actual, expected,
                              f"Review {kind} numbering sequence.", candidate=item["status"] != "identified")
            expected = actual + 1


def candidate_findings(parsed, rules):
    body = [p for p in parsed["paragraphs"] if p["kind"] in {"body", "unknown", "abstract", "abstract_body"} and not p["complex"]]
    units = {}
    abbreviations = set(rules.abbreviation_allowlist)
    cited = defaultdict(list)
    for item in body:
        text = item["text"]
        if re.search(CJK + r"[,;:!?](?=\s*" + CJK + ")", text):
            yield finding("text.punctuation_mixed", item, text, "Consistent Chinese punctuation",
                          "Review ASCII punctuation between Chinese characters.", candidate=True)
        for match in UNIT.finditer(text):
            unit = match.group(3)
            style = "space" if match.group(2) else "none"
            expected = units.setdefault(unit, style) if rules.unit_spacing == "consistent" else rules.unit_spacing
            if style != expected:
                yield finding("text.unit_spacing", item, match.group(), f"{match.group(1)}{' ' if expected == 'space' else ''}{unit}",
                              "Review spacing between number and unit.", candidate=True)
        for match in ABBR.finditer(text):
            token = match.group()
            if token in abbreviations:
                continue
            abbreviations.add(token)
            prefix = text[:match.start()]
            # Parenthesized acronym after a possible expansion, or acronym followed by an expansion.
            if re.search(r"(?:[A-Za-z][\w-]*\s+){1,}[A-Za-z][\w-]*\s*[（(]\s*$", prefix) or re.search(CJK + r"{2,}\s*[（(]\s*$", prefix):
                continue
            if re.match(r"\s*[（(]\s*[A-Za-z\u3400-\u9fff]", text[match.end():]):
                continue
            yield finding("text.abbreviation_first_use", item, token, "Definition at first use",
                          "Check whether the abbreviation requires definition.", candidate=True)
        for match in CITATION.finditer(text):
            for token in re.split(r"[,，]", match.group(1)):
                bounds = re.split(r"[-–]", token.strip())
                if len(bounds) == 2 and 0 <= int(bounds[1]) - int(bounds[0]) <= 1000:
                    numbers = range(int(bounds[0]), int(bounds[1]) + 1)
                elif len(bounds) == 1:
                    numbers = [int(bounds[0])]
                else:
                    continue
                for number in numbers:
                    cited[number].append(item)
    entries = {}
    for item in parsed["references"]:
        match = REFERENCE.match(item["text"])
        if match:
            number = int(match.group(1))
            if number in entries:
                yield finding("reference.duplicate", item, number, "Unique reference number",
                              "Review duplicate reference entry.", candidate=True)
            entries[number] = item
    if not entries:
        if cited:
            yield finding("reference.scheme_unknown", next(iter(cited.values()))[0], None, "Identifiable numbered bibliography",
                          "Verify citation style and bibliography manually.", unknown=True)
        return
    for number, locations in cited.items():
        if number not in entries:
            yield finding("reference.citation_missing", locations[0], number, "Matching reference entry",
                          "Review cited reference number.", candidate=True)
    for number, item in entries.items():
        if number not in cited:
            yield finding("reference.uncited", item, number, "Matching body citation",
                          "Check whether this entry is cited elsewhere or via a field.", candidate=True)


def lint(path: Path, rules: RuleSet) -> list[Finding]:
    parsed = inspect_document(path)
    from .formatting import build_plan
    plan = build_plan(path, rules)
    findings = [Finding.model_validate({key: value for key, value in change.items()
                                       if key in Finding.model_fields})
                for change in plan.changes]
    for change, item in zip(plan.changes, findings):
        match = re.match(r"paragraph:(\d+)", change["location"])
        if match:
            item.paragraph_index = int(match.group(1))
    findings.extend(Finding(rule_id="format.skipped", severity="info", location=item["location"],
                            suggestion=item["reason"], confidence=1, status="needs_review")
                    for item in plan.skipped)
    findings.extend(structure_findings(parsed, rules))
    if rules.check_candidates:
        findings.extend(candidate_findings(parsed, rules))
    return findings


def apply_format(doc, rules: RuleSet, body_indices=None):
    for index, paragraph in enumerate(doc.paragraphs):
        if (body_indices is None or index in body_indices) and eligible(paragraph, rules):
            paragraph.paragraph_format.line_spacing = rules.line_spacing
            for run in paragraph.runs:
                if run.text:
                    run.font.size = Pt(rules.font_size_pt)
    for section in doc.sections:
        for side in ("top", "bottom", "left", "right"):
            setattr(section, f"{side}_margin", Cm(rules.margin_cm))

