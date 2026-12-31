"""Offline structural OPC and WordprocessingML reference checks."""
import posixpath
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from lxml import etree

from .field_inventory import field_stream
from .parser import NS, parse_xml
from .styles import tag, val

CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
R = NS["r"]
STRICT_R = "http://purl.oclc.org/ooxml/officeDocument/relationships"
O = "urn:schemas-microsoft-com:office:office"
TYPES = "[Content_Types].xml"
MAIN = "word/document.xml"
DOC_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
REL_TYPE = "application/vnd.openxmlformats-package.relationships+xml"
WORD_PREFIX = "application/vnd.openxmlformats-officedocument.wordprocessingml."
CHECKS = ("zip_container", "content_types", "relationships", "xml_well_formed",
          "relationship_references", "section_references", "note_references",
          "bookmark_pairs", "comment_references", "field_structure", "cross_reference_targets")

BASE_UNSUPPORTED = (
    {"check_id": "word_rendering", "status": "not_run", "reason": "Microsoft Word rendering and pagination were not executed."},
    {"check_id": "full_ooxml_xsd", "status": "not_run", "reason": "Full ECMA-376/ISO 29500 schema and compatibility validation was not executed."},
    {"check_id": "field_evaluation", "status": "not_run", "reason": "Word field recalculation, REF target display and Zotero citation refresh were not executed."},
    {"check_id": "zotero_semantics", "status": "not_run", "reason": "Zotero field instructions are compared verbatim; reference database and CSL metadata validity were not evaluated."},
    {"check_id": "external_targets", "status": "not_run", "reason": "External relationship targets are not contacted or validated for reachability."},
    {"check_id": "visual_equivalence", "status": "not_run", "reason": "Font substitution, image display and mathematical visual equivalence were not evaluated."},
)


def source_part(rel):
    if rel == "_rels/.rels":
        return ""
    path = PurePosixPath(rel)
    if path.parent.name != "_rels" or not path.name.endswith(".rels") or path.name == ".rels":
        return None
    return str(path.parent.parent / path.name[:-5])


