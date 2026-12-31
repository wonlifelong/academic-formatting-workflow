"""Plan and apply local, explicitly allowlisted OOXML formatting changes."""
import re
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

from .models import PageRule, RuleSet
from .parser import NS, parse_document, parse_xml
from .styles import tag, val

WORD_PART = "word/document.xml"
P_ORDER = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
           "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
           "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
           "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap",
           "jc", "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange"]
R_ORDER = ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike",
           "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden",
           "color", "spacing", "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect",
           "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath", "rPrChange"]
S_ORDER = ["headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
           "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols", "formProt", "vAlign", "noEndnote",
           "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings", "sectPrChange"]
T_ORDER = ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
           "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription", "tblPrChange"]
ORDERS = {"pPr": P_ORDER, "rPr": R_ORDER, "sectPr": S_ORDER, "tblPr": T_ORDER,
          "tblBorders": ["top", "left", "bottom", "right", "insideH", "insideV"]}


def local(node):
    return etree.QName(node).localname


def child(parent, name):
    node = parent.find(tag(name))
    if node is not None:
        return node
    node = etree.Element(tag(name))
    order = ORDERS.get(local(parent), [])
    if name in order:
        target = order.index(name)
        for i, existing in enumerate(parent):
            other = local(existing)
            if other in order and order.index(other) > target:
                parent.insert(i, node)
                return node
    if name in {"pPr", "rPr", "tblPr"}:
        parent.insert(0, node)
    else:
        parent.append(node)
    return node


@dataclass
class Plan:
    root: etree._Element
    changes: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)

    def skip(self, location, reason):
        self.skipped.append({"location": location, "reason": reason, "status": "needs_review"})

    def set(self, owner, path, attrs, location, rule, original, expected):
        existing = owner
        for name in path:
            existing = existing.find(tag(name)) if existing is not None else None
        before = {key: val(existing, key) for key in attrs}
        if before == attrs:
            return
        node = owner
        for name in path:
            node = child(node, name)
        for key, value in attrs.items():
            if value is None:
                node.attrib.pop(tag(key), None)
            else:
                node.set(tag(key), value)
        self.changes.append({"rule_id": rule, "location": location, "original_value": original,
                             "expected_value": expected, "xml_path": "/".join(path),
                             "attributes_before": before, "attributes_after": attrs,
                             "severity": "warning", "confidence": 1, "autofixable": True,
                             "suggestion": "Apply configured local formatting."})

    def report(self):
        return {"changes": self.changes, "skipped": self.skipped, "change_count": len(self.changes)}


def close(actual, expected, tolerance=0.01):
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return abs(actual - expected) <= tolerance
    return actual == expected


