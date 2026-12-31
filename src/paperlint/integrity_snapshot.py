"""OOXML snapshots and stable, human-readable content locations."""
import re
from hashlib import sha256
from pathlib import PurePosixPath

from lxml import etree

from .field_inventory import category_for, field_stream
from .parser import NS, parse_fields, parse_xml
from .styles import tag, val

W = NS["w"]
DOC = "word/document.xml"
COMMENTS = "word/comments.xml"
REL = "word/_rels/document.xml.rels"
TYPES = "[Content_Types].xml"


def hash_bytes(data):
    return sha256(data).hexdigest()


def canonical(node):
    return etree.tostring(node, method="c14n")


def name(node):
    return etree.QName(node).localname


def location(part, node):
    pieces = []
    while node is not None:
        parent = node.getparent()
        if parent is None:
            index = 1
        else:
            index = 1 + sum(previous.tag == node.tag for previous in node.itersiblings(preceding=True))
        pieces.append(f"{name(node)}[{index}]")
        node = parent
    return part + "#/" + "/".join(reversed(pieces))


def paragraph_text(p):
    pieces = []
    for node in p.iter():
        if node is not p and next((ancestor for ancestor in node.iterancestors() if ancestor.tag == tag("p")), None) is not p:
            continue
        if node.tag in {tag("t"), tag("delText"), f"{{{NS['m']}}}t"}:
            pieces.append(node.text or "")
        elif node.tag == tag("tab"):
            pieces.append("\t")
        elif node.tag in {tag("br"), tag("cr")}:
            pieces.append("\n")
    return "".join(pieces)


def story_part(part):
    return part == DOC or bool(re.fullmatch(r"word/(?:header[^/]*|footer[^/]*|footnotes|endnotes)\.xml", part))


def relationships(archive, part):
    path = PurePosixPath(part)
    rel = str(path.parent / "_rels" / (path.name + ".rels"))
    if rel not in archive.namelist():
        return {}
    return {item.get("Id"): {"target": item.get("Target"), "mode": item.get("TargetMode", "Internal"),
                             "type": item.get("Type")} for item in parse_xml(archive.read(rel))}


def add_record(records, category, key, value):
    records[(category, key)] = value


def anchor_records(part, root, records):
    # Marker locations are text offsets, so ordinary Run splitting does not
    # move existing bookmarks or comments. All other structural data is
    # independently protected by XML comparison.
    counts = {}
    for p in root.xpath(".//w:p", namespaces=NS):
        offset = 0
        for node in p.iter():
            if node is not p:
                nearest = next((a for a in node.iterancestors() if a.tag == tag("p")), None)
                if nearest is not p:
                    continue
            if node.tag in {tag("t"), tag("delText"), f"{{{NS['m']}}}t"}:
                offset += len(node.text or "")
            elif node.tag in {tag("tab"), tag("br"), tag("cr")}:
                offset += 1
            elif node.tag in {tag("bookmarkStart"), tag("bookmarkEnd"),
                              tag("commentRangeStart"), tag("commentRangeEnd"), tag("commentReference")}:
                category = "bookmark" if name(node).startswith("bookmark") else "comment_anchor"
                key = f"{part}#{name(node)}:{val(node, 'id')}"
                counts[key] = counts.get(key, 0) + 1
                key += f":{counts[key]}"
                add_record(records, category, key,
                           {"paragraph": location(part, p), "offset": offset,
                            "id": val(node, "id"), "attributes": dict(node.attrib)})


