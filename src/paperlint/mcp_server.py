"""Official MCP Python SDK stdio server for a private, configured workspace."""
import argparse
import json
from typing import Literal

import yaml
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import ValidationError

from .integrity import IntegrityError
from .mcp_approval import ApprovalRequired
from .mcp_safety import AccessError
from .mcp_service import PaperLintService, safe_result
from .review_models import ProposedIssue

Policy = Literal["general", "format", "review", "strict"]
Provider = Literal["offline", "openai-compatible"]
MAX_RESULT_BYTES = 2 * 1024 * 1024
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
LOCAL_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def response(payload, *, error=False):
    encoded = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(encoded.encode("utf-8")) > MAX_RESULT_BYTES:
        result = payload.get("result", {})
        if payload.get("status") in {"published", "draft_created"}:
            # Publication already happened after validation; retain that fact
            # even when the detailed report cannot fit in a tool response.
            compact = {key: result[key] for key in ("output", "comments_added", "status", "evidence_count")
                       if key in result}
            if "integrity" in result:
                integrity = result["integrity"]
                compact["integrity"] = {key: integrity[key] for key in
                    ("valid", "status", "summary", "word_rendering", "unsupported_checks") if key in integrity}
            payload = {"ok": True, "status": payload["status"], "result": compact, "report_truncated": True,
                       "message": "Output was published; use the local CLI for the complete report."}
        else:
            payload = {"ok": False, "status": "response_too_large",
                       "error": {"code": "response_too_large", "message": "Result exceeds MCP response limit; use local CLI for full report."}}
            error = True
        encoded = json.dumps(payload, ensure_ascii=False)
    return CallToolResult(content=[TextContent(type="text", text=encoded)],
                          structuredContent=payload, isError=error)


def invoke(operation, method, *args, **kwargs):
    try:
        result = method(*args, **kwargs)
        valid = result.get("valid", result.get("integrity", {}).get("valid", True))
        if operation == "validate_rules":
            validation = result["validation"]
            valid = validation.get("schema_valid", False) and not (
                validation.get("conflicts") or validation.get("schema_issues") or validation.get("compile_error"))
        status = ("blocked" if not valid else "preview_ready" if operation == "preview_format" else
                  "draft_created" if operation == "build_rules" else
                  "published" if operation in {"format_document", "review_document", "insert_comments"} else "completed")
        return response({"ok": bool(valid), "status": status, "result": result}, error=not valid)
    except ApprovalRequired as error:
        return response({"ok": False, "status": "approval_required", "approval": error.view}, error=True)
    except IntegrityError as error:
        report = dict(error.report)
        report.update(before="workspace input snapshot", after="unpublished candidate", published=False)
        return response({"ok": False, "status": "blocked",
                         "error": {"code": "integrity_failed", "message": "OOXML integrity validation failed."},
                         "result": safe_result(report)}, error=True)
    except AccessError as error:
        return response({"ok": False, "status": "blocked",
                         "error": {"code": "access_or_approval_denied", "message": str(error)}}, error=True)
    except ValidationError as error:
        issues = [{"location": ".".join(str(part) for part in issue["loc"]), "type": issue["type"]}
                  for issue in error.errors(include_input=False, include_context=False, include_url=False)]
        return response({"ok": False, "status": "error", "error": {"code": "schema_validation_failed",
                         "message": "Input or rule schema validation failed.", "issues": issues}}, error=True)
    except (yaml.YAMLError, json.JSONDecodeError):
        return response({"ok": False, "status": "error",
                         "error": {"code": "invalid_rules", "message": "Could not parse rule file."}}, error=True)
    except OSError:
        return response({"ok": False, "status": "error",
                         "error": {"code": "file_error", "message": "File access or exclusive output creation failed."}}, error=True)
    except ValueError as error:
        # Draft state and digest checks are safe, useful diagnostics. Avoid
        # echoing arbitrary model/document data or staging paths from errors.
        message = str(error)
        if message.startswith(("Rule bundle is draft", "Approved rule bundle changed", "No accepted executable rules",
                               "Set PAPERLINT_API_KEY", "API base must", "Manuscript exceeds")):
            safe_message = message
        else:
            safe_message = "Operation rejected. Check document, rule schema and requested parameters locally."
        return response({"ok": False, "status": "error",
                         "error": {"code": "invalid_input", "message": safe_message}}, error=True)
    except Exception:  # noqa: BLE001 - never expose library exceptions over MCP
        # Avoid leaking source text, API credentials or internal paths from
        # unexpected library exceptions. The process remains available.
        return response({"ok": False, "status": "error",
                         "error": {"code": "processing_failed", "message": "Processing failed; inspect the file using the local CLI."}}, error=True)


