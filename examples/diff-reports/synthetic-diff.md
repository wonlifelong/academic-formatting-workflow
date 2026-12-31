# PaperLint integrity report

- Status: BLOCKED
- Scope: OOXML structural validation; Microsoft Word rendering not executed.
- Policy: format
- Before: synthetic-before.docx
- After: synthetic-after.docx
- Formatting: 1; content: 3; annotations: 0; unexpected: 3

| Classification | Category | Location | Change | Before | After | Expected | Reason |
| --- | --- | --- | --- | --- | --- | --- | --- |
| content | table | word/document.xml#/document[1]/body[1]/tbl[1]/row[1]/cell[1] | modified | {&quot;grid_span&quot;: null, &quot;paragraphs&quot;: [&quot;0.05&quot;], &quot;vertical_merge&quot;: null} | {&quot;grid_span&quot;: null, &quot;paragraphs&quot;: [&quot;0.06&quot;], &quot;vertical_merge&quot;: null} | false | — |
| content | text | word/document.xml#/document[1]/body[1]/tbl[1]/tr[1]/tc[1]/p[1] | modified | 0.05 | 0.06 | false | — |
| formatting | formatting | word/document.xml#/document[1]/body[1]/p[1]/r[1]/rPr[1]/sz[1] | modified | {&quot;val&quot;: &quot;18&quot;} | {&quot;val&quot;: &quot;24&quot;} | true | — |
| content | structure | word/document.xml | modified | b0f30c062bd707f54ed60302bc5094b69afe426404aa5768001c2dcef6bb1441 | 96179b87b4b70ac9984639d677ba17afdef09179bd5f6f1359537a9b684b0831 | false | Protected XML differs after normalizing allowed changes |

## Checks not executed or not fully supported
- word_rendering — not_run: Microsoft Word rendering and pagination were not executed.
- full_ooxml_xsd — not_run: Full ECMA-376/ISO 29500 schema and compatibility validation was not executed.
- field_evaluation — not_run: Word field recalculation, REF target display and Zotero citation refresh were not executed.
- zotero_semantics — not_run: Zotero field instructions are compared verbatim; reference database and CSL metadata validity were not evaluated.
- external_targets — not_run: External relationship targets are not contacted or validated for reachability.
- visual_equivalence — not_run: Font substitution, image display and mathematical visual equivalence were not evaluated.

## Before package checks
- zip_container: passed
- content_types: passed
- relationships: passed
- xml_well_formed: passed
- relationship_references: passed
- section_references: passed
- note_references: passed
- bookmark_pairs: passed
- comment_references: passed
- field_structure: passed
- cross_reference_targets: passed

## After package checks
- zip_container: passed
- content_types: passed
- relationships: passed
- xml_well_formed: passed
- relationship_references: passed
- section_references: passed
- note_references: passed
- bookmark_pairs: passed
- comment_references: passed
- field_structure: passed
- cross_reference_targets: passed
