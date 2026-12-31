"""Policy-based OOXML content and formatting diff, shared by all writers."""
import json
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml import etree

from .integrity_snapshot import (
    COMMENTS,
    DOC,
    REL,
    TYPES,
    canonical,
    location,
    name,
    snapshot,
    story_part,
)
from .package_validation import BASE_UNSUPPORTED, CHECKS, validate_package
from .parser import NS, parse_xml
from .review_integrity import normalize_document
from .styles import tag, val

# Only these attributes are writable by the existing deterministic formatter.
SAFE = {
    ("pPr", "spacing"): {"line", "lineRule", "before", "after", "beforeLines", "afterLines",
                          "beforeAutospacing", "afterAutospacing"},
    ("pPr", "ind"): {"firstLine", "hanging", "firstLineChars", "hangingChars"},
    ("pPr", "jc"): {"val"},
    ("rPr", "sz"): {"val"},
    ("rPr", "rFonts"): {"ascii", "hAnsi", "eastAsia", "asciiTheme", "hAnsiTheme", "eastAsiaTheme"},
    ("sectPr", "pgSz"): {"w", "h", "orient"},
    ("sectPr", "pgMar"): {"top", "bottom", "left", "right"},
    ("tblPr", "jc"): {"val"},
    **{("tblBorders", side): {"val", "sz", "space", "color"}
       for side in ("top", "left", "bottom", "right", "insideH", "insideV")},
}
# Recognize additional appearance-only properties in standalone comparisons.
# They are not allowed through the automatic formatting writer.
VISUAL = {**SAFE,
    **{("rPr", prop): {"val"} for prop in ("b", "bCs", "i", "iCs", "strike", "dstrike",
                                             "caps", "smallCaps", "szCs", "highlight", "kern", "position")},
    ("rPr", "color"): {"val", "themeColor", "themeTint", "themeShade"},
    ("rPr", "u"): {"val", "color", "themeColor", "themeTint", "themeShade"},
    ("rPr", "rFonts"): SAFE[("rPr", "rFonts")] | {"cs", "cstheme", "hint"},
    ("pPr", "ind"): SAFE[("pPr", "ind")] | {"left", "right", "start", "end", "leftChars", "rightChars"},
    ("sectPr", "pgMar"): SAFE[("sectPr", "pgMar")] | {"header", "footer", "gutter"},
}
EMPTY_CONTAINERS = {"pPr", "rPr", "tblPr", "tblBorders"}
COMMENT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
COMMENT_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"


class IntegrityError(ValueError):
    def __init__(self, report):
        super().__init__(f"Integrity check failed: {report['changed_parts']}")
        self.report = report


def writer_scope(node):
    parent = node.getparent()
    owner = parent.getparent() if parent is not None else None
    if owner is None:
        return False
    if parent.tag == tag("rPr"):
        if owner.tag != tag("r"):
            return False
        owner = owner.getparent()
    elif parent.tag == tag("tblBorders"):
        if owner.tag != tag("tblPr"):
            return False
        owner = owner.getparent()
    elif parent.tag == tag("sectPr"):
        if owner.tag == tag("pPr"):
            owner = owner.getparent()
        return owner is not None and (owner.tag == tag("body") or
            (owner.tag == tag("p") and owner.getparent() is not None and owner.getparent().tag == tag("body")))
    return (owner is not None and owner.tag in {tag("p"), tag("tbl")} and
            owner.getparent() is not None and owner.getparent().tag == tag("body"))


def recognized(node, properties, main_only=False):
    parent = node.getparent()
    if parent is None or not isinstance(node.tag, str) or not isinstance(parent.tag, str):
        return None
    if not node.tag.startswith("{" + NS["w"] + "}") or not parent.tag.startswith("{" + NS["w"] + "}"):
        return None
    revision_tags = {tag(item) for item in ("pPrChange", "rPrChange", "tblPrChange", "sectPrChange", "ins", "del", "moveFrom", "moveTo")}
    if any(ancestor.tag in revision_tags for ancestor in node.iterancestors()):
        return None
    if main_only and not writer_scope(node):
        return None
    return properties.get((name(parent), name(node)))