def paragraph(plan, node, item, profile):
    location = item["location"]
    allowed = {tag("pPr"), tag("r"), tag("bookmarkStart"), tag("bookmarkEnd"),
               tag("commentRangeStart"), tag("commentRangeEnd")}
    if any(ch.tag not in allowed for ch in node) or node.xpath(".//w:pPrChange | .//w:rPrChange | .//w:numPr | .//w:sectPr", namespaces=NS):
        plan.skip(location, "Complex paragraph, numbering, revision or section properties")
        return
    prefix = item["kind"] if item["kind"] not in {"unknown", "body"} else "body"
    fmt = item["format"]
    for attr, path, key, scale in (
        ("line_spacing", ["pPr", "spacing"], "line", 240),
        ("space_before_pt", ["pPr", "spacing"], "before", 20),
        ("space_after_pt", ["pPr", "spacing"], "after", 20),
        ("first_line_indent_pt", ["pPr", "ind"], "firstLine", 20),
        ("alignment", ["pPr", "jc"], "val", None),
    ):
        target = getattr(profile, attr)
        if target is None:
            continue
        if attr == "alignment" and target == "justify":
            target = "both"
        actual = fmt[attr]
        if close(actual, target, 0.025 if scale == 20 else 0.002 if scale == 240 else 0.01):
            continue
        attrs = {key: str(round(target * scale)) if scale else target}
        if attr == "line_spacing":
            attrs["lineRule"] = "auto"
        if attr in {"space_before_pt", "space_after_pt"}:
            attrs[key + "Autospacing"] = "0"
            attrs[key + "Lines"] = None
        if attr == "first_line_indent_pt":
            attrs = {"firstLine": str(round(target*20)) if target >= 0 else None,
                     "hanging": str(round(-target*20)) if target < 0 else None,
                     "firstLineChars": None, "hangingChars": None}
        # An indeterminate inherited character/line-based value cannot safely be replaced.
        if actual is None and attr in {"first_line_indent_pt", "space_before_pt", "space_after_pt"}:
            plan.skip(location, f"Unknown effective {attr}")
            continue
        plan.set(node, path, attrs, location, f"{prefix}.{attr}", actual, target)
    runs = node.findall("w:r", NS)
    # Parser run indices agree with direct runs in the supported paragraph subset.
    for run, record in zip(runs, item["runs"]):
        location = f"{item['location']}/run:{record['index']}"
        text = record["text"]
        if not text:
            continue
        if any(ch.tag not in {tag("rPr"), tag("t"), tag("tab"), tag("br")} for ch in run):
            plan.skip(location, "Complex run content")
            continue
        if re.search(r"[\u0590-\u08ff]", text) or run.xpath("w:rPr/w:rtl | w:rPr/w:cs", namespaces=NS):
            plan.skip(location, "Complex-script font selection")
            continue
        fmt = record["format"]
        target = profile.font_size_pt
        if target is not None and not close(fmt["font_size_pt"], target):
            plan.set(run, ["rPr", "sz"], {"val": str(round(target*2))}, location,
                     f"{prefix}.font_size_pt", fmt["font_size_pt"], target)
        for attr, keys, current in (
            ("font_name", ("ascii", "hAnsi"), (fmt["font_name"], fmt["hansi_font"])),
            ("east_asia_font", ("eastAsia",), (fmt["east_asia_font"],)),
        ):
            target = getattr(profile, attr)
            if target is None or all(value == target for value in current):
                continue
            attrs = {key: target for key in keys}
            attrs.update({key + "Theme": None for key in keys})
            plan.set(run, ["rPr", "rFonts"], attrs, location, f"{prefix}.{attr}",
                     ", ".join(value or "unknown" for value in current), target)


def twips(cm):
    return str(round(cm * 1440 / 2.54))


def section(plan, node, index, rules):
    loc = f"section:{index}"
    if node.xpath("w:sectPrChange", namespaces=NS):
        plan.skip(loc, "Tracked section properties")
        return
    page = rules.page or PageRule(**{side + "_cm": rules.margin_cm for side in ("left", "right", "top", "bottom")})
    size = node.find("w:pgSz", NS)
    margins = node.find("w:pgMar", NS)
    if not page.model_dump(exclude_none=True):
        return
    if size is None or margins is None:
        plan.skip(loc, "Missing page-size or margin element")
        return
    for dimension, key, sides in (("width_cm", "w", ("left", "right")),
                                   ("height_cm", "h", ("top", "bottom"))):
        target = getattr(page, dimension)
        width = int(twips(target)) if target is not None else int(val(size, key) or "0")
        values = [int(twips(getattr(page, side + "_cm"))) if getattr(page, side + "_cm") is not None
                  else int(val(margins, side) or "0") for side in sides]
        if width <= sum(values):
            plan.skip(loc, "Requested margins leave no printable page area")
            return

    for side in ("top", "bottom", "left", "right"):
        target = getattr(page, f"{side}_cm")
        if target is None:
            continue
        actual = val(node.find("w:pgMar", NS), side)
        actual_cm = int(actual)*2.54/1440 if actual is not None else None
        if close(actual_cm, target):
            continue
        plan.set(node, ["pgMar"], {side: twips(target)}, loc, f"page.margin.{side}", actual_cm, target)
    for attr, key in (("width_cm", "w"), ("height_cm", "h")):
        target = getattr(page, attr)
        if target is None:
            continue
        actual = val(size, key)
        actual_cm = int(actual)*2.54/1440 if actual is not None else None
        if not close(actual_cm, target):
            plan.set(node, ["pgSz"], {key: twips(target)}, loc, f"page.{attr}", actual_cm, target)
    if page.width_cm is not None and page.height_cm is not None:
        orientation = "landscape" if page.width_cm > page.height_cm else "portrait"
        if (val(size, "orient") or "portrait") != orientation:
            plan.set(node, ["pgSz"], {"orient": orientation}, loc, "page.orientation", val(size, "orient"), orientation)


