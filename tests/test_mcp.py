"""MCP service and live stdio protocol regression tests; all approvals are mocked."""
import asyncio
import json
import os
import stat
import sys
from datetime import timedelta
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from docx import Document
from docx.shared import Pt

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from paperlint.mcp_approval import ApprovalRequired, approve_request
from paperlint.mcp_safety import DOCX, AccessError, Workspace, screen_docx, screen_yaml
from paperlint.mcp_service import PaperLintService
from paperlint.review_models import paragraph_id


@pytest.fixture
def workspace(tmp_path):
    root, approvals = tmp_path / "workspace", tmp_path / "approvals"
    root.mkdir()
    approvals.mkdir(mode=0o700)
    if os.name != "nt":
        approvals.chmod(0o700)
    doc = Document()
    doc.add_paragraph("Confidential manuscript: the experiment used three replicates.").runs[0].font.size = Pt(9)
    doc.save(root / "source.docx")
    (root / "rules.yaml").write_text("body:\n  font_size_pt: 12\n  line_spacing: 1.5\n", encoding="utf-8")
    (root / "guide.txt").write_text("正文：字号14磅", encoding="utf-8")
    return root, approvals


def human_test_approval(directory, request):
    # Simulate the independent human terminal in an isolated test. This
    # function is never exposed through MCP or the production CLI arguments.
    return approve_request(directory, request, input_fn=lambda prompt: prompt.split("type ", 1)[1].removesuffix(": "),
                           output_fn=lambda message: None)


def test_workspace_path_security(workspace, tmp_path):
    root, _ = workspace
    outside = tmp_path / "outside.docx"
    outside.write_bytes((root / "source.docx").read_bytes())
    guard = Workspace(root)
    for value in ("../outside.docx", str(outside), "C:\\Windows\\file.docx", "C:file.docx",
                  "//server/share/file.docx", "%2e%2e/outside.docx", "source.docx:stream", "CON.docx",
                  "folder/../source.docx", "source.docx."):
        with pytest.raises(AccessError):
            guard.read(value, DOCX)
    with pytest.raises(AccessError):
        guard.output("source.docx", DOCX)
    with pytest.raises(AccessError):
        guard.output("../new.docx", DOCX)
    with pytest.raises(AccessError):
        PaperLintService(root, root)
    symlink = root / "outside-link.docx"
    try:
        symlink.symlink_to(outside)
    except OSError:
        # Windows may not grant symlink creation to the test user. Linux/macOS
        # CI covers this branch; path traversal tests above still run everywhere.
        return
    with pytest.raises(AccessError):
        guard.read("outside-link.docx", DOCX)


def make_zip(source, target, *, entry=None, body=None, extra=None):
    with ZipFile(source) as original, ZipFile(target, "w", compression=ZIP_DEFLATED) as out:
        for info in original.infolist():
            data = body if entry == info.filename else original.read(info)
            out.writestr(info, data)
        if extra:
            out.writestr(*extra)


