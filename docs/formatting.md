# YAML formatting and safety

## Commands

```bash
paperlint check manuscript.docx --rules rules/university.example.yaml
paperlint format manuscript.docx --rules rules/university.example.yaml --dry-run
paperlint format manuscript.docx --rules rules/university.example.yaml --output formatted.docx
```

check emits JSON by default; --format markdown and --format terminal are also available. The existing lint alias and positional format output remain supported. Without --output, the destination is manuscript.formatted.docx beside the source. Existing destinations are rejected. --dry-run returns the full plan without creating a DOCX.

The plan includes changes (rule ID, location, effective original and requested value, local XML path, before and after attributes), skipped entries (location, reason), change_count and before findings. A successful write also reports integrity, output path and after findings. Candidate text/structure warnings do not become edits.

## Schema

All units are explicit. Page sizes and margins use cm, font size/paragraph spacing/indent/border width use pt, line_spacing is a multiplier. Font sizes are representable in half-points. Heading keys range from 1 to 9. Unknown keys and duplicate YAML mapping keys are rejected. The safe YAML loader does not execute Python tags. JSON rules remain supported.

| YAML key | Scope |
| --- | --- |
| page | Width, height, and individual top/bottom/left/right margins |
| body | Configured body paragraph style |
| title | Title style |
| headings | Heading level -> paragraph format |
| abstract | Recognized abstract heading/body |
| keywords | Recognized keyword paragraph |
| caption | Explicit caption style |
| references | Recognized bibliography heading/entries |
| table | Alignment and six standard table border edges |

Paragraph profiles accept font_name (Latin), east_asia_font, font_size_pt, line_spacing, space_before_pt, space_after_pt, first_line_indent_pt (negative for hanging indentation), and alignment (left, right, center, both/justify). Omitted profile properties are unconstrained. When loading YAML or JSON files, an absent body or page profile leaves that scope unchanged unless explicit legacy flat properties are provided. Do not mix flat and nested settings for the same scope. Calling RuleSet() directly or omitting --rules still selects the built-in defaults. For table border: single, specify border_width_pt explicitly to override the direct-profile default of 0.5 pt.

Table alignment means placement of the table on the page; cell content alignment is outside this version. Table border is single or none, optional border_width_pt. The formatter conservatively skips tables with floating placement, nested tables, tracked property changes or cell-level border overrides. Conditional table styles and advanced themed borders are not fully resolved.

## Safety boundary

The planner builds changes from the original document in memory; dry-run and actual execution use the same planner. Direct XML formatting properties are added or updated in schema order. Paragraph text, run text, fields, bookmarks, relationships and media are not rebuilt. The formatter copies every package entry except word/document.xml as identical uncompressed bytes, including existing comment parts and relationships. The integrity check allows only the selected formatting attributes and validates preserved comment anchors. It runs before publishing the new output file.

Supported paragraph roles use observable styles, outline levels or explicit section markers. Contextual abstract/reference identification is heuristic; users should inspect the plan. Unstyled candidate captions are skipped. Complex paragraphs containing formulas, hyperlinks, fields, drawings, note references or revisions are skipped. Character-based indentation, automatic spacing, complex scripts, tracked formatting, signed packages and other unsupported structures are conservatively handled. Only top-level main-document paragraphs and tables are formatted. Headers, footers, notes, nested table content, list numbering, text boxes, page breaks, section references, footnote settings and content controls are not targeted. Formatting operates on direct properties and uses style/theme inheritance where resolved. The actual Word layout, pagination, font substitution and overflow are not validated by the engine.

Repeated application of the same rules is tested to yield an empty change plan and identical package entry bytes for supported scenarios.

The supplied YAML is an illustrative academic format, with no claim of affiliation with a real institution or publication.