def projection(data, properties, remove_ids=(), *, main_only=False):
    root = parse_xml(data)
    for node in list(root.iter()):
        fields = recognized(node, properties, main_only=main_only)
        if fields is None:
            continue
        for attr in fields:
            node.attrib.pop(tag(attr), None)
        if not node.attrib and not len(node) and not node.text:
            node.getparent().remove(node)
    for node in reversed(list(root.iter())):
        if (isinstance(node.tag, str) and node.tag in {tag(kind) for kind in EMPTY_CONTAINERS}
                and not len(node) and not node.attrib and not node.text):
            node.getparent().remove(node)
    return normalize_document(etree.tostring(root), set(remove_ids))


def writer_location(key):
    part, xml_path = key.split("#/", 1)
    if part != DOC:
        return False
    kinds = [token.split("[", 1)[0] for token in xml_path.split("/")]
    owners = [
        ["document", "body", "p", "pPr"],
        ["document", "body", "p", "r", "rPr"],
        ["document", "body", "sectPr"],
        ["document", "body", "p", "pPr", "sectPr"],
        ["document", "body", "tbl", "tblPr"],
        ["document", "body", "tbl", "tblPr", "tblBorders"],
    ]
    return kinds[:-1] in owners

def format_records(part, data, remove_ids=()):
    root = parse_xml(normalize_document(data, set(remove_ids)))
    values = {}
    for node in root.iter():
        attrs = recognized(node, VISUAL)
        if attrs is None:
            continue
        key = location(part, node)
        values[key] = {attr: val(node, attr) for attr in sorted(attrs) if val(node, attr) is not None}
    return values


def change_entry(category, classification, key, before, after, expected, reason=None):
    return {"category": category, "classification": classification, "location": key,
            "change": "added" if before is None else "removed" if after is None else "modified",
            "before": before, "after": after, "expected": expected, "reason": reason,
            "risk": "low" if expected else "high"}


def changed_values(left, right):
    for key in sorted(left.keys() | right.keys()):
        before, after = left.get(key), right.get(key)
        if before != after:
            yield key, before, after


def comment_ids(root):
    if root is None:
        return set(), True
    ids = [val(node, "id") for node in root]
    valid = root.tag == tag("comments") and all(node.tag == tag("comment") for node in root)
    valid = valid and all(identifier is not None and identifier.isdecimal() for identifier in ids)
    return set(ids), valid and len(ids) == len(set(ids))


def comment_infrastructure(root, part):
    """Strip exactly one valid standard comment registration."""
    clone = parse_xml(etree.tostring(root))
    if part == REL:
        nodes = [item for item in clone if item.get("Type") == COMMENT_REL_TYPE]
        valid = (len(nodes) == 1 and nodes[0].get("Target") in {"comments.xml", "/word/comments.xml"}
                 and nodes[0].get("TargetMode", "Internal") == "Internal"
                 and nodes[0].get("Id") is not None)
        if valid:
            identifiers = [item.get("Id") for item in clone]
            valid = len(identifiers) == len(set(identifiers))
    else:
        nodes = [item for item in clone if item.get("PartName") == "/word/comments.xml"]
        valid = len(nodes) == 1 and nodes[0].get("ContentType") == COMMENT_CONTENT_TYPE
    if valid:
        clone.remove(nodes[0])
    return canonical(clone), valid


def native_ranges(root, ids):
    """Require ordered, nonempty source text and one marker/reference per new comment."""
    markers = {identifier: [] for identifier in ids}
    text_offset = 0
    for node in root.iter():
        if node.tag in {tag("t"), f"{{{NS['m']}}}t"}:
            text_offset += len(node.text or "")
        if node.tag in {tag("commentRangeStart"), tag("commentRangeEnd"), tag("commentReference")}:
            identifier = val(node, "id")
            if identifier in markers:
                parent = node.getparent()
                if node.tag == tag("commentReference"):
                    if parent is None or parent.tag != tag("r") or parent.getparent() is None or parent.getparent().tag != tag("p"):
                        return False
                elif parent is None or parent.tag != tag("p"):
                    return False
                markers[identifier].append((name(node), text_offset))
    return all([kind for kind, _ in marks] == ["commentRangeStart", "commentRangeEnd", "commentReference"]
               and marks[0][1] < marks[1][1] for marks in markers.values())