def test_malicious_zip_xml_and_yaml(workspace):
    root, _ = workspace
    source = root / "source.docx"
    malicious = root / "bad.docx"
    make_zip(source, malicious, extra=("../escape.xml", b"<x/>"))
    with pytest.raises(AccessError, match="Unsafe"):
        screen_docx(malicious.read_bytes())
    make_zip(source, malicious, extra=("word/repetitive.xml", b"x" * (2*1024*1024)))
    with pytest.raises(AccessError, match="compression"):
        screen_docx(malicious.read_bytes())
    with ZipFile(source) as archive:
        doc = archive.read("word/document.xml")
    root_xml = doc[doc.index(b"<w:document"):]
    evil = b'<?xml version="1.0"?><!DOCTYPE w:document [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>' + root_xml
    make_zip(source, malicious, entry="word/document.xml", body=evil)
    with pytest.raises(AccessError, match="DTD"):
        screen_docx(malicious.read_bytes())
    make_zip(source, malicious, entry="word/document.xml", body=evil.decode("utf-8").replace('encoding="UTF-8"', '').encode("utf-16"))
    with pytest.raises(AccessError):
        screen_docx(malicious.read_bytes())
    with pytest.raises(AccessError, match="aliases"):
        screen_yaml(b"body: &x {font_size_pt: 12}\nabstract: *x")
    symlink = ZipInfo("word/symlink.xml")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    make_zip(source, malicious, extra=(symlink, b"/etc/passwd"))
    with pytest.raises(AccessError, match="symlinks"):
        screen_docx(malicious.read_bytes())
    with ZipFile(source) as archive:
        types = archive.read("[Content_Types].xml")
    typed = types.replace(b"</Types>", b'<Override PartName="/word/custom.data" ContentType="application/xml"/></Types>')
    with ZipFile(source) as original, ZipFile(malicious, "w", compression=ZIP_DEFLATED) as out:
        for info in original.infolist():
            out.writestr(info, typed if info.filename == "[Content_Types].xml" else original.read(info))
        out.writestr("word/custom.data", b'<!DOCTYPE a SYSTEM "file:///etc/passwd"><a/>')
    with pytest.raises(AccessError, match="DTD"):
        screen_docx(malicious.read_bytes())


def test_approval_binding_replay_and_decline(workspace):
    root, approvals = workspace
    service = PaperLintService(root, approvals)
    preview = service.preview_format("source.docx", "formatted.docx", "rules.yaml")
    identifier = preview["preview_id"]
    assert not (root / "formatted.docx").exists()
    with pytest.raises(ApprovalRequired):
        service.format_document("source.docx", "formatted.docx", identifier, "rules.yaml")
    assert not (root / "formatted.docx").exists()
    assert not approve_request(approvals, identifier, input_fn=lambda _: "decline", output_fn=lambda _: None)
    with pytest.raises(ApprovalRequired):
        service.format_document("source.docx", "formatted.docx", identifier, "rules.yaml")
    assert human_test_approval(approvals, identifier)
    original = (root / "rules.yaml").read_bytes()
    (root / "rules.yaml").write_text("body:\n  font_size_pt: 14\n", encoding="utf-8")
    with pytest.raises(AccessError, match="fingerprints"):
        service.format_document("source.docx", "formatted.docx", identifier, "rules.yaml")
    assert not (root / "formatted.docx").exists()
    (root / "rules.yaml").write_bytes(original)
    result = service.format_document("source.docx", "formatted.docx", identifier, "rules.yaml")
    assert result["integrity"]["valid"] and (root / "formatted.docx").exists()
    with pytest.raises(AccessError):
        service.format_document("source.docx", "replayed.docx", identifier, "rules.yaml")
    assert not (root / "replayed.docx").exists()


def test_external_review_requires_server_opt_in_and_local_receipt(workspace, monkeypatch):
    root, approvals = workspace
    with pytest.raises(AccessError, match="disabled"):
        PaperLintService(root, approvals).review_document("source.docx", "reviewed.docx", provider="openai-compatible")
    calls = []
    class FakeExternal:
        name = "openai-compatible"
        base_url = "https://example.invalid/v1"
        model = "mock"
        def __init__(self, enabled=False):
            assert enabled
        def review(self, context):
            calls.append(context)
            return []
    monkeypatch.setattr("paperlint.mcp_service.OpenAICompatibleReviewer", FakeExternal)
    service = PaperLintService(root, approvals, allow_external=True)
    with pytest.raises(ApprovalRequired) as pending:
        service.review_document("source.docx", "reviewed.docx", provider="openai-compatible")
    assert not calls and not (root / "reviewed.docx").exists()
    details = pending.value.view["details"]
    assert details["external_transfer"] is True and "endpoint" not in details and "model" not in details
    record = json.loads((approvals / (pending.value.view["request_id"] + ".request.json")).read_text(encoding="utf-8"))
    assert record["details"]["endpoint"] == FakeExternal.base_url
    identifier = pending.value.view["request_id"]
    assert human_test_approval(approvals, identifier)
    result = service.review_document("source.docx", "reviewed.docx", provider="openai-compatible", request_id=identifier)
    assert len(calls) == 1 and result["integrity"]["valid"]