def table(plan, node, index, profile):
    location = f"table:{index}"
    if node.xpath(".//w:tblPrChange | .//w:tcPrChange | .//w:trPrChange | .//w:tcBorders | .//w:tblpPr | .//w:tbl", namespaces=NS):
        plan.skip(location, "Nested, floating, revision or cell-border overrides")
        return
    props = node.find("w:tblPr", NS)
    if profile.alignment is not None:
        raw = val(props.find("w:jc", NS)) if props is not None else None
        plan.set(node, ["tblPr", "jc"], {"val": profile.alignment}, location, "table.alignment", raw, profile.alignment)
    if profile.border is not None:
        existing = props.find("w:tblBorders", NS) if props is not None else None
        if existing is not None and any(any(etree.QName(key).localname not in {"val", "sz", "space", "color"}
                                            for key in edge.attrib) for edge in existing):
            plan.skip(location, "Existing advanced table-border attributes")
            return
        for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
            attrs = {"val": profile.border}
            if profile.border == "single":
                attrs.update({"sz": str(round(profile.border_width_pt*8)), "color": "auto", "space": "0"})
            else:
                attrs.update({"sz": None, "color": None, "space": None})
            edge = existing.find(tag(name)) if existing is not None else None
            original = val(edge)
            plan.set(node, ["tblPr", "tblBorders", name], attrs, location, f"table.border.{name}", original, profile.border)


def build_plan(source: Path, rules: RuleSet) -> Plan:
    parsed = parse_document(source)
    with ZipFile(source) as archive:
        root = parse_xml(archive.read(WORD_PART))
        if any(name.startswith("_xmlsignatures/") for name in archive.namelist()):
            plan = Plan(root)
            plan.skip("package", "Digitally signed package")
            return plan
    plan = Plan(root)
    nodes = root.findall("w:body/w:p", NS)
    for node, item in zip(nodes, parsed["paragraphs"]):
        profile = rules.paragraph_rule(item)
        if profile is None:
            if item["kind"] == "caption_candidate" and rules.caption:
                plan.skip(item["location"], "Caption candidate lacks explicit caption style")
            if item["status"] == "unknown" and item["style"] != rules.body_style:
                plan.skip(item["location"], "Unknown paragraph role")
            continue
        if item["complex"]:
            plan.skip(item["location"], "Contains field, formula, hyperlink, drawing, note or revision")
            continue
        paragraph(plan, node, item, profile)
    for index, node in enumerate(root.xpath(".//w:sectPr[not(ancestor::w:sectPrChange)]", namespaces=NS)):
        section(plan, node, index, rules)
    if rules.table:
        for index, node in enumerate(root.xpath("w:body/w:tbl", namespaces=NS)):
            table(plan, node, index, rules.table)
    return plan


def write_plan(source, output, plan):
    from .integrity import IntegrityError, require_integrity
    if output.suffix.lower() != ".docx" or source.resolve() == output.resolve() or output.exists():
        raise ValueError("Output must be a new .docx file")
    with TemporaryDirectory() as tmp:
        temp = Path(tmp) / "formatted.docx"
        with ZipFile(source) as original, ZipFile(temp, "w") as result:
            result.comment = original.comment
            for info in original.infolist():
                payload = original.read(info)
                if info.filename == WORD_PART and plan.changes:
                    payload = etree.tostring(plan.root, encoding="UTF-8", xml_declaration=True, standalone=True)
                result.writestr(info, payload)
        try:
            integrity = require_integrity(source, temp, policy="format")
        except IntegrityError as error:
            error.report.update(after=str(output), published=False)
            raise
        integrity.update(after=str(output), published=True)
        with temp.open("rb") as reader, output.open("xb") as writer:
            copyfileobj(reader, writer)
    return integrity