def _compare_documents(before: Path, after: Path, *, policy="general", expected_comment_ids=None):
    """Compare package content without rendering or changing either input.

    general recognizes ordinary appearance changes and well-formed new
    comments; format allows only PaperLint's main-document property edits;
    review allows only the specified new native comments; strict allows neither.
    """
    if policy not in {"general", "format", "review", "strict"}:
        raise ValueError("Unknown integrity comparison policy")
    changes, blocking_parts = [], set()
    with ZipFile(before) as source, ZipFile(after) as output:
        before_checks = validate_package(source)
        after_checks = validate_package(output)
        try:
            left, left_xml, left_parts = snapshot(source)
            right, right_xml, right_parts = snapshot(output)
        except (BadZipFile, etree.XMLSyntaxError, etree.C14NError, OSError, ValueError, KeyError, RuntimeError) as error:
            return failed_comparison(before, after, policy, error, before_checks, after_checks)
        old_ids, old_ok = comment_ids(left_xml.get(COMMENTS))
        new_ids, new_ok = comment_ids(right_xml.get(COMMENTS))
        added_ids = new_ids - old_ids
        comments_expected = (policy in {"general", "review"} and old_ok and new_ok
                             and old_ids <= new_ids and native_ranges(right_xml[DOC], added_ids))
        if expected_comment_ids is not None:
            comments_expected = comments_expected and added_ids == {str(value) for value in expected_comment_ids}
        if added_ids and COMMENTS not in left_parts:
            for part in (REL, TYPES):
                if part not in left_xml or part not in right_xml:
                    comments_expected = False
                    continue
                normalized, valid = comment_infrastructure(right_xml[part], part)
                if not valid or normalized != canonical(left_xml[part]):
                    comments_expected = False
        ignored_ids = added_ids if comments_expected else set()

        def record(entry, part):
            changes.append(entry)
            if not entry["expected"]:
                blocking_parts.add(part)

        before_issues = {json.dumps(item, sort_keys=True): item for item in before_checks["issues"]}
        after_issues = {json.dumps(item, sort_keys=True): item for item in after_checks["issues"]}
        for key in sorted(before_issues.keys() | after_issues.keys()):
            old, new = before_issues.get(key), after_issues.get(key)
            issue = new or old
            entry = change_entry("package_validation", "content", issue["location"], old, new,
                                 False, issue["reason"])
            entry["change"] = "invalid"
            entry["check_id"] = issue["check_id"]
            entry["stage"] = "both" if old and new else "before" if old else "after"
            record(entry, issue["location"])
        for (category, key), old, new in changed_values(left, right):
            part = key.split("#", 1)[0]
            expected = False
            classification = "content"
            if category in {"comment", "comment_anchor"}:
                classification = "annotation"
                expected = old is None and new is not None and new.get("id") in ignored_ids
            elif category == "relationship":
                expected = (part == REL and old is None and new is not None
                            and new.get("Type") == COMMENT_REL_TYPE and bool(ignored_ids)
                            and COMMENTS not in left_parts)
                classification = "annotation" if expected else "content"
            record(change_entry(category, classification, key, old, new, expected), part)

        for part in sorted(left_parts.keys() | right_parts.keys()):
            if left_parts.get(part) == right_parts.get(part):
                continue
            if part == COMMENTS:
                # Existing comment contents and anchors were compared above.
                # Reject changes to part-level metadata or non-comment elements.
                roots_valid = old_ok and new_ok
                if part in left_xml and part in right_xml:
                    roots_valid = roots_valid and dict(left_xml[part].attrib) == dict(right_xml[part].attrib)
                if (not roots_valid or not old_ids <= new_ids or (added_ids and not comments_expected)
                        or (part in left_parts and part not in right_parts)
                        or (part not in left_parts and not added_ids)):
                    record(change_entry("comment", "annotation", part, left_parts.get(part), right_parts.get(part),
                                        False, "Unexpected comment part or invalid native comment metadata"), part)
                continue
            if part in {REL, TYPES} and ignored_ids and COMMENTS not in left_parts and part in left_parts and part in right_parts:
                normalized, valid = comment_infrastructure(right_xml[part], part)
                if valid and normalized == canonical(left_xml[part]):
                    if part == TYPES:
                        record(change_entry("comment_infrastructure", "annotation", part, left_parts[part],
                                            right_parts[part], True), part)
                    continue
            if part not in left_parts or part not in right_parts:
                if not any(entry["location"] == part for entry in changes):
                    record(change_entry("package_part", "content", part, left_parts.get(part),
                                        right_parts.get(part), False, "Unexpected package entry addition or removal"), part)
                continue
            if story_part(part) or part == "word/styles.xml":
                old_data, new_data = source.read(part), output.read(part)
                removed = ignored_ids if part == DOC else set()
                # Evaluate both appearance-only and writer-specific projections.
                broad_equal = projection(old_data, VISUAL) == projection(new_data, VISUAL, removed)
                if policy == "general":
                    allowed_equal = broad_equal
                elif policy == "format" and part == DOC:
                    allowed_equal = projection(old_data, SAFE, main_only=True) == projection(new_data, SAFE, removed, main_only=True)
                else:
                    allowed_equal = projection(old_data, {}) == projection(new_data, {}, removed)
                old_formats = format_records(part, old_data)
                new_formats = format_records(part, new_data, removed)
                for key, old, new in changed_values(old_formats, new_formats):
                    parent_prop, prop = [token.split("[", 1)[0] for token in key.rsplit("/", 2)[-2:]]
                    attributes = set((old or {}).keys()) | set((new or {}).keys())
                    expected = (allowed_equal or policy == "general" or
                                (policy == "format" and writer_location(key) and
                                 (parent_prop, prop) in SAFE and attributes <= SAFE[(parent_prop, prop)]))
                    record(change_entry("formatting", "formatting", key, old, new,
                                        expected, None if expected else "Outside permitted formatting policy"), part)
                if not allowed_equal:
                    record(change_entry("structure" if not broad_equal else "formatting_policy",
                                        "content" if not broad_equal else "formatting",
                                        part, left_parts[part], right_parts[part], False,
                                        "Protected XML differs after normalizing allowed changes"), part)
                continue
            # Opaque package parts are protected even when no semantic parser
            # is available. For XML relationship/content type parts allow
            # serialization-only differences, but never changed attributes.
            if part in left_xml and part in right_xml and canonical(left_xml[part]) == canonical(right_xml[part]):
                continue
            if not any(entry["location"] == part for entry in changes):
                record(change_entry("package_part", "content", part, left_parts[part],
                                    right_parts[part], False, "Unrecognized package content change"), part)
        if expected_comment_ids is not None and added_ids != {str(value) for value in expected_comment_ids}:
            record(change_entry("comment", "annotation", COMMENTS, sorted(map(str, expected_comment_ids)),
                                sorted(map(str, added_ids)), False, "Native comment IDs differ from the requested additions"), COMMENTS)
        if not old_ok or not new_ok:
            record(change_entry("comment", "annotation", COMMENTS, sorted(str(x) for x in old_ids),
                                sorted(str(x) for x in new_ids), False, "Invalid or duplicate comment IDs"), COMMENTS)

    inventory_before = inventory(left)
    inventory_after = inventory(right)
    return finish_report({
        "policy": policy, "before": str(before), "after": str(after),
        "changed_parts": sorted(blocking_parts), "all_changed_parts": sorted(
            part for part in left_parts.keys() | right_parts.keys() if left_parts.get(part) != right_parts.get(part)),
        "changes": changes, "inventory": {"before": inventory_before, "after": inventory_after},
        "package_validation": {"before": before_checks, "after": after_checks},
        "comparison_status": "executed",
    })