def test_real_stdio_mcp_end_to_end(workspace):
    root, approvals = workspace
    project = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(project / "src")
    env.pop("PAPERLINT_API_KEY", None)
    env.pop("PAPERLINT_MODEL", None)

    async def scenario():
        parameters = StdioServerParameters(command=sys.executable, args=[
            "-m", "paperlint.mcp_server", "--root", str(root), "--approval-dir", str(approvals)], env=env)
        async with (
            stdio_client(parameters) as (read, write),
            ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session,
        ):
            await session.initialize()
            listing = await session.list_tools()
            assert {tool.name for tool in listing.tools} == {
                "inspect_document", "check_document", "build_rules", "validate_rules", "preview_format",
                "format_document", "review_document", "insert_comments", "compare_documents", "validate_document"}

            async def call(name, params, *, error=False):
                result = await session.call_tool(name, params)
                assert result.isError == error, (name, result.structuredContent, result.content)
                assert result.structuredContent is not None
                return result.structuredContent

            inspection = await call("inspect_document", {"source": "source.docx"})
            assert "Confidential manuscript" not in json.dumps(inspection)
            assert inspection["result"]["document"]["paragraphs"][0]["paragraph_id"]
            check = await call("check_document", {"source": "source.docx", "rules": "rules.yaml"})
            assert check["result"]["finding_count"] > 0
            draft = await call("build_rules", {"sources": ["guide.txt"], "output": "draft.yaml"})
            assert draft["result"]["status"] == "draft"
            assert "guide.txt" in (root / "draft.yaml").read_text(encoding="utf-8")
            validated = await call("validate_rules", {"rules": "draft.yaml"})
            assert not validated["result"]["validation"]["ready_for_formatting"]
            assert (await call("preview_format", {"source": "source.docx", "output": "draft-out.docx", "rules": "draft.yaml"}, error=True))["ok"] is False
            preview = await call("preview_format", {"source": "source.docx", "output": "formatted.docx", "rules": "rules.yaml"})
            identifier = preview["result"]["preview_id"]
            params = {"source": "source.docx", "output": "formatted.docx", "rules": "rules.yaml", "preview_id": identifier}
            pending = await call("format_document", params, error=True)
            assert pending["status"] == "approval_required"
            assert not (root / "formatted.docx").exists()
            assert human_test_approval(approvals, identifier)
            formatted = await call("format_document", params)
            assert formatted["result"]["integrity"]["valid"]
            for tool in ("compare_documents", "validate_document"):
                compared = await call(tool, {"original": "source.docx", "modified": "formatted.docx", "policy": "format"})
                assert compared["result"]["valid"]
                assert compared["result"]["word_rendering"]["status"] == "not_run"
            unsafe = Document(root / "source.docx")
            unsafe.paragraphs[0].runs[0].text = "Unexpected research result"
            unsafe.save(root / "unsafe.docx")
            invalid = await call("validate_document", {"original": "source.docx", "modified": "unsafe.docx"}, error=True)
            assert invalid["status"] == "blocked" and invalid["result"]["unexpected_changes"]
            assert "Unexpected research result" not in json.dumps(invalid)
            release = await call("inspect_document", {"source": "source.docx", "include_text": True}, error=True)
            assert release["status"] == "approval_required"
            request = release["approval"]["request_id"]
            assert human_test_approval(approvals, request)
            full = await call("inspect_document", {"source": "source.docx", "include_text": True, "request_id": request})
            assert "Confidential manuscript" in json.dumps(full)
            review_params = {"source": "source.docx", "output": "reviewed.docx"}
            pending = await call("review_document", review_params, error=True)
            request = pending["approval"]["request_id"]
            assert human_test_approval(approvals, request)
            result = await call("review_document", {**review_params, "request_id": request})
            assert result["result"]["comments_added"] == 1
            text = Document(root / "source.docx").paragraphs[0].text
            quote = "three replicates"
            issue = {"paragraph_id": paragraph_id(0, text), "start": text.index(quote),
                     "end": text.index(quote)+len(quote), "quote": quote, "issue_code": "replicate_type"}
            params = {"source": "source.docx", "output": "commented.docx", "issues": [issue]}
            pending = await call("insert_comments", params, error=True)
            request = pending["approval"]["request_id"]
            assert human_test_approval(approvals, request)
            inserted = await call("insert_comments", {**params, "request_id": request})
            assert inserted["result"]["comments_added"] == 1
            await call("inspect_document", {"source": "../outside.docx"}, error=True)
            await call("review_document", {"source": "source.docx", "output": "ext.docx", "provider": "openai-compatible"}, error=True)

    asyncio.run(asyncio.wait_for(scenario(), timeout=120))