def mime_type(value):
    if not value or any(ord(character) < 32 for character in value):
        return False
    media = value.split(";", 1)[0]
    return bool(re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_~|-]+/[A-Za-z0-9!#$%&'*+.^_~|-]+", media))


def office_relationship(kind, suffix):
    return kind in {R + "/" + suffix, STRICT_R + "/" + suffix}


def valid_part_name(part):
    if not part or part.startswith("/") or "\\" in part or any(ord(c) < 32 for c in part):
        return False
    decoded = unquote(part)
    if ("\\" in decoded or re.search(r"%(?:2f|5c|00)", part, re.IGNORECASE)
            or any(ord(character) < 32 for character in decoded)):
        return False
    return all(segment not in {"", ".", ".."} for segment in decoded.split("/"))


def resolve_target(source, raw_target, names):
    """Resolve internal Pack URI relative to the relationship's source part."""
    try:
        uri = urlsplit(raw_target)
    except ValueError:
        return None
    if (uri.scheme or uri.netloc or uri.query or "\\" in uri.path
            or re.search(r"%(?![0-9a-fA-F]{2})|%(?:2f|5c|00)", uri.path, re.IGNORECASE)):
        return None
    if not uri.path:
        return source if source in names and uri.fragment else None
    base = "/" if uri.path.startswith("/") else "/" + posixpath.dirname(source).lstrip("/")
    path = uri.path if uri.path.startswith("/") else base.rstrip("/") + "/" + uri.path
    for candidate in (path, unquote(path)):
        # Do not let normpath hide traversal above the package root, or
        # percent-encoded path separators and backslashes.
        if "\\" in candidate:
            continue
        segments = []
        escaped = False
        for token in candidate.split("/"):
            if not token or token == ".":
                continue
            if token == "..":
                if not segments:
                    escaped = True
                    break
                segments.pop()
            else:
                segments.append(token)
        if not escaped:
            normalized = "/".join(segments)
            if normalized in names:
                return normalized
    return None


def valid_id(identifier):
    if not identifier or ":" in identifier:
        return False
    try:
        qname = etree.QName(identifier)
        if qname.namespace is not None or qname.localname != identifier:
            return False
    except ValueError:
        return False
    return True


class PackageCheck:
    def __init__(self):
        self.issues = []
        self.unsupported = []
        self.executed = set()

    def issue(self, check, part, reason, *, detail=None):
        self.issues.append({"check_id": check, "location": part, "reason": reason,
                            "detail": detail, "risk": "high"})

    def skip(self, check, part, reason):
        self.unsupported.append({"check_id": check, "location": part, "status": "not_run", "reason": reason})

    def report(self):
        failed = {issue["check_id"] for issue in self.issues}
        partial = {item["check_id"] for item in self.unsupported}
        checks = [{"check_id": check, "status": "failed" if check in failed else
                   "partial" if check in partial and check in self.executed else
                   "passed" if check in self.executed else "not_run"} for check in CHECKS]
        return {"valid": not self.issues, "checks": checks, "issues": self.issues, "unsupported_checks": self.unsupported}


def validate_package(archive):
    report = PackageCheck()
    names = [entry.filename for entry in archive.infolist() if not entry.is_dir()]
    parts = set(names)
    report.executed.add("zip_container")
    if any(entry.flag_bits & 1 for entry in archive.infolist()):
        report.issue("zip_container", "package", "Encrypted ZIP entries are unsupported")
        return report.report()
    bad_entry = archive.testzip()
    if bad_entry is not None:
        report.issue("zip_container", bad_entry, "Package entry failed CRC verification")
    if len(names) != len(parts) or len({part.casefold() for part in names}) != len(names):
        report.issue("zip_container", "package", "Duplicate or case-colliding package part")
    for part in names:
        if not valid_part_name(part):
            report.issue("zip_container", part, "Invalid package part name")
    for required in (TYPES, "_rels/.rels", MAIN):
        if required not in parts:
            report.issue("zip_container", required, "Required package part missing")
    xml = {}

    def read_xml(part):
        if part in xml:
            return xml[part]
        try:
            root = parse_xml(archive.read(part))
            if root.getroottree().docinfo.doctype:
                report.issue("xml_well_formed", part, "DOCTYPE is unsupported in an OOXML part")
            xml[part] = root
            return root
        except (etree.XMLSyntaxError, KeyError, ValueError) as error:
            report.issue("xml_well_formed", part, "Malformed or unreadable XML", detail=str(error))
            return None

    report.executed.update(("content_types", "xml_well_formed"))
    defaults, overrides, types = {}, {}, {}
    manifest = read_xml(TYPES) if TYPES in parts else None
    if manifest is None or manifest.tag != f"{{{CT}}}Types":
        report.issue("content_types", TYPES, "Missing or invalid Content Types root")
    else:
        for item in manifest:
            if item.tag == f"{{{CT}}}Default":
                extension = (item.get("Extension") or "").lower()
                mime = item.get("ContentType")
                if not re.fullmatch(r"[A-Za-z0-9_-]+", extension) or not mime_type(mime) or extension in defaults:
                    report.issue("content_types", TYPES, "Invalid or duplicate Default declaration", detail=extension)
                else:
                    defaults[extension] = mime
            elif item.tag == f"{{{CT}}}Override":
                raw = item.get("PartName") or ""
                mime = item.get("ContentType")
                target = resolve_target("", raw, parts) if raw.startswith("/") and "#" not in raw else None
                if not target or not mime_type(mime) or target in overrides:
                    report.issue("content_types", TYPES, "Invalid, duplicate or dangling Override", detail=raw)
                else:
                    overrides[target] = mime
            else:
                report.issue("content_types", TYPES, "Unknown manifest element")
        for part in parts - {TYPES}:
            extension = part.rsplit(".", 1)[-1].lower() if "." in part else ""
            mime = overrides.get(part, defaults.get(extension))
            if mime is None:
                report.issue("content_types", part, "Missing Content Type coverage")
                continue
            types[part] = mime
            if part.endswith(".rels") and mime != REL_TYPE:
                report.issue("content_types", part, "Relationship part has invalid Content Type")
        if types.get(MAIN) != DOC_TYPE:
            report.issue("content_types", MAIN, "Main document Content Type is not DOCX")
    for part in sorted(parts - {TYPES}):
        mime = types.get(part, "")
        if part.endswith((".xml", ".rels", ".vml")) or mime.endswith(("+xml", "/xml")):
            read_xml(part)

    report.executed.add("relationships")
    rels = defaultdict(dict)
    for rel in sorted(part for part in parts if part.endswith(".rels")):
        source = source_part(rel)
        root = xml.get(rel)
        if source is None or (source and source not in parts):
            report.issue("relationships", rel, "Relationship source part missing or invalid")
            continue
        if root is None or root.tag != f"{{{PR}}}Relationships":
            report.issue("relationships", rel, "Invalid Relationships root")
            continue
        for item in root:
            identifier, kind, target = item.get("Id"), item.get("Type"), item.get("Target")
            mode = item.get("TargetMode", "Internal")
            try:
                absolute_type = bool(kind and urlsplit(kind).scheme)
            except ValueError:
                absolute_type = False
            if (item.tag != f"{{{PR}}}Relationship" or not valid_id(identifier) or
                    identifier in rels[source] or not absolute_type or not target or
                    mode not in {"Internal", "External"} or any(ord(c) < 32 for c in target)):
                report.issue("relationships", rel, "Invalid or duplicate relationship declaration", detail=identifier)
                continue
            if mode == "External":
                try:
                    urlsplit(target)
                    malformed = re.search(r"%(?![0-9a-fA-F]{2})", target)
                except ValueError:
                    malformed = True
                if malformed:
                    report.issue("relationships", rel, "Malformed external URI reference", detail=identifier)
            resolved = resolve_target(source, target, parts) if mode == "Internal" else None
            rels[source][identifier] = {"type": kind, "target": resolved, "mode": mode}
            if mode == "Internal" and (resolved is None or resolved == TYPES or resolved.endswith(".rels")):
                report.issue("relationships", rel, "Internal relationship target missing or invalid", detail={"id": identifier, "target": target})
            if resolved:
                suffix = kind.rsplit("/", 1)[-1]
                expected = {"header": WORD_PREFIX + "header+xml", "footer": WORD_PREFIX + "footer+xml",
                            "footnotes": WORD_PREFIX + "footnotes+xml", "endnotes": WORD_PREFIX + "endnotes+xml",
                            "comments": WORD_PREFIX + "comments+xml"}.get(suffix)
                if expected and types.get(resolved) != expected:
                    report.issue("relationships", rel, "Relationship target has incompatible Content Type", detail=identifier)
                if suffix == "image" and not types.get(resolved, "").startswith("image/"):
                    report.issue("relationships", rel, "Image relationship does not target an image Content Type", detail=identifier)
    main_links = [item for item in rels[""].values() if office_relationship(item["type"], "officeDocument")]
    if len(main_links) != 1 or main_links[0]["target"] != MAIN or main_links[0]["mode"] != "Internal":
        report.issue("relationships", "_rels/.rels", "Required officeDocument relationship missing or invalid")

    report.executed.add("relationship_references")
    for part, root in xml.items():
        if part == TYPES or part.endswith(".rels"):
            continue
        for element in root.iter():
            for key, identifier in element.attrib.items():
                attr = etree.QName(key)
                reference = attr.namespace in {R, STRICT_R} or (attr.namespace == O and attr.localname == "relid")
                if reference and identifier not in rels[part]:
                    report.issue("relationship_references", part, "XML relationship ID is unresolved",
                                     detail={"id": identifier, "element": etree.QName(element).localname})

    # Standard Word stories. Other legacy/extension story formats remain
    # byte/structure protected but are not asserted to be fully validated.
    stories = {part: root for part, root in xml.items() if root.tag in {
        tag("document"), tag("hdr"), tag("ftr"), tag("footnotes"), tag("endnotes"), tag("comments")
    }}
    if MAIN not in stories or stories[MAIN].find("w:body", NS) is None:
        report.issue("xml_well_formed", MAIN, "Missing or unsupported Word document body")
        return report.report()
    report.executed.update(("section_references", "note_references", "bookmark_pairs", "comment_references", "field_structure", "cross_reference_targets"))
    bookmark_names = {val(item, "name") for root in stories.values() for item in root.xpath(".//w:bookmarkStart", namespaces=NS)}
    note_ids = {}
    for kind, item_tag in (("footnotes", "footnote"), ("endnotes", "endnote"), ("comments", "comment")):
        linked = [entry for entry in rels[MAIN].values() if office_relationship(entry["type"], kind)]
        if len(linked) > 1:
            report.issue("relationships", MAIN, f"Multiple {kind} relationships")
        target = linked[0]["target"] if len(linked) == 1 else None
        root = stories.get(target)
        ids = []
        if target is not None:
            if root is None or root.tag != tag(kind):
                report.issue("note_references" if kind != "comments" else "comment_references", target, f"Invalid {kind} root")
            else:
                elements = root.findall(tag(item_tag))
                ids = [val(item, "id") for item in elements]
                if any(identifier is None for identifier in ids) or len(ids) != len(set(ids)):
                    report.issue("note_references" if kind != "comments" else "comment_references", target,
                                 f"Missing or duplicate {kind} IDs")
        note_ids[kind] = set(ids)
        if kind != "comments" and target is not None and root is not None and root.tag == tag(kind):
            note_ids[kind] = {val(item, "id") for item in elements if val(item, "type") in {None, "normal"}}
    for part, root in stories.items():
        for element in root.xpath(".//w:headerReference | .//w:footerReference", namespaces=NS):
            identifier = element.get(f"{{{R}}}id")
            kind = "header" if element.tag == tag("headerReference") else "footer"
            link = rels[part].get(identifier)
            if val(element, "type") not in {"default", "even", "first"}:
                report.issue("section_references", part, "Invalid section header/footer type", detail=identifier)
            if link is None or not office_relationship(link["type"], kind) or link["mode"] != "Internal":
                report.issue("section_references", part, "Section header/footer relationship is invalid", detail=identifier)
            else:
                target_root = stories.get(link["target"])
                if target_root is None or target_root.tag != tag("hdr" if kind == "header" else "ftr"):
                    report.issue("section_references", part, "Section header/footer target root is invalid", detail=identifier)
        for kind, singular in (("footnotes", "footnote"), ("endnotes", "endnote")):
            for element in root.xpath(f".//w:{singular}Reference", namespaces=NS):
                identifier = val(element, "id")
                if identifier not in note_ids[kind]:
                    report.issue("note_references", part, f"Unresolved {singular} reference", detail=identifier)
        for element in root.xpath(".//w:commentRangeStart | .//w:commentRangeEnd | .//w:commentReference", namespaces=NS):
            identifier = val(element, "id")
            if identifier not in note_ids["comments"]:
                report.issue("comment_references", part, "Unresolved comment reference", detail=identifier)
        starts = Counter(val(node, "id") for node in root.xpath(".//w:bookmarkStart", namespaces=NS))
        ends = Counter(val(node, "id") for node in root.xpath(".//w:bookmarkEnd", namespaces=NS))
        ordered = set()
        for marker in root.xpath(".//w:bookmarkStart | .//w:bookmarkEnd", namespaces=NS):
            identifier = val(marker, "id")
            if marker.tag == tag("bookmarkStart"):
                ordered.add(identifier)
            elif identifier not in ordered:
                report.issue("bookmark_pairs", part, "Bookmark end precedes its start", detail=identifier)
        if (starts != ends or None in starts or None in ends or any(count != 1 for count in starts.values())
                or any(not val(marker, "name") for marker in root.xpath(".//w:bookmarkStart", namespaces=NS))):
            report.issue("bookmark_pairs", part, "Unmatched or duplicate bookmark markers")
        # The current field-state check cannot safely select a revision view.
        # Exact XML/field preservation is still enforced by the diff.
        if root.xpath(".//w:ins//w:fldChar | .//w:del//w:fldChar | .//w:moveFrom//w:fldChar | .//w:moveTo//w:fldChar | .//w:ins//w:instrText | .//w:del//w:instrText | .//w:delInstrText | .//*[local-name()='AlternateContent']//*[local-name()='fldChar']", namespaces=NS):
            report.skip("field_structure", part, "Tracked or alternate field content requires a specific document view")
            report.skip("cross_reference_targets", part, "Tracked or alternate field content requires a specific document view")
        else:
            containers = list(root) if root.tag in {tag("footnotes"), tag("endnotes"), tag("comments")} else [root]
            for container in containers:
                fields, issues = field_stream(container)
                for issue in issues:
                    report.issue("field_structure", part, issue)
                for field in fields:
                    code = field["instruction"]
                    if not re.match(r"^\s*(REF|PAGEREF|NOTEREF)\b", code, re.IGNORECASE):
                        continue
                    match = re.match(r'^\s*(?:REF|PAGEREF|NOTEREF)\s+(?:"([^"]+)"|([^\\\s]+))', code, re.IGNORECASE)
                    if match is None:
                        report.skip("cross_reference_targets", part, "Field target syntax is unsupported")
                        continue
                    target = match.group(1) or match.group(2)
                    if target not in bookmark_names:
                        report.issue("cross_reference_targets", part, "Cross-reference bookmark target does not exist", detail=target)
    return report.report()