def inventory(records):
    counts = Counter(category for category, _ in records)
    return {"paragraphs": counts["text"], "field_count": sum("#field-stream[" in key for _, key in records),
            "footnote_references": counts["footnote_reference"], "endnote_references": counts["endnote_reference"], "drawing_objects": sum(category == "image" and "#/" in key for category, key in records),
            "image_instances": sum(value.get("image_instances", 0) for (category, _), value in records.items() if category == "image"),
            "embedded_media_parts": sum(category == "image" and key.startswith("word/media/") for category, key in records),
            "formulas": counts["formula"], "tables": sum(category == "table" and "rows" in value for (category, _), value in records.items()),
            "zotero_fields": counts["zotero_field"], "sections": counts["section"], "bookmarks": counts["bookmark"] // 2,
            "footnotes": sum(category == "footnote" and value["type"] in {None, "normal"} for (category, _), value in records.items()),
            "endnotes": sum(category == "endnote" and value["type"] in {None, "normal"} for (category, _), value in records.items()),
            "footnote_entries": counts["footnote"], "endnote_entries": counts["endnote"], "headers": counts["header"], "footers": counts["footer"],
            "comments": counts["comment"], "revisions": counts["revision"]}


def finish_report(result):
    changes = result["changes"]
    expected = [item for item in changes if item["expected"]]
    unexpected = [item for item in changes if not item["expected"]]
    unsupported = [dict(item) for item in BASE_UNSUPPORTED]
    for stage, package in result["package_validation"].items():
        unsupported.extend({**item, "stage": stage} for item in package.get("unsupported_checks", []))
        unsupported.extend({"check_id": item["check_id"], "stage": stage, "status": "not_run",
                            "reason": "Package check could not be completed."}
                           for item in package["checks"] if item["status"] == "not_run")
    if result["comparison_status"] == "not_run":
        unsupported.append({"check_id": "semantic_comparison", "status": "not_run",
                            "reason": "OOXML package could not be compared reliably."})
    counts = Counter(item["classification"] for item in changes)
    result.update(valid=not unexpected, expected_changes=expected, unexpected_changes=unexpected,
                  unsupported_checks=unsupported, validation_scope="ooxml_structural",
                  status="passed_structural_checks" if not unexpected else "blocked",
                  word_rendering={"status": "not_run", "verified": False},
                  summary={"total": len(changes), "formatting": counts["formatting"], "content": counts["content"],
                           "annotation": counts["annotation"], "unexpected": len(unexpected),
                           "expected": len(expected), "unsupported": len(unsupported)})
    return result

