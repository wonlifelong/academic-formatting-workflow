"""Independent package verification for native review comments."""
from lxml import etree

from .parser import NS, parse_xml
from .styles import tag, val

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def canonical(node):
    return etree.tostring(node, method="c14n")


def normalize_document(data, remove_ids):
    root = parse_xml(data)
    for node in root.xpath("//w:commentRangeStart | //w:commentRangeEnd | //w:commentReference", namespaces=NS):
        if val(node, "id") in remove_ids:
            parent = node.getparent()
            parent.remove(node)
            if parent.tag == tag("r"):
                # The only payload of a native comment reference run is its reference.
                props = parent.find(tag("rPr"))
                if props is not None and len(parent) == 1:
                    styles = props.findall(tag("rStyle"))
                    if len(props) == 1 and len(styles) == 1 and val(styles[0]) == "CommentReference":
                        parent.remove(props)
                if not len(parent):
                    parent.getparent().remove(parent)
    # A local split changes run boundaries only. Normalize adjacent plain text
    # runs with identical attributes/properties, while preserving other nodes.
    def signature(run):
        if run.tag != tag("r"):
            return None
        payload = [ch for ch in run if ch.tag != tag("rPr")]
        if len(payload) != 1 or payload[0].tag != tag("t"):
            return None
        text = payload[0]
        if set(text.attrib) - {XML_SPACE}:
            return None
        value = text.text or ""
        # Preserve an unexpected change to leading/trailing whitespace
        # semantics; valid local splits add xml:space where newly necessary.
        if value and (value[0].isspace() or value[-1].isspace()) and text.get(XML_SPACE) != "preserve":
            return None
        props = run.find(tag("rPr"))
        return (tuple(sorted(run.attrib.items())), canonical(props) if props is not None else None)

    def normalize_space(text):
        value = text.text or ""
        if value and (value[0].isspace() or value[-1].isspace()):
            text.set(XML_SPACE, "preserve")
        else:
            text.attrib.pop(XML_SPACE, None)

    for paragraph in root.xpath("//w:p", namespaces=NS):
        previous = None
        for node in list(paragraph):
            current = signature(node)
            if current is None:
                previous = None
                continue
            text = node.find(tag("t"))
            normalize_space(text)
            if previous is not None and current == signature(previous):
                old = previous.find(tag("t"))
                old.text = (old.text or "") + (text.text or "")
                normalize_space(old)
                paragraph.remove(node)
            else:
                previous = node
    return canonical(root)


def verify_review(source, output, new_ids):
    from .integrity import compare_documents
    report = compare_documents(source, output, policy="review", expected_comment_ids=new_ids)
    report["preserved_existing_comments"] = not any(
        ((entry["category"] in {"comment", "comment_anchor"} and entry["before"] is not None)
         or entry["category"] == "package_integrity") and not entry["expected"]
        for entry in report["changes"]
    )
    return report



