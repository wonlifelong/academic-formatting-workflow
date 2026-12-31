"""Inspect complete OOXML field streams, including Zotero ADDIN instructions."""
import re

from .parser import NS
from .styles import tag, val


def category_for(code):
    normalized = code.strip()
    if re.match(r"^ADDIN\s+ZOTERO_(?:ITEM|BIBL)\b", normalized, re.IGNORECASE):
        return "zotero_field"
    if re.match(r"^(CITATION|BIBLIOGRAPHY|ADDIN)\b", normalized, re.IGNORECASE):
        return "citation"
    if re.match(r"^(REF|PAGEREF|NOTEREF)\b", normalized, re.IGNORECASE):
        return "cross_reference"
    return "field"


def field_stream(root):
    """Return fields in encounter order without altering instruction whitespace."""
    fields, stack, issues = [], [], []
    for node in root.iter():
        if node.tag == tag("fldSimple"):
            code = val(node, "instr")
            if code is None or not code.strip():
                issues.append("Simple field has missing or empty instruction")
            fields.append({"kind": "simple", "instruction": code or "",
                           "segments": [code] if code is not None else [],
                           "cached_text": "".join(node.xpath(".//w:t/text()", namespaces=NS)),
                           "status": "complete" if code and code.strip() else "malformed"})
        elif node.tag == tag("fldChar"):
            marker = val(node, "fldCharType")
            if marker == "begin":
                field = {"kind": "complex", "instruction": "", "segments": [],
                         "cached_text": "", "status": "unclosed", "separated": False}
                stack.append(field)
                fields.append(field)
            elif marker == "separate" and stack and not stack[-1]["separated"]:
                stack[-1]["separated"] = True
            elif marker == "end" and stack:
                field = stack.pop()
                field["status"] = "complete" if field["instruction"].strip() else "malformed"
                if field["status"] == "malformed":
                    issues.append("Complex field has empty instruction")
            else:
                issues.append(f"Unmatched or invalid field marker: {marker}")
        elif node.tag == tag("instrText"):
            if not stack or stack[-1]["separated"]:
                issues.append("Instruction text outside a complex field instruction")
            else:
                segment = node.text or ""
                stack[-1]["segments"].append(segment)
                stack[-1]["instruction"] += segment
        elif node.tag == tag("t"):
            for field in stack:
                if field["separated"]:
                    field["cached_text"] += node.text or ""
    if stack:
        issues.append(f"{len(stack)} complex field(s) missing end marker")
    return fields, issues
