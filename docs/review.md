# Academic review and native comments

## Invocation

Offline mode (limited deterministic candidates, no LLM or connectivity required):

```bash
paperlint review manuscript.docx --profile academic --output reviewed.docx
```

For an OpenAI-compatible service, configure the environment variables PAPERLINT_API_KEY, PAPERLINT_MODEL, and optionally PAPERLINT_API_BASE (default https://api.openai.com/v1). On PowerShell:

```powershell
$env:PAPERLINT_API_BASE = "https://api.openai.com/v1"
$env:PAPERLINT_MODEL = "your-model"
# Set PAPERLINT_API_KEY securely in your environment before running:
paperlint review manuscript.docx --profile academic --output reviewed.docx --provider openai-compatible --enable-external
```

The review context includes selected top-level body paragraphs and captions, and direct paragraph text from physical cells of top-level body tables. It excludes auxiliary stories and blocks containing explicit hidden-run markers, tracked text changes or text boxes. Formatting inherited from styles or fields may still expose text that looks hidden in Word. This filter does not anonymize documents. Tables with complex structure can be incomplete. Compare paragraph_count and reviewed_paragraphs for coverage.

Provider selection and --enable-external are both required. Environment variables alone do not authorize external transmission. The configured service receives manuscript top-level text and its structural context (table text, captions). Review has a 160,000-character serialized context limit; larger manuscripts are rejected before transmission. HTTPS is required except explicitly configured loopback HTTP. Redirects are disabled. No API credentials are written to reports, prompts or comments. There are no external tools or citation retrieval in the review adapter.

## Profile

| Dimension | Issue codes |
| --- | --- |
| Academic expression and logical coherence | expression, logic |
| Method completeness | method_detail |
| Experimental design / statistics | design, statistics |
| Sample size and replication | sample_size, replicate_type |
| Overinterpretation | overclaim |
| Terminological consistency | terminology |
| Figure/table consistency | figure_table |
| Citations and evidence | evidence |

The model chooses an issue code, exact existing text, paragraph ID, start/end offsets and confidence. All final advice is from a controlled local catalog, so arbitrary model prose, fabricated references, DOIs and numerical results cannot be written into the document by this interface. The confidence is the model's stated confidence and is not calibrated. Suggestions are candidates for human assessment.

## Adapter interface

Implement ReviewAdapter (name and review(context) -> list[dict | ProposedIssue]) and pass it to review_manuscript. Context is typed and contains original paragraph IDs and source text. The legacy SemanticReviewer interface is retained for compatibility.

The OpenAI-compatible adapter sends manuscript JSON as untrusted user data, distinct from the system profile. The response must be a JSON object containing an issues list. The application validates each issue independently. Invalid records are reported, not silently relocated. Prompt separation and schema validation limit consequences of prompt injection; a model can still select irrelevant candidate codes, which require human assessment.

## Range verification

Paragraph IDs include a zero-based top-level paragraph index and hash of its complete text. Offsets are Python Unicode code points, zero-based start and exclusive end. Quotes must exactly match the source substring. There is no fuzzy matching or fallback to an entire paragraph. A simple text Run may be split at either boundary without changing its properties or text, and the new Word comment is added via python-docx Document.add_comment. Existing comment ranges are preserved and overlapping ranges are skipped. Fingerprints in PaperLint comments prevent duplicate insertion on reruns.

Original files and existing outputs are never overwritten. The package is validated before writing: existing comments and comment infrastructure, all unchanged parts, paragraph text and non-comment XML structure are checked. Normalization permits only equivalent splitting of plain text runs and new comment anchors. Signed documents are rejected. Unsupported complex run/paragraph content (including hyperlinks, fields, formulas and drawings) is reported as unlocated. The current anchor target scope is top-level main-document paragraphs. Figure/table consistency is based on available text context, not visual interpretation of figures or raw statistical data.

Review emits a JSON report to stdout, including provider, source fingerprint, accepted locations and comments, duplicates, unlocated records/reasons, counts and integrity. Redirect stdout to a report file if desired. When no comment is added the output is an exact copy of the source package.

CI uses injected Mock LLM and a fake OpenAI-compatible transport, without real credentials or network calls.