def create_server(root, approval_dir, *, allow_external=False):
    service = PaperLintService(root, approval_dir, allow_external=allow_external)
    server = FastMCP("PaperLint", instructions=(
        "Local, offline-first academic DOCX tools. All paths are relative to the configured workspace. "
        "Do not invoke the independent approval command on behalf of the user. A preview identifier is "
        "not approval. The human must personally approve writing or text release in a trusted local terminal. "
        "External review is disabled by default and requires explicit server enablement and human approval."
    ))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def inspect_document(source: str, include_text: bool = False, request_id: str | None = None) -> CallToolResult:
        """Inspect document structure. Manuscript text is withheld unless independently approved."""
        return invoke("inspect_document", service.inspect_document, source, include_text, request_id)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def check_document(source: str, rules: str | None = None, include_text: bool = False,
                       request_id: str | None = None) -> CallToolResult:
        """Run deterministic lint rules; findings are reported without changing the document."""
        return invoke("check_document", service.check_document, source, rules, include_text, request_id)

    @server.tool(annotations=LOCAL_WRITE, structured_output=False)
    def build_rules(sources: list[str], output: str, previous: str | None = None) -> CallToolResult:
        """Build a new draft YAML from local PDF, DOCX, TXT or Markdown guidelines. Never approve it."""
        return invoke("build_rules", service.build_rules, sources, output, previous)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def validate_rules(rules: str, include_text: bool = False, request_id: str | None = None) -> CallToolResult:
        """Validate a rule schema, conflict state and approval status; drafts remain unusable for formatting."""
        return invoke("validate_rules", service.validate_rules, rules, include_text, request_id)

    @server.tool(annotations=LOCAL_WRITE, structured_output=False)
    def preview_format(source: str, output: str, rules: str | None = None) -> CallToolResult:
        """Preview deterministic modifications and issue a single-use approval request. Creates no DOCX."""
        return invoke("preview_format", service.preview_format, source, output, rules)

    @server.tool(annotations=LOCAL_WRITE, structured_output=False)
    def format_document(source: str, output: str, preview_id: str, rules: str | None = None) -> CallToolResult:
        """Publish a new formatted DOCX only after the human independently approves this exact preview."""
        return invoke("format_document", service.format_document, source, output, preview_id, rules)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=True), structured_output=False)
    def review_document(source: str, output: str, profile: Literal["academic"] = "academic",
                        provider: Provider = "offline", request_id: str | None = None) -> CallToolResult:
        """Request confirmation then create academic review comments. External provider is opt-in and separately authorized."""
        return invoke("review_document", service.review_document, source, output, profile, provider, request_id)

    @server.tool(annotations=LOCAL_WRITE, structured_output=False)
    def insert_comments(source: str, output: str, issues: list[ProposedIssue],
                        request_id: str | None = None) -> CallToolResult:
        """Request confirmation and insert exact-range academic suggestions using native Word comments."""
        return invoke("insert_comments", service.insert_comments, source, output, issues, request_id)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def compare_documents(original: str, modified: str, policy: Policy = "general",
                          include_text: bool = False, request_id: str | None = None) -> CallToolResult:
        """Compare two local DOCX packages, returning expected, unexpected and unsupported checks."""
        return invoke("compare_documents", service.compare_documents, original, modified, policy, include_text, request_id)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def validate_document(original: str, modified: str, policy: Policy = "general",
                          include_text: bool = False, request_id: str | None = None) -> CallToolResult:
        """Validate structural integrity of before/after DOCX files; blocked changes are tool errors."""
        return invoke("validate_document", service.validate_document, original, modified, policy, include_text, request_id)

    return server


def main():
    parser = argparse.ArgumentParser(description="PaperLint local stdio MCP Server")
    parser.add_argument("--root", required=True, help="Existing dedicated manuscript workspace")
    parser.add_argument("--approval-dir", required=True, help="Existing private user approval directory, outside the workspace")
    parser.add_argument("--allow-external-review", action="store_true", help="Permit requesting explicit approval for an external reviewer")
    args = parser.parse_args()
    try:
        server = create_server(args.root, args.approval_dir, allow_external=args.allow_external_review)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
