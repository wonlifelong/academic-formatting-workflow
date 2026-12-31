from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W, "m": "http://schemas.openxmlformats.org/officeDocument/2006/math"}
PARSER = etree.XMLParser(resolve_entities=False, no_network=True)


def open_document(path: Path):
    if path.suffix.lower() != ".docx":
        raise ValueError("Only .docx files are supported")
    return Document(path)


def inspect_document(path: Path) -> dict:
    from .parser import parse_document
    return parse_document(path)


def protected_content(path: Path, *, preserve_comments=False) -> dict:
    """Legacy fingerprint API; use verify for policy-aware integrity and comment checks."""
    result = {}
    with ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if name.endswith("/") or (name == "word/comments.xml" and not preserve_comments):
                continue
            if name.startswith("word/") and name.endswith(".xml") and (
                name == "word/document.xml" or name.startswith(("word/header", "word/footer"))
            ):
                root = etree.fromstring(archive.read(name), PARSER)
                # Remove only recognized formatting attributes/elements, preserving
                # section references, outline level, numbering, revisions and run content.
                exclusions = {
                    "w:pPr/w:spacing": ("line", "lineRule", "before", "after", "beforeLines",
                                        "afterLines", "beforeAutospacing", "afterAutospacing"),
                    "w:pPr/w:ind": ("firstLine", "hanging", "firstLineChars", "hangingChars"),
                    "w:pPr/w:jc": ("val",),
                    "w:rPr/w:sz": ("val",),
                    "w:rPr/w:rFonts": ("ascii", "hAnsi", "eastAsia", "asciiTheme", "hAnsiTheme", "eastAsiaTheme"),
                    "w:sectPr/w:pgSz": ("w", "h", "orient"),
                    "w:sectPr/w:pgMar": ("top", "bottom", "left", "right"),
                    "w:tblPr/w:jc": ("val",),
                }
                for xpath, attributes in exclusions.items():
                    for node in root.xpath("//" + xpath, namespaces=NS):
                        for attribute in attributes:
                            node.attrib.pop(f"{{{W}}}{attribute}", None)
                        if not node.attrib and len(node) == 0:
                            node.getparent().remove(node)
                for node in root.xpath("//w:tblPr/w:tblBorders/*", namespaces=NS):
                    if etree.QName(node).localname in {"top", "left", "bottom", "right", "insideH", "insideV"}:
                        for attr in ("val", "sz", "space", "color"):
                            node.attrib.pop(f"{{{W}}}{attr}", None)
                        if not node.attrib and not len(node):
                            node.getparent().remove(node)
                for node in root.xpath("//w:tblBorders[not(*) and not(@*)] | //w:pPr[not(*) and not(@*)] | //w:rPr[not(*) and not(@*)]", namespaces=NS):
                    node.getparent().remove(node)
                for node in root.xpath("//w:tblPr[not(*) and not(@*)]", namespaces=NS):
                    node.getparent().remove(node)
                if not preserve_comments:
                    for node in root.xpath("//w:commentRangeStart | //w:commentRangeEnd | //w:commentReference", namespaces=NS):
                        parent = node.getparent()
                        parent.remove(node)
                        if parent.tag == f"{{{W}}}r":
                            # Word comment reference runs may contain a CommentReference style.
                            rpr = parent.find(f"{{{W}}}rPr")
                            if len(parent) == 1 and rpr is not None:
                                parent.remove(rpr)
                            if len(parent) == 0:
                                parent.getparent().remove(parent)
                payload = etree.tostring(root, method="c14n")
            elif not preserve_comments and name in {"[Content_Types].xml", "word/_rels/document.xml.rels"}:
                root = etree.fromstring(archive.read(name), PARSER)
                for node in list(root):
                    if node.get("PartName") == "/word/comments.xml" or (
                        node.get("Type", "").endswith("/comments")
                    ):
                        root.remove(node)
                payload = etree.tostring(root, method="c14n")
            else:
                payload = archive.read(name)
            result[name] = sha256(payload).hexdigest()
    return result


def verify(before: Path, after: Path, *, preserve_comments=False) -> dict:
    from .integrity import compare_documents
    return compare_documents(before, after, policy="format" if preserve_comments else "general")