def test_source_change_overwrite_and_approval_expiry(workspace):
    root, approvals = workspace
    service = PaperLintService(root, approvals)
    preview = service.preview_format("source.docx", "formatted.docx", "rules.yaml")
    identifier = preview["preview_id"]
    assert human_test_approval(approvals, identifier)
    original = (root / "source.docx").read_bytes()
    doc = Document(root / "source.docx")
    doc.paragraphs[0].runs[0].text = "Different research text"
    doc.save(root / "source.docx")
    with pytest.raises(AccessError, match="fingerprints"):
        service.format_document("source.docx", "formatted.docx", identifier, "rules.yaml")
    (root / "source.docx").write_bytes(original)
    (root / "formatted.docx").write_bytes(b"existing file")
    with pytest.raises(AccessError, match="overwriting"):
        service.format_document("source.docx", "formatted.docx", identifier, "rules.yaml")
    assert (root / "formatted.docx").read_bytes() == b"existing file"
    service.approvals.ttl = -1
    expired = service.preview_format("source.docx", "expired.docx", "rules.yaml")
    with pytest.raises(AccessError, match="expired"):
        service.format_document("source.docx", "expired.docx", expired["preview_id"], "rules.yaml")
    assert not (root / "expired.docx").exists()


def test_integrity_result_redaction(workspace):
    root, approvals = workspace
    service = PaperLintService(root, approvals)
    doc = Document(root / "source.docx")
    doc.paragraphs[0].runs[0].text = "Confidential replacement"
    doc.save(root / "changed.docx")
    result = service.validate_document("source.docx", "changed.docx")
    assert not result["valid"]
    encoded = json.dumps(result)
    assert "Confidential manuscript" not in encoded and "Confidential replacement" not in encoded
    assert result["unexpected_changes"]
    with pytest.raises(ApprovalRequired) as pending:
        service.validate_document("source.docx", "changed.docx", include_text=True)
    identifier = pending.value.view["request_id"]
    assert human_test_approval(approvals, identifier)
    disclosed = service.validate_document("source.docx", "changed.docx", include_text=True, request_id=identifier)
    assert "Confidential replacement" in json.dumps(disclosed)


def test_default_metadata_does_not_disclose_custom_names_or_approval_path(workspace):
    from docx.enum.style import WD_STYLE_TYPE

    root, approvals = workspace
    service = PaperLintService(root, approvals)
    doc = Document(root / "source.docx")
    style = doc.styles.add_style("PrivateReviewerName", WD_STYLE_TYPE.PARAGRAPH)
    doc.add_paragraph("private text", style)
    doc.paragraphs[0].runs[0].font.name = "PrivateFontName"
    doc.save(root / "source.docx")
    (root / "rules.yaml").write_text("name: PrivateLabName\nbody: {font_name: PrivateTargetFont}")
    results = [
        service.inspect_document("source.docx"),
        service.validate_rules("rules.yaml"),
        service.preview_format("source.docx", "output.docx", "rules.yaml"),
    ]
    encoded = json.dumps(results)
    for secret in ["PrivateReviewerName", "PrivateLabName", "PrivateFontName", "PrivateTargetFont",
                   json.dumps(str(approvals))[1:-1]]:
        assert secret not in encoded
    assert results[2]["plan"]["change_count"] > 0
    assert not (root / "output.docx").exists()