def story_records(archive, part, root, records):
    rels = relationships(archive, part)
    in_references = False
    for p in root.xpath(".//w:p", namespaces=NS):
        key = location(part, p)
        text = paragraph_text(p)
        add_record(records, "text", key, text)
        if re.fullmatch(r"\s*(?:references|bibliography|参考文献)\s*[:：]?\s*", text, re.IGNORECASE):
            in_references = True
        elif in_references and re.fullmatch(r"\s*(?:appendix|附录|致谢|acknowledg[e]?ments?)\s*", text, re.IGNORECASE):
            in_references = False
        elif in_references and text.strip():
            add_record(records, "reference", key, text)
        citations = re.findall(r"\[\s*\d+(?:\s*[-–,，]\s*\d+)*\s*\]", text)
        if citations:
            add_record(records, "citation", key + "/numeric-citations", citations)
        fields = parse_fields(p)
        for i, field in enumerate(fields, 1):
            code = field["instruction"]
            category = "citation" if re.match(r"^(CITATION|BIBLIOGRAPHY|ADDIN)\b", code, re.IGNORECASE) else "cross_reference" if re.match(r"^(REF|PAGEREF|NOTEREF)\b", code, re.IGNORECASE) else "field"
            add_record(records, category, f"{key}/field[{i}]", field)
    for table in root.xpath(".//w:tbl", namespaces=NS):
        key = location(part, table)
        rows = table.findall("w:tr", NS)
        add_record(records, "table", key, {"rows": len(rows), "cells_per_row": [len(r.findall("w:tc", NS)) for r in rows]})
        for row_index, row in enumerate(rows, 1):
            for cell_index, cell in enumerate(row.findall("w:tc", NS), 1):
                cell_key = f"{key}/row[{row_index}]/cell[{cell_index}]"
                cell_text = [paragraph_text(p) for p in cell.findall("w:p", NS)]
                properties = cell.find("w:tcPr", NS)
                add_record(records, "table", cell_key, {"paragraphs": cell_text,
                           "grid_span": val(properties.find("w:gridSpan", NS)) if properties is not None else None,
                           "vertical_merge": val(properties.find("w:vMerge", NS)) if properties is not None else None})
    for math in root.xpath(".//m:oMath", namespaces=NS):
        add_record(records, "formula", location(part, math),
                   {"text": "".join(math.xpath(".//m:t/text()", namespaces=NS)),
                    "sha256": hash_bytes(canonical(math))})
    for drawing in root.xpath(".//w:drawing | .//w:pict | .//w:object", namespaces=NS):
        ids = set(drawing.xpath(".//@r:embed | .//@r:link | .//@r:id | .//@*[local-name()='relid']", namespaces=NS))
        image_count = len(drawing.xpath(".//a:blip | .//*[local-name()='imagedata' and namespace-uri()='urn:schemas-microsoft-com:vml']", namespaces=NS))
        add_record(records, "image", location(part, drawing),
                   {"image_instances": image_count, "relationships": {identifier: rels.get(identifier) for identifier in sorted(ids)},
                    "sha256": hash_bytes(canonical(drawing))})
    for link in root.xpath(".//w:hyperlink", namespaces=NS):
        identifier = link.get(f"{{{NS['r']}}}id")
        add_record(records, "hyperlink", location(part, link), {
            "text": "".join(link.xpath(".//w:t/text()", namespaces=NS)),
            "target": rels.get(identifier), "anchor": val(link, "anchor")})
    fields, _ = field_stream(root)
    for index, field in enumerate(fields, 1):
        add_record(records, category_for(field["instruction"]), f"{part}#field-stream[{index}]", field)
    for index, section in enumerate(root.xpath(".//w:sectPr", namespaces=NS), 1):
        add_record(records, "section", f"{part}#section[{index}]", {
            "break_type": val(section.find("w:type", NS)) or "nextPage",
            "headers": [dict(item.attrib) for item in section.findall("w:headerReference", NS)],
            "footers": [dict(item.attrib) for item in section.findall("w:footerReference", NS)],
        })
    if root.tag in {tag("hdr"), tag("ftr")}:
        add_record(records, "header" if root.tag == tag("hdr") else "footer", part,
                   [paragraph_text(p) for p in root.xpath(".//w:p", namespaces=NS)])
    for kind in ("footnote", "endnote"):
        for note in root.findall(tag(kind)):
            add_record(records, kind, f"{part}#{kind}:{val(note, 'id')}",
                       {"id": val(note, "id"), "type": val(note, "type"),
                        "paragraphs": [paragraph_text(p) for p in note.xpath(".//w:p", namespaces=NS)]})
        for p in root.xpath(".//w:p", namespaces=NS):
            refs = p.xpath(f".//w:{kind}Reference", namespaces=NS)
            for index, node in enumerate(refs, 1):
                add_record(records, kind + "_reference", f"{location(part, p)}/{kind}[{index}]", val(node, "id"))
    revision_tags = {"ins", "del", "moveFrom", "moveTo", "pPrChange", "rPrChange", "tblPrChange",
                     "tcPrChange", "trPrChange", "sectPrChange", "numberingChange",
                     "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd"}
    revision_qnames = {tag(item) for item in revision_tags}
    for index, node in enumerate((node for node in root.iter() if node.tag in revision_qnames), 1):
        add_record(records, "revision", f"{part}#revision[{index}]", {
            "type": name(node), "id": val(node, "id"), "author": val(node, "author"),
            "date": val(node, "date"), "sha256": hash_bytes(canonical(node))})
    anchor_records(part, root, records)


def snapshot(archive):
    records = {}
    xml = {}
    parts = {}
    names = [item.filename for item in archive.infolist() if not item.is_dir()]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate OOXML package entry")
    if DOC not in names or TYPES not in names:
        raise ValueError("Incomplete DOCX package")
    for part in sorted(names):
        data = archive.read(part)
        parts[part] = hash_bytes(data)
        if story_part(part) or part in {COMMENTS, "word/styles.xml", REL, TYPES} or part.endswith(".rels"):
            root = parse_xml(data)
            xml[part] = root
        if part.startswith("word/media/"):
            add_record(records, "image", part, {"sha256": parts[part], "bytes": len(data)})
        if part.endswith(".rels"):
            for item in xml[part]:
                identifier = item.get("Id")
                key = f"{part}#{identifier}"
                add_record(records, "relationship", key, dict(item.attrib))
        if part == DOC and (xml[part].tag != tag("document") or xml[part].find("w:body", NS) is None):
            raise ValueError("Missing Word document body")
        if story_part(part):
            story_records(archive, part, xml[part], records)
        elif part == COMMENTS:
            for index, comment in enumerate(xml[part], 1):
                identifier = val(comment, "id")
                add_record(records, "comment", f"{part}#{identifier}:{index}",
                           {"id": identifier, "author": val(comment, "author"),
                            "text": "\n".join(paragraph_text(p) for p in comment.xpath(".//w:p", namespaces=NS)),
                            "sha256": hash_bytes(canonical(comment))})
    return records, xml, parts



