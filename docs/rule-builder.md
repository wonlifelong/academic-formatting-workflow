# Rule Builder

Rule Builder extracts explicit formatting requirements from DOCX, text-layer PDF, UTF-8 TXT and Markdown. It runs offline and produces an evidence-bearing YAML draft. It does not infer missing requirements from a Word document's appearance or a university name.

## Workflow

```bash
paperlint rules build guideline.pdf --output university.draft.yaml
paperlint rules validate university.draft.yaml
paperlint rules explain university.draft.yaml
```

Multiple guidelines can be combined:

```bash
paperlint rules build thesis.docx journal.pdf --output combined.draft.yaml
```

Review the evidence and resolve conflicts before confirmation. Every extracted item is pending by default. A draft is intentionally blocked at the RuleSet loading boundary used by check and format.

To explicitly accept an individually reviewed item, use its ID from explain; repeat --accept and --reject as needed. To explicitly accept every clear non-conflicting item and reject everything else:

```bash
paperlint rules confirm university.draft.yaml --output university.yaml --accept-clear --reject-unselected
paperlint rules validate university.yaml
paperlint format manuscript.docx --rules university.yaml --dry-run
```

The confirmation options reflect user's decisions. Conflicting values cannot both be accepted, and ambiguous, prohibitive, unsupported or exception-bearing requirements cannot be accepted without a clearer source. Add a clarification to a new guideline and rebuild if needed. A draft with no executable requirements cannot be approved. Existing plain JSON/YAML configurations remain supported as directly authored rules, without a provenance or approval claim.

## Evidence and reports

The YAML carries a source manifest (file path, SHA-256, type), revision, previous revision hash, status, limitations, and individual evidence entries:

- Stable evidence ID.
- Original requirement and matched text.
- Source file and source SHA-256.
- Source location: PDF page and extracted line, DOCX paragraph or table row, TXT/Markdown line.
- Parsed executable rule path and value (null for unresolved text).
- Confidence, confirmation flag, decision, issue and explanatory note.

The builder keeps table rows as cell text joined by a visible vertical bar separator. PDF line numbers refer to extraction order, not printed page labels. A document with inaccessible images, text boxes, or scan-only pages reports limitations and does not fabricate OCR text.

validate reports schema errors, competing values for the same rule path, compilation errors, pending decisions, rejected and accepted counts, extraction limitations, and the available formatting fields with no extracted value. Unspecified supported fields are informational and are not mandatory requirements. explain presents the evidence, conflicts and limitations in Markdown. Confidence is heuristic and requires review.

An approved YAML is directly consumable by the formatting engine. It compiles only accepted rules into explicit profiles; empty page/body profiles disable legacy default formatting. Missing values remain unspecified. A single-border style cannot compile without an explicit width because the current table formatter otherwise has a default width.

## Version history

Build creates revision 1. Confirm writes a new file with revision incremented, SHA-256 of the previous YAML, and a digest of the confirmed evidence and decisions. This digest detects accidental subsequent modifications; it is not an identity signature. No source files or existing output files are overwritten.

To rebuild a revised guideline while retaining the predecessor reference:

```bash
paperlint rules build revised.docx --previous university.yaml --output university-v3.draft.yaml
```

The revision is incremented and confirmation is required again.

## Recognition coverage and limitations

The initial recognizer covers explicitly scoped body, title, heading levels 1–9, abstract, keywords, captions, references and table formatting. It recognizes common Chinese/English font names, point sizes, conventional Chinese named typographic sizes (with a confirmation note), explicit multiple line spacing, paragraph spacing/indentation in points, alignment, explicit page dimension/margin units (cm, mm and inch), and supported table border attributes. A4 without stated orientation is flagged as unresolved because the formatter otherwise changes orientation. Character-based indentation, fixed point line spacing, three-line tables, special exceptions, prohibitions, ranges and narrower unsupported scopes are flagged instead of compiled.

Recognition is conservative and pattern-based; it cannot understand all natural language, multi-column PDF ordering, requirements spread over pages, scanned images, or complex tables. The scope is inferred from an explicit label within the same extracted line/row. There is no OCR or LLM. A guideline may require manual clarification or reformatting of source text before all rules are available. No generated rule is represented as an official institutional standard before human review.
