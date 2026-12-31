"""Read document stories and structural evidence directly from OPC XML."""
import re
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

from .styles import Styles, tag, val

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
      "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
      "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}


def parse_xml(data):
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))


def paragraph_text(node):
    return "".join(node.xpath(".//w:t/text() | .//m:t/text()", namespaces=NS))


def parse_fields(paragraph):
    result = []
    stack = []
    for node in paragraph.iter():
        if node.tag == tag("fldSimple"):
            code = val(node, "instr") or ""
            result.append({"instruction": code.strip(), "status": "identified" if code.strip() else "unknown"})
        elif node.tag == tag("fldChar"):
            kind = val(node, "fldCharType")
            if kind == "begin":
                stack.append({"instruction": "", "collecting": True})
            elif kind == "separate" and stack:
                stack[-1]["collecting"] = False
            elif kind == "end" and stack:
                item = stack.pop()
                code = item["instruction"].strip()
                result.append({"instruction": code, "status": "identified" if code else "unknown"})
        elif node.tag == tag("instrText") and stack and stack[-1]["collecting"]:
            stack[-1]["instruction"] += node.text or ""
    for item in stack:
        result.append({"instruction": item["instruction"].strip(), "status": "needs_review"})
    return result


CAPTION = re.compile(r"^\s*(图|表|figure|fig\.?|table)\s*(\d+(?:[.\-–]\d+)*)?(?=\s|[.:：、]|$|[\u3400-\u9fff])", re.IGNORECASE)
ABSTRACT = re.compile(r"^(摘要|abstract)\s*[:：]?\s*$", re.IGNORECASE)
KEYWORDS = re.compile(r"^(关键词|关键字|key\s*words)\s*[:：]", re.IGNORECASE)
REFERENCES = re.compile(r"^(参考文献|references|bibliography)\s*[:：]?\s*$", re.IGNORECASE)


def classify(text, style, level):
    stripped = text.strip()
    name = (style or "").casefold()
    if ABSTRACT.fullmatch(stripped) or re.match(r"^(摘要|abstract)\s*[:：]", stripped, re.IGNORECASE):
        return "abstract"
    if KEYWORDS.match(stripped):
        return "keywords"
    if REFERENCES.fullmatch(stripped):
        return "references_heading"
    if level is not None:
        return "heading"
    if name in {"title", "标题"}:
        return "title"
    if "caption" in name or name in {"题注", "图题", "表题"}:
        return "caption"
    candidate = CAPTION.match(stripped)
    if candidate and candidate.group(2):
        return "caption_candidate"
    if not stripped:
        return "empty"
    return "unknown"


