# PaperLint

**Tell your AI Agent where you want to publish. Let PaperLint handle the formatting.**

[简体中文](README.zh-CN.md) · [Worked example](examples/venue/README.md) · [Install](#installation) · [Quick Start](#quick-start)

Send this to a web-enabled Agent. You can keep the manuscript private while it checks the requirements.

> I’m preparing an initial research article submission to PLOS ONE. Read AGENTS.md and the PaperLint Skill at https://github.com/wonlifelong/academic-formatting-workflow and check the journal’s current official instructions. Cite each source, separate formatting rules from manual checks and show me a draft. Do not upload or modify my manuscript.

For conferences, add the year, track, paper type and whether this is an anonymous review copy or the camera-ready version.

The [PLOS ONE guide](https://journals.plos.org/plosone/s/submission-guidelines) illustrates why the distinction matters. PaperLint can draft a double-spacing rule for body paragraphs. Check columns, page numbers and continuous line numbers separately. [See the excerpts and reproduce the draft](examples/venue/README.md).

Your Agent supplies web access. PaperLint processes local files offline. A chat-only Agent can return a checklist. Applying changes requires a local CLI or MCP setup, human rule confirmation and approval of the preview.

## One manuscript, two layouts

These custom profiles are independent of the PLOS ONE example above. [View the original](examples/submission/draft.png)

An editor asks for double spacing so reviewers have room to annotate. A conference wants a compact one-page summary. Start with [the same study of shade and pavement temperature](examples/submission/draft.docx). Follow Table 1 down the page as the spacing changes.

| Journal review copy · [Word](examples/submission/journal.docx) | Conference short paper · [Word](examples/submission/conference.docx) |
| --- | --- |
| ![Double spacing and a left-aligned caption](examples/submission/journal.png) | ![Single spacing and centered title and caption](examples/submission/conference.png) |
| 12 pt body, 24 pt first-line indent, 3 cm margins | 10 pt justified body, 2 cm margins |
| [Journal rules](examples/submission/journal.yaml) | [Conference rules](examples/submission/conference.yaml) |

These are equal-scale crops of page one exported from Microsoft Word. The data are fictional and both profiles are teaching examples. **PaperLint runs offline by default, without an API key.**

> **Submitting to a two-column conference?** Start with the organizer’s Word template. Keep the sections, column widths and author block in place. PaperLint does not create a two-column layout or enforce page limits. Start with body-only checks to avoid changing template margins.

## Important notice

> **Pre-release software. Work on a copy and retain the original.** PaperLint can miss errors, raise false alarms or produce an unintended layout. A passing integrity check covers only the reported structural checks. Open the result in Word and verify data, equations, references, tracked changes and pagination before submission.
>
> Examples have no institutional endorsement. The tool cannot certify academic integrity, methodological correctness, compliance with a journal or acceptance. Check every AI suggestion against the original research and applicable rules. Authors make the final submission decisions.
>
> **Keep unpublished material private.** Review copies can retain identities, comments, revisions and hidden content. Reports and drafts can contain verbatim excerpts. Do not publish them in issues, logs or commits. External review and Agent hosts can transmit sensitive material. Confirm authorization and the recipient before sharing. Read the [privacy and security guide](SECURITY.md) and [MIT warranty disclaimer](LICENSE).

## Installation

Start in the extracted repository root with Python 3.11+ (the declared requirement). Activate the environment using **one** platform command, then run the installation block. If PowerShell blocks activation, call `.venv\Scripts\python.exe` and the installed executables in that directory directly.

```bash
python -m venv .venv
```

Windows PowerShell

```powershell
.\.venv\Scripts\Activate.ps1
```

macOS / Linux

```bash
source .venv/bin/activate
```

```bash
python -m pip install .
paperlint --help
```

## Quick Start

After [installation](#installation), open a terminal at the repository root. Preview both plans without writing a document.

```bash
cd examples/submission
paperlint format draft.docx --rules journal.yaml --dry-run
paperlint format draft.docx --rules conference.yaml --dry-run
```

The sample produced 23 proposed property edits for the journal and 28 for the conference. These counts describe formatting changes, not research errors. After checking the plans, create and validate two fresh copies.

```bash
paperlint format draft.docx --rules journal.yaml --output my-journal.docx
paperlint format draft.docx --rules conference.yaml --output my-conference.docx
paperlint validate draft.docx my-journal.docx --policy format
paperlint validate draft.docx my-conference.docx --policy format
cd ../..
```

**What should you check?** Open both copies in Word. Compare the line spacing in Section 1 and the alignment of the table caption. The West gate row should still read 27.2 and 35.6. Inspect unexpected changes and unsupported checks in each report.

**Try your own guidelines.** If the venue only specifies 12 pt body text and 1.5 line spacing, keep just the block below in a new YAML file. The body profile targets ordinary Normal-style paragraphs by default. Exact 18 pt leading is different from a 1.5 multiplier and needs separate verification in Word.

```yaml
body:
  font_size_pt: 12
  line_spacing: 1.5
```

### Try the separate comment example

Use a fresh checkout or new output names. The sample generator also refuses to overwrite files.

```bash
python examples/create_sample.py
paperlint inspect examples/sample.docx
paperlint rules validate rules/university.example.yaml
paperlint check examples/sample.docx --rules rules/university.example.yaml --format terminal
paperlint format examples/sample.docx --rules rules/university.example.yaml --dry-run
```

The sample intentionally triggers findings. Exit 1 from check means findings, including review candidates. Read stderr for execution errors. JSON is the default, and Markdown is available via `--format markdown`. Inspect the plan and skipped locations before proceeding.

## Automatic formatting

Run only after accepting the preview. The formatter edits selected properties in place inside a new package and checks it before publication. A failing comparison exits nonzero. Inspect unexpected changes and unsupported checks before sharing the output.

```bash
paperlint format examples/sample.docx --rules rules/university.example.yaml --output formatted.docx
paperlint validate examples/sample.docx formatted.docx --policy format
paperlint diff examples/sample.docx formatted.docx --policy format --format html --report changes.html
paperlint format formatted.docx --rules rules/university.example.yaml --dry-run
```

## Native Word comments

```bash
paperlint review formatted.docx --profile academic --output reviewed.docx
paperlint validate formatted.docx reviewed.docx --policy review
```

The offline example flags “three replicates” for clarification. Open the Review pane and inspect the exact selection. Review checks paragraph ID, Unicode offsets and quote, skips overlaps and reports unlocated suggestions. The legacy annotate command attaches paragraph-level notes.

## YAML rules

Save this illustrative profile as lab.yaml and replace the example rules path above. It has no institutional endorsement. File-based policies leave unspecified paragraph and page properties alone. Omitting the file selects built-in defaults. Units are points, line multiples and centimetres.

```yaml
name: Lab example
body:
  font_name: Times New Roman
  east_asia_font: 宋体
  font_size_pt: 12
  line_spacing: 1.5
headings:
  1:
    alignment: center
page:
  left_cm: 3
```

```bash
paperlint rules build examples/guideline.example.md --output draft.yaml
paperlint rules explain draft.yaml
paperlint rules confirm --help
```

Rule Builder extracts explicit patterns from DOCX, text-layer PDF, TXT and Markdown. Check provenance, resolve conflicts and confirm individual decisions before using a generated bundle. Scanned pages require external transcription or OCR.

## Skill and MCP

```bash
python -m pip install ".[mcp]"
paperlint-mcp --help
paperlint-mcp-approve --help
```

Copy [the Skill folder](skills/paperlint) into the host’s skills directory and reload the host. Configure the [stdio example](examples/mcp-config.example.json) with absolute paths to the executable, a dedicated workspace and a separate private approval directory. See [setup and approval flow](docs/agent-integration.md). Use relative tool paths. A human approves the exact pending operation from a trusted terminal. Keep approval storage and terminal access isolated from the Agent.

## Privacy and security

Reports and drafts can contain manuscript text. Protect them like the manuscript. MCP limits paths, ZIP expansion and XML parsing. Run untrusted files in isolation. Local CLI paths have the invoking user's permissions. MCP metadata can reach the host model. Text release requires separate approval.

External review sends paragraph text, extracted table data and captions. Use only with permission, a trusted endpoint and environment variables PAPERLINT_API_KEY, PAPERLINT_MODEL and optionally PAPERLINT_API_BASE. The CLI requires both `--provider openai-compatible` and `--enable-external`. MCP additionally requires server opt-in and a local receipt. Treat all suggestions as hypotheses.

## Known limitations and roadmap

Complex fields, revisions, floating objects and inherited layouts may be skipped or misclassified. Font substitution and visual pagination require manual inspection. Structural checks cannot certify Word rendering or scientific validity. Next priorities are Word round trips, more real-world fixtures, stronger isolation and a GUI.

For development install `python -m pip install -e ".[dev,mcp]"` and run `python -m pytest -q`.

[Formatting](docs/formatting.md) · [Rule Builder](docs/rule-builder.md) · [Review](docs/review.md) · [Integrity](docs/integrity.md) · [Release audit](docs/release-audit.md) · [MIT](LICENSE)

## Features and status

| Status | Scope |
| --- | --- |
| Implemented | DOCX inspection, selected inherited style checks, formatting plans, native comments on supported ranges, OOXML comparisons, CLI and ten stdio MCP tools. |
| Experimental | Role and numbering inference, punctuation, units, acronym and citation candidates, guideline extraction, offline and optional model-assisted review. |
| Planned | Graphical review of changes and a broader library of consented regression documents. |
| Unverified | Desktop Word rendering, Zotero refresh, live model responses, third-party Agent hosts and the full OS/Python matrix. |
