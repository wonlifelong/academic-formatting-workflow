# OOXML integrity validation and difference reports

## Commands

Compare two existing DOCX files without writing to either one:

```bash
paperlint diff manuscript.docx formatted.docx
paperlint diff manuscript.docx formatted.docx --format markdown --report diff.md
paperlint diff manuscript.docx formatted.docx --format html --report diff.html
paperlint verify manuscript.docx formatted.docx --format json --report diff.json
```

diff and verify share the same implementation and return exit code 1 for unexpected differences or invalid packages. The report is still emitted when validation fails. The report file must be new. Output format defaults to JSON and may be selected by --format or inferred from the report filename.

To save a difference report from a writing workflow:

```bash
paperlint format manuscript.docx --output formatted.docx --diff-report format-diff.html
paperlint review manuscript.docx --output reviewed.docx --diff-report review-diff.json
paperlint annotate manuscript.docx annotated.docx --diff-report annotate-diff.md
```

All writing workflows first produce a temporary candidate, validate it and only then exclusively create the destination. Unexpected content or annotation differences raise an integrity error and prevent publication. The CLI emits the failure report and saves it when requested; reports contain the intended output name and published=false for rejected candidates. Dry-run produces a plan and does not create a candidate comparison.

## What is compared

| Component | Comparison evidence |
| --- | --- |
| Text | Main document and standard headers, footers, footnotes, endnotes; exact paragraph text including whitespace and revision text |
| Tables | Row/cell counts, cell paragraphs, grid-span and merge indicators |
| Images and drawings | SHA-256 of embedded media bytes, drawing XML, relationship targets |
| Equations | OMML text and canonical XML hash |
| Hyperlinks | Display text, internal anchor, relationship target and mode |
| Citations/references | Recognized numeric citation text, REF/PAGEREF/NOTEREF and CITATION/BIBLIOGRAPHY/ADDIN field instructions, recognized reference sections |
| Bookmarks | ID, attributes, structural paragraph location and text offset |
| Comments | Existing comment content and metadata, range starts/ends/reference positions, native registration and allowed new comment IDs |
| Formatting | Recognized local XML property values and exact policy-specific allowlist |
| Other package parts | XML/byte fingerprints and conservative structural checks |

The report contains classification (formatting, content, annotation), category, OOXML part/element location, change (added, removed, modified or unknown), before/after values, expected flag and reason. Summary counts describe reported evidence rows, not unique editing operations. changed_parts lists blocking parts; all_changed_parts includes expected package-level byte changes.

## Policies

- general (default standalone diff/verify): recognizes supported appearance-only changes and properly anchored new native comments; existing content, relationships and comments must be preserved.
- format: only the PaperLint formatter's explicit attribute allowlist in the supported main-document scope (top-level paragraphs, runs, table and section properties). Existing comments are protected.
- review: only new native comments and equivalent local splitting of plain-text runs. Writers pass the exact expected new IDs; a standalone comparison infers additions from both documents. Existing comment content and anchors must be unchanged.
- strict: no formatting or annotation differences, except harmless XML serialization or equivalent plain-text run splitting.

Example:

```bash
paperlint verify manuscript.docx formatted.docx --policy format
paperlint verify manuscript.docx reviewed.docx --policy review
paperlint verify manuscript.docx archive.docx --policy strict
```

Unknown package alterations fail closed. Malformed ZIP/XML, missing required parts or duplicate ZIP filenames produce an invalid report. HTML is a self-contained static file with escaped manuscript data; it contains no scripts or externally loaded assets.

## Boundary

The comparison uses structural positions, so inserted or reordered paragraphs can cause multiple shifted difference records. The raw content guard still detects changes. Numbered citations and reference headings are recognized heuristically; other citation forms remain protected as text or XML. Formula display equivalence, image visual equivalence, rendered pagination and font substitution are outside the validator. Unrecognized OOXML variations may be blocked conservatively. Drawings, custom XML, embedded files, settings and other opaque parts are protected even when exact semantic interpretation is unavailable.

