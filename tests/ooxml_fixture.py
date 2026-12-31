"""Complex, synthetic DOCX fixtures with valid OPC part relationships."""
from base64 import b64decode
from io import BytesIO

from docx import Document
from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8foAAAAASUVORK5CYII=")


def node(element_name, text=None, **attrs):
    result = OxmlElement(element_name)
    if text is not None:
        result.text = text
    for key, value in attrs.items():
        result.set(qn("w:" + key), value)
    return result


def field_marker(p, type_):
    p.add_run()._r.append(node("w:fldChar", fldCharType=type_))


def instruction(p, text):
    item = node("w:instrText", text)
    item.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    p.add_run()._r.append(item)


def build_complex(path):
    doc = Document()
    doc.add_heading("Synthetic thesis regression fixture", 1)
    paragraph = doc.add_paragraph("Independent biological replicates were measured in triplicate.")
    paragraph.runs[0].font.size = Pt(9)
    p = doc.add_paragraph("Bookmark target")
    p._p.insert(0, node("w:bookmarkStart", id="9", name="experiment"))
    p._p.append(node("w:bookmarkEnd", id="9"))
    # Zotero-compatible field form with split instruction text and cached result.
    p = doc.add_paragraph("Evidence ")
    field_marker(p, "begin")
    instruction(p, " ADDIN ZOTERO_ITEM CSL_CITATION ")
    instruction(p, '{"citationID":"synthetic","citationItems":[{"id":42}],"properties":{}} ')
    field_marker(p, "separate")
    p.add_run("(Synthetic reference, 2026)")
    field_marker(p, "end")
    p = doc.add_paragraph("See ")
    field_marker(p, "begin")
    instruction(p, " REF experiment \\h ")
    field_marker(p, "separate")
    p.add_run("Bookmark target")
    field_marker(p, "end")
    # OMML and two drawing instances backed by a shared image part.
    p = doc.add_paragraph("Equation ")
    math = OxmlElement("m:oMath")
    mr = OxmlElement("m:r")
    mt = OxmlElement("m:t")
    mt.text = "x+1"
    mr.append(mt)
    math.append(mr)
    p._p.append(math)
    doc.add_picture(BytesIO(PNG))
    doc.add_picture(BytesIO(PNG))
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "0.05"
    table.cell(1, 0).merge(table.cell(1, 1)).text = "Merged data"
    table.cell(0, 1).add_table(rows=1, cols=1).cell(0, 0).text = "Nested cell"
    # Real note parts with content types and relationships, including separators.
    for kind, relation, content_type in (("footnote", RT.FOOTNOTES, CT.WML_FOOTNOTES),
                                         ("endnote", RT.ENDNOTES, CT.WML_ENDNOTES)):
        root = etree.Element(qn("w:" + kind + "s"), nsmap={"w": W})
        for identifier, typ in (("-1", "separator"), ("0", "continuationSeparator"), ("1", None)):
            item = etree.SubElement(root, qn("w:" + kind))
            item.set(qn("w:id"), identifier)
            if typ:
                item.set(qn("w:type"), typ)
            paragraph = etree.SubElement(item, qn("w:p"))
            run = etree.SubElement(paragraph, qn("w:r"))
            if typ:
                etree.SubElement(run, qn("w:" + typ))
            else:
                etree.SubElement(run, qn("w:t")).text = f"Original {kind} text."
        part = Part(PackURI(f"/word/{kind}s.xml"), content_type,
                    etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True),
                    doc.part.package)
        doc.part.relate_to(part, relation)
        p = doc.add_paragraph(f"See {kind} ")
        p.add_run()._r.append(node("w:" + kind + "Reference", id="1"))
    # Original tracked insertion and deletion.
    p = doc.add_paragraph("Revision ")
    ins = node("w:ins", id="11", author="Editor", date="2026-01-01T00:00:00Z")
    ir = node("w:r")
    ir.append(node("w:t", "inserted"))
    ins.append(ir)
    p._p.append(ins)
    deleted = node("w:del", id="12", author="Editor", date="2026-01-01T00:00:00Z")
    dr = node("w:r")
    dr.append(node("w:delText", "deleted"))
    deleted.append(dr)
    p._p.append(deleted)
    p = doc.add_paragraph("Existing comment anchor")
    doc.add_comment(p.runs, text="Supervisor's original comment", author="Supervisor")
    doc.sections[0].header.paragraphs[0].text = "Original header"
    doc.sections[0].footer.paragraphs[0].text = "Original footer"
    doc.add_section()
    doc.sections[-1].header.is_linked_to_previous = False
    doc.sections[-1].header.paragraphs[0].text = "Second header"
    doc.sections[-1].footer.is_linked_to_previous = False
    doc.sections[-1].footer.paragraphs[0].text = "Second footer"
    doc.add_heading("References", 1)
    # Cross-paragraph Zotero bibliography complex field.
    p = doc.add_paragraph()
    field_marker(p, "begin")
    instruction(p, ' ADDIN ZOTERO_BIBL {"uncited":[],"omitted":[],"custom":[]} CSL_BIBLIOGRAPHY ')
    p = doc.add_paragraph()
    field_marker(p, "separate")
    p.add_run("Synthetic bibliography entry.")
    p = doc.add_paragraph()
    field_marker(p, "end")
    doc.save(path)
    return path