def failed_comparison(before, after, policy, error, before_checks=None, after_checks=None):
    detail = change_entry("package_integrity", "content", "package", None, None, False,
                          f"Cannot reliably compare OOXML package: {error}")
    detail["change"] = "unknown"
    not_run = {"valid": False, "checks": [{"check_id": check, "status": "not_run"} for check in CHECKS],
               "issues": [], "unsupported_checks": []}
    packages = {"before": before_checks or not_run, "after": after_checks or not_run}
    changes = [detail]
    for stage, package in packages.items():
        for issue in package["issues"]:
            entry = change_entry("package_validation", "content", issue["location"],
                                 issue if stage == "before" else None, issue if stage == "after" else None,
                                 False, issue["reason"])
            entry.update(change="invalid", check_id=issue["check_id"], stage=stage)
            changes.append(entry)
    return finish_report({"policy": policy, "before": str(before), "after": str(after),
                          "changed_parts": sorted({item["location"] for item in changes}),
                          "all_changed_parts": [], "changes": changes,
                          "inventory": {"before": None, "after": None}, "comparison_status": "not_run",
                          "package_validation": packages})


def compare_documents(before: Path, after: Path, *, policy="general", expected_comment_ids=None):
    if policy not in {"general", "format", "review", "strict"}:
        raise ValueError("Unknown integrity comparison policy")
    try:
        return _compare_documents(before, after, policy=policy, expected_comment_ids=expected_comment_ids)
    except (BadZipFile, etree.XMLSyntaxError, etree.C14NError, OSError, ValueError, KeyError, RuntimeError) as error:
        return failed_comparison(before, after, policy, error)

def require_integrity(before, after, *, policy, expected_comment_ids=None):
    result = compare_documents(before, after, policy=policy, expected_comment_ids=expected_comment_ids)
    if not result["valid"]:
        raise IntegrityError(result)
    return result









def require_valid_source(source, destination, *, policy):
    """Reject a known-bad package before parsing, editing or external review."""
    try:
        with ZipFile(source) as archive:
            checks = validate_package(archive)
    except (BadZipFile, etree.XMLSyntaxError, OSError, ValueError, KeyError, RuntimeError) as error:
        report = failed_comparison(source, destination, policy, error)
    else:
        if checks["valid"]:
            return checks
        report = failed_comparison(source, destination, policy,
                                   ValueError("Original package failed structural validation"),
                                   before_checks=checks)
    report["published"] = False
    raise IntegrityError(report)
