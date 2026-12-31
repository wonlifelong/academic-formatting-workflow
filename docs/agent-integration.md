# PaperLint Agent integration

## Privacy boundary

The approval directory argument shown to the host is a placeholder. The operator supplies the real directory locally. The trusted terminal shows the full endpoint, model and operation details where relevant. Do not treat a redacted preview as the complete approval record. Inspect the complete local dry run before approving large plans.

Default inspections omit custom style names. Rule bundle validation returns counts for conflicts, schema issues, unresolved items and limitations, plus a boolean compile_error. Full evidence requires an explicit text release. Format previews redact string values and raw attributes. Relative paths, fingerprints, locations, structure and numeric findings may still identify a document. Use a dedicated workspace and read [SECURITY.md](../SECURITY.md).

## Install

Use Python 3.11+ and create a virtual environment in the project. Activate it, then install the optional MCP feature:

```bash
python -m pip install -e ".[mcp]"
```

Development and protocol tests:

```bash
python -m pip install -e ".[dev,mcp]"
python -m pytest -q
```

Prepare two existing, disjoint directories. The first is a dedicated local manuscript workspace. The second is a private approval directory controlled by the human operator. On POSIX:

```bash
mkdir -p ~/paperlint-workspace
mkdir -m 700 ~/paperlint-private-approvals
paperlint-mcp --root ~/paperlint-workspace --approval-dir ~/paperlint-private-approvals
```

On Windows, create two sibling directories under a user-controlled location with private ACLs. No documents need to reside in the PaperLint source repository. The server exposes only stdio transport. The owner must configure the workspace from the host, not through tool arguments.

An example host JSON configuration is [mcp-config.example.json](../examples/mcp-config.example.json). Replace the paths. For an MCP host using TOML, the equivalent configuration is:

```toml
[mcp_servers.paperlint]
command = "paperlint-mcp"
args = ["--root", "/absolute/paperlint-workspace", "--approval-dir", "/absolute/private-approvals"]
```

Use the actual installed executable or virtual-environment path when the host does not inherit PATH.

## Skill installation

Copy the complete [skills/paperlint](../skills/paperlint) directory, including SKILL.md, into the host's user skills folder (for Codex, normally ~/.codex/skills/paperlint). Ensure the Python package/MCP server is configured separately. Restart or reload the host's skill discovery as necessary. Invoke the skill with the user's explicit formatting/review request; the skill does not enable external upload or automatically grant confirmation.

## Tool contract

All paths are workspace-relative. File outputs must be absent, with an existing valid parent directory.

| Tool | Arguments | Result |
| --- | --- | --- |
| inspect_document | source, include_text?, request_id? | Structure and stable paragraph IDs; default metadata only |
| check_document | source, rules?, include_text?, request_id? | Deterministic findings, count and fingerprints |
| build_rules | sources[], output, previous? | New draft YAML and validation state |
| validate_rules | rules, include_text?, request_id? | Schema, conflicts, approval status and readiness |
| preview_format | source, output, rules? | Full deterministic local plan, preview ID and approval instructions |
| format_document | source, output, preview_id, rules? | Confirmed new DOCX and structural integrity report |
| review_document | source, output, profile?, provider?, request_id? | Pending approval or reviewed DOCX with native comments |
| insert_comments | source, output, issues[], request_id? | Pending approval or exact-range native comments |
| compare_documents | original, modified, policy?, include_text?, request_id? | Difference report with expected/unexpected/unsupported checks |
| validate_document | original, modified, policy?, include_text?, request_id? | Same validation engine, invalid results are MCP tool errors |

Optional rule files are confirmed Rule Builder bundles or directly authored JSON/YAML. Missing rule files use illustrative built-in defaults, shown in the preview. The MCP server cannot confirm Rule Builder drafts; the user uses the existing rules confirm CLI manually.

For insert_comments, each issue uses paragraph_id, start, end, quote, issue_code, confidence. The IDs and anchor_text are available from an independently approved inspect_document(include_text=true). Offsets are Unicode code points, start inclusive and end exclusive. Supported issue codes are expression, logic, method_detail, design, statistics, sample_size, replicate_type, overclaim, terminology, figure_table and evidence. The original issue quote must match exactly. The catalog controls comment wording; arbitrary free-form generated citations or research results are not inserted.

## Confirmed workflow

1. Inspect and check, then present findings to the user.
2. Call preview_format with the intended output path. It returns a plan and preview_id. It creates no manuscript.
3. Show the user the plan, fingerprints, skipped changes and the approval command from the response.
4. The human opens a separate trusted local terminal and runs the provided command, for example:

```bash
paperlint-mcp-approve --approval-dir /absolute/private-approvals --request <request-id>
```

The terminal shows the operation, details and a fresh challenge. Only the human enters the exact confirmation phrase. Piped confirmation is rejected. The MCP tools do not expose an approval operation, the challenge, or a confirm=true switch.

5. After the user confirms, invoke format_document with the same input paths, output and preview_id.
6. Validate the result with validate_document(..., policy="format"), report any unsupported checks, and deliver the new file.

Requests expire after 15 minutes, and are bound to operation, exact source/rules bytes, intended output and (for formatting) the plan SHA-256. The server consumes a receipt before execution. Restart, denial, expired/request mismatch, input changes and replay cannot authorize a write. A missing receipt returns approval_required. Approval state is deliberately outside the workspace. A local process with the same operating-system account and shell/filesystem privileges could impersonate the operator; configure the host so agents cannot access the private approval directory or execute the approval program on behalf of the user. The server does not equate agent-generated MCP elicitation responses with human authorization.

For review_document and insert_comments, first call without request_id to obtain an approval request. The second call repeats the exact arguments and supplies request_id after human approval. Inserting comments or review suggestions creates a new file even when no suitable range is found; consult localized, unlocated and duplicates in the result.

## External review and manuscript privacy

Local offline review is the default. External calls are impossible unless the server owner explicitly adds --allow-external-review at launch. To use a configured OpenAI-compatible API, the owner sets PAPERLINT_API_KEY, PAPERLINT_MODEL and optionally PAPERLINT_API_BASE in the environment. Do not put secrets in MCP configuration examples, tool parameters, logs or chat.

Even when the flag is enabled, provider="openai-compatible" creates a separate approval request identifying the endpoint, model, source fingerprint, intended output and the exact data scope. No request is sent to the API before the human approves that binding. A changed provider/endpoint/model or source requires a new request. Manuscript content is treated as untrusted data throughout.

The inspect, check and comparison tools return metadata and redacted excerpts by default. Requesting include_text=true requires independent approval to return manuscript or guideline text to the host, which may process tool results through its own AI infrastructure. Local outputs reside solely in the configured workspace.

## Security boundary and failure states

The server stages bounded input bytes into server-owned temporary files. It rejects absolute/drive/UNC paths, traversal, encoded paths, symlinks, junction/reparse points, hardlinked inputs and alternate data streams. POSIX paths are opened relative to checked directory descriptors with no-follow; Windows checks resolved paths, reparse points, file identities and opened file handle paths. Exclusive new-file creation prevents overwrites, and document candidates are validated before publication.

DOCX screening occurs before passing content to parsers. Limits are 64 MiB compressed input, 2,500 entries, 64 MiB per entry, 24 MiB per XML part, 256 MiB expanded package and a 500:1 compression ratio for entries at least 1 MiB. It rejects suspicious/duplicate ZIP paths, symlink entries, encryption, malformed XML, DTDs and entity declarations, and verifies entry sizes/CRC. YAML aliases, excessive nesting and excessive input sizes are rejected; guidelines and responses have separate size limits. These controls protect the MCP tool boundary; they are not an OS sandbox against unrelated processes with equivalent filesystem privileges. PDF extraction remains subject to the underlying parser's limits; no active PDF content is executed.

A JSON response contains ok, status, and result or error, with approval metadata for pending operations. Invalid documents, denied access and unapproved operations set the MCP isError flag and never advertise a published file. Integrity failures include redacted structural results. Full results above the response budget should be inspected with the local CLI after user authorization.

## Local CLI

```bash
paperlint inspect manuscript.docx
paperlint check manuscript.docx --rules university.yaml
paperlint format manuscript.docx --rules university.yaml --dry-run
# Human approval must occur before this write.
paperlint format manuscript.docx --rules university.yaml --output formatted.docx --diff-report diff.html
paperlint validate manuscript.docx formatted.docx --policy format
```

The CLI intentionally provides independent direct user control. An agent must not use it to circumvent the MCP approval gate. Word rendering, full OOXML XSD validation, visual equivalence and real Zotero/database refresh are explicitly not_run.

## Tests

```bash
python -m pytest -q tests/test_mcp.py
python -m pytest -q
```

The protocol suite launches the official MCP SDK server over stdio, lists the ten tools, runs inspection/check/build/validation/preview/confirmation/format/compare/review/insert-comment flows, and verifies path, ZIP/XML, approval, privacy and no-overwrite checks. Tests simulate a human-operated approval terminal and mock external review. They never call a real API.
