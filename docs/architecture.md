# Architecture

The Python API is the shared entry point for CLI, future Skill, MCP and GUI adapters.

| Module | Responsibility |
| --- | --- |
| document | DOCX inspection and package fingerprints |
| models | Validated rule and suggestion schema |
| rules | Deterministic checks and controlled formatting |
| workflow | Verified new-file output and native Word comments |
| semantic | Optional injected reviewer interface |
| cli | Typer commands and JSON output |

Semantic review is read-only and returns paragraph-indexed suggestions; the caller must explicitly choose to use them for annotation. Provider integration belongs in separate optional adapters. Skill, MCP and GUI adapters can call inspect_document, lint, format_document, annotate, verify and review_document directly. No adapter is installed in this release.

## Rule schema

Specify a JSON object with name, body_style, font_size_pt, line_spacing and margin_cm. Unknown fields are rejected. Paragraph indices are zero-based and refer to the original document's top-level paragraphs.

## Safety model

Formatting operates on a new copy, checks the resulting package before publication, and exclusively creates the destination. Integrity verification is conservative, depending on preserved OOXML structure and package bytes. It excludes allowed formatting properties and new comment infrastructure. Word rendering and arbitrary third-party OOXML extensions are outside the guarantees of this MVP.