All verification runs offline. Report files can contain excerpts of the manuscript and source paths; treat them as confidential alongside the source document.

The test suite includes positive formatting and native comment cases, individual mutations to every listed content category, removed components, malformed packages, out-of-scope formatting, whitespace changes, HTML escaping and failed publication on deliberately compromised formatting, review and annotation candidates.

A synthetic example containing an allowed font change and a blocked table-data change is provided in [JSON](../examples/diff-reports/synthetic-diff.json), [Markdown](../examples/diff-reports/synthetic-diff.md), and [HTML](../examples/diff-reports/synthetic-diff.html).

## Package validity and regression checks

```bash
paperlint validate original.docx formatted.docx
paperlint validate original.docx formatted.docx --policy format --format json --report validation.json
paperlint diff original.docx formatted.docx --format html --report regression.html
```

validate, verify and diff use the same policy-aware engine. The default standalone policy is general; use format or review for the corresponding operation. An unchanged but structurally invalid package returns exit code 1. The before and after package checks run independently, and a known invalid source is blocked before formatting or sending content to an external reviewer. The candidate is checked again before publication.

The JSON report now explicitly partitions the difference records into:

- expected_changes — permitted formatting or annotation changes;
- unexpected_changes — high-risk modifications and package validation failures, including pre-existing invalid source structures identified with before/after/both stage;
- unsupported_checks — checks not executed or not fully covered.

It also records package_validation.before/after (individual check status and issue list), inventory.before/after, comparison_status, validation_scope, and word_rendering.status. A passed structural result has status passed_structural_checks. A blocked result exits nonzero. Markdown and HTML reports show the structural-only scope and the unsupported checks.

### Package checks

- ZIP container readability and CRC, required entries, duplicate/case-colliding or invalid package names.
- Content Types root, Default/Override declarations, coverage for package parts, compatible types for main document, relationships, images and standard note/header/footer/comment relationships.
- Relationship source parts, unique IDs, valid internal target resolution (including relative paths), XML relationship references, and root officeDocument relationship.
- Well-formed XML in XML-typed parts, including unparsed extension parts.
- Section header/footer relationship type and target root, note IDs and references, bookmarks and static REF/PAGEREF/NOTEREF bookmark targets, existing comment references.
- Simple fields and complete complex field streams, including exact fragments of Zotero ADDIN ZOTERO_ITEM and ZOTERO_BIBL instructions and cached text across paragraphs.
- Before/after structural counts for image instances and embedded media parts, table structures, formulas, notes/references, bookmarks, section properties, original comments and revision records.

Part hashes and normalized protected XML complement the semantic records. Tracked or alternate field views are reported as partial rather than fully evaluated. Full OOXML XSD validation, Microsoft Word rendering, external target availability, field recalculation, Zotero database refresh and visual equivalence remain not_run.

### Regression suite

The synthetic fixture generator is tests/ooxml_fixture.py. It creates a complex valid-relationship DOCX with shared embedded images, nested and merged tables, an OMML equation, Zotero citation and cross-paragraph bibliography fields, REF/bookmark, footnotes/endnotes, multiple sections and headers/footers, original comment and tracked insertion/deletion.

```bash
python -m pytest -q tests/test_package_regression.py
python -m pytest -q
```

The regression suite validates a successful format/review round trip, idempotence of repeated formatting, corrupted individual fields/notes/sections/revisions, malformed XML, invalid relationship IDs, target traversal, incorrect Content Types, duplicate ZIP entries, unchanged invalid packages, and source rejection before an AI call. The existing CI matrix runs this suite with the rest of the tests. No Microsoft Word rendering or actual Zotero refresh is executed by CI.

A generated fixture pair and structural validation report are available in examples/regression. They contain synthetic text and reference-manager field syntax for regression testing and do not represent a real research manuscript or actual Zotero database.