def parse_document(path: Path) -> dict:
    with ZipFile(path) as archive:
        names = set(archive.namelist())
        def read(name):
            return parse_xml(archive.read(name)) if name in names else None
        document = read("word/document.xml")
        if document is None:
            raise ValueError("Missing word/document.xml")
        styles_root = read("word/styles.xml")
        styles = Styles(styles_root if styles_root is not None else etree.Element(tag("styles")), read("word/theme/theme1.xml"))
        body = document.find("w:body", NS)
        if body is None:
            raise ValueError("Missing document body")
        result = {"paragraphs": [], "stories": [], "headings": [], "captions": [],
                  "table_items": [], "images": [], "section_items": [], "formulas": [],
                  "cross_references": [], "footnotes": [], "endnotes": [], "references": [],
                  "headers": [], "footers": [], "unknown": [],
                  "tables": 0, "sections": 0, "inline_shapes": 0}
        # Word fields can enclose entire blocks without any local marker.
        field_blocks = set()
        depth = 0
        for block in body:
            if depth:
                field_blocks.add(block)
            for marker in block.iter(tag("fldChar")):
                field_blocks.add(block)
                kind = val(marker, "fldCharType")
                if kind == "begin":
                    depth += 1
                elif kind == "end":
                    depth = max(0, depth - 1)
        direct = {node: i for i, node in enumerate(body.findall("w:p", NS))}
        context = "body"
        for part in ["word/document.xml"] + sorted(n for n in names if re.fullmatch(r"word/(?:header[^/]*|footer[^/]*|footnotes|endnotes)\.xml", n)):
            root = document if part == "word/document.xml" else read(part)
            story = {"part": part, "paragraphs": []}
            if "header" in part:
                result["headers"].append(part)
            elif "footer" in part:
                result["footers"].append(part)
            if part.endswith(("footnotes.xml", "endnotes.xml")):
                key = "footnotes" if part.endswith("footnotes.xml") else "endnotes"
                for note in root:
                    result[key].append({"id": val(note, "id"), "type": val(note, "type") or "normal",
                                        "text": paragraph_text(note)})
            tree = root.getroottree()
            for node in root.xpath(".//w:p", namespaces=NS):
                index = direct.get(node) if part == "word/document.xml" else None
                location = f"paragraph:{index}" if index is not None else f"{part}#{tree.getpath(node)}"
                text = paragraph_text(node)
                style = styles.style_name(node)
                level = styles.heading_level(node)
                kind = classify(text, style, level)
                status = "identified"
                if kind == "unknown":
                    if index is not None and context in {"abstract", "references"}:
                        kind = {"abstract": "abstract_body", "references": "reference_entry"}[context]
                        status = "needs_review"
                    elif index is not None and style and style.casefold() == "normal":
                        kind = "body"
                        status = "needs_review"
                    else:
                        status = "unknown"
                if index is not None:
                    if kind == "abstract":
                        context = "abstract"
                    elif kind in {"heading", "title", "keywords"}:
                        context = "body"
                    elif kind == "references_heading":
                        context = "references"
                runs = [{"index": j, "text": paragraph_text(r), "format": styles.run_format(node, r)}
                        for j, r in enumerate(node.xpath("./w:r | ./w:hyperlink/w:r | ./w:fldSimple/w:r | ./w:ins/w:r", namespaces=NS))]
                fields = parse_fields(node)
                complex_content = bool(node.xpath(".//m:oMath | .//w:drawing | .//w:object | .//w:fldChar | .//w:fldSimple | .//w:ins | .//w:del | .//w:hyperlink | .//w:sdt | .//w:footnoteReference | .//w:endnoteReference", namespaces=NS))
                item = {"index": index, "location": location, "part": part, "style": style,
                        "style_id": styles.style_id(node), "text": text, "kind": kind, "status": status,
                        "heading_level": level, "format": styles.paragraph_format(node),
                        "runs": runs, "fields": fields, "complex": complex_content or node in field_blocks, "in_field": node in field_blocks}
                story["paragraphs"].append(item)
                if index is not None:
                    result["paragraphs"].append(item)
                if level is not None:
                    result["headings"].append({"location": location, "index": index, "text": text, "level": level})
                if kind in {"caption", "caption_candidate"}:
                    match = CAPTION.match(text)
                    result["captions"].append({"index": index, "location": location, "text": text,
                        "type": ("figure" if match.group(1).lower().startswith(("图", "fig")) else "table") if match else None,
                        "number": match.group(2) if match else None,
                        "status": "identified" if match and match.group(2) and kind == "caption" else "needs_review"})
                if kind == "reference_entry":
                    result["references"].append({"location": location, "index": index, "text": text, "status": "needs_review"})
                if status == "unknown":
                    result["unknown"].append(location)
                for field in fields:
                    code = field["instruction"]
                    if re.match(r"^(REF|PAGEREF|NOTEREF|CITATION)\b", code, re.IGNORECASE):
                        result["cross_references"].append({"location": location, **field})
                for ref in node.xpath(".//w:footnoteReference | .//w:endnoteReference", namespaces=NS):
                    result.setdefault("note_references", []).append({
                        "location": location, "kind": etree.QName(ref).localname, "id": val(ref, "id")})
                for math in node.xpath(".//m:oMath", namespaces=NS):
                    result["formulas"].append({"location": location, "text": paragraph_text(math), "format": "OMML"})
                for drawing in node.xpath(".//w:drawing | .//w:pict", namespaces=NS):
                    links = drawing.xpath(".//a:blip/@r:embed | .//a:blip/@r:link | .//c:chart/@r:id", namespaces=NS)
                    result["images"].append({"location": location, "part": part, "relationship_ids": links,
                        "kind": "chart" if drawing.xpath(".//c:chart", namespaces=NS) else "drawing",
                        "status": "identified" if links else "unknown"})
                    result["inline_shapes"] += len(drawing.xpath(".//wp:inline", namespaces=NS))
            for table in root.xpath(".//w:tbl", namespaces=NS):
                rows = table.findall("w:tr", NS)
                result["table_items"].append({"location": f"{part}#{tree.getpath(table)}", "part": part,
                    "rows": [[paragraph_text(cell) for cell in row.findall("w:tc", NS)] for row in rows]})
            result["stories"].append(story)
        for index, sec in enumerate(document.xpath(".//w:sectPr", namespaces=NS)):
            margins = sec.find("w:pgMar", NS)
            result["section_items"].append({"index": index,
                "location": f"section:{index}", "break_type": val(sec.find("w:type", NS)) or "nextPage",
                "margins_cm": {side: int(val(margins, side))*2.54/1440 if val(margins, side) is not None else None
                               for side in ("top", "bottom", "left", "right")},
                "header_refs": sec.xpath("w:headerReference/@r:id", namespaces=NS),
                "footer_refs": sec.xpath("w:footerReference/@r:id", namespaces=NS)})
        result.setdefault("note_references", [])
        result["tables"] = len(result["table_items"])
        result["sections"] = len(result["section_items"])
        return result

