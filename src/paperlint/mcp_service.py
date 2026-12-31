"""Shared Agent service, independent of MCP transport and model prompts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .document import inspect_document as inspect_api
from .document import open_document
from .integrity import compare_documents as compare_api
from .integrity import require_valid_source
from .mcp_approval import ApprovalStore, digest
from .mcp_safety import DOCX, GUIDELINES, RULES, AccessError, Workspace
from .models import RuleSet
from .review import review_manuscript
from .review_adapters import OfflineReviewer, OpenAICompatibleReviewer
from .review_models import ProposedIssue, paragraph_id
from .rule_builder import FORMAT, Bundle, build_guideline, save_bundle, validate_bundle
from .rules import lint
from .workflow import format_document as format_api
from .yaml_rules import load_yaml

REDACTED = "<redacted; explicit text-release approval required>"


def safe_result(value, *, include_text=False):
    """Redact manuscript excerpts from default tool outputs, including nested reports."""
    if isinstance(value, list):
        return [safe_result(item, include_text=include_text) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    category = value.get("classification")
    for key, item in value.items():
        sensitive = key in {"quote", "text", "original_requirement", "matched_text", "instruction",
                            "segments", "cached_text", "detail", "attributes_before", "attributes_after",
                            "name", "style", "value", "values", "source_file", "note", "limitations"}
        if key == "compile_error" and item:
            sensitive = True
        if key in {"original_value", "expected_value"} and isinstance(item, str):
            sensitive = True
        if key in {"before", "after"} and category:
            sensitive = True
        result[key] = REDACTED if sensitive and item is not None and not include_text else safe_result(item, include_text=include_text)
    return result


def validation_summary(bundle, *, include_text=False):
    report = validate_bundle(bundle)
    if include_text:
        return report
    # Evidence, conflicts and limitations may contain user-supplied free text.
    result = {key: report[key] for key in (
        "schema_valid", "status", "revision", "ready_for_formatting", "pending",
        "accepted", "rejected", "unspecified_supported_fields")}
    for key in ("conflicts", "schema_issues", "unresolved", "limitations"):
        result[key] = len(report[key])
    result["compile_error"] = bool(report["compile_error"])
    return result


def summarized_inspection(data):
    paragraphs = []
    for item in data["paragraphs"]:
        paragraphs.append({key: item[key] for key in ("index", "location", "kind", "status", "heading_level", "paragraph_id", "anchor_text_length")})
        paragraphs[-1].update(text_length=len(item["text"]), run_count=len(item["runs"]))
    return {
        "paragraphs": paragraphs,
        "stories": [{"part": item["part"], "paragraph_count": len(item["paragraphs"])} for item in data["stories"]],
        "headings": [{key: item[key] for key in ("index", "location", "level")} for item in data["headings"]],
        "captions": [{key: item[key] for key in ("index", "location", "type", "number", "status")} for item in data["captions"]],
        "tables": data["tables"], "sections": data["sections"], "inline_shapes": data["inline_shapes"],
        "images": len(data["images"]), "formula_count": len(data["formulas"]),
        "cross_reference_count": len(data["cross_references"]),
        "footnote_count": len(data["footnotes"]), "endnote_count": len(data["endnotes"]),
        "headers": len(data["headers"]), "footers": len(data["footers"]),
        "reference_candidates": len(data["references"]), "unknown": data["unknown"],
        "text_included": False,
    }


class SuppliedIssues:
    name = "agent-supplied-candidates"

    def __init__(self, issues):
        self.issues = issues

    def review(self, context):
        return self.issues


class PaperLintService:
    def __init__(self, root, approval_dir, *, allow_external=False):
        self.workspace = Workspace(root)
        self.approvals = ApprovalStore(approval_dir, self.workspace)
        self.allow_external = allow_external

    def input(self, source, allowed=DOCX):
        return self.workspace.read(source, allowed)

    def read_rules(self, rules, directory):
        record = self.input(rules, RULES) if rules is not None else None
        staged = record.stage(directory, 1) if record else None
        return RuleSet.load(staged), record

    def confirm_text(self, operation, binding, request_id):
        details = {**binding, "privacy": "Return manuscript or guideline text to the MCP host. "
                                          "The host may transfer tool results to its configured AI model."}
        self.approvals.require(operation, binding, details, request_id)

    @staticmethod
    def source_binding(record):
        return {"source": record.relative, "source_sha256": record.digest}

    @staticmethod
    def rules_binding(record):
        return {"rules": record.relative if record else None,
                "rules_sha256": record.digest if record else None,
                "rule_origin": "provided" if record else "built-in illustrative defaults"}

    def inspect_document(self, source, include_text=False, request_id=None):
        original = self.input(source)
        binding = self.source_binding(original)
        if include_text:
            self.confirm_text("inspect_document:release_text", binding, request_id)
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            path = original.stage(Path(tmp))
            require_valid_source(path, path, policy="strict")
            data = inspect_api(path)
            doc = open_document(path)
            for item, paragraph in zip(data["paragraphs"], doc.paragraphs):
                text = paragraph.text
                item["paragraph_id"] = paragraph_id(item["index"], text)
                item["anchor_text_length"] = len(text)
                if include_text:
                    item["anchor_text"] = text
            if include_text:
                data["text_included"] = True
            else:
                data = summarized_inspection(data)
            return {**binding, "document": data}

    def check_document(self, source, rules=None, include_text=False, request_id=None):
        original = self.input(source)
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            config, rule_file = self.read_rules(rules, directory)
            binding = {**self.source_binding(original), **self.rules_binding(rule_file)}
            if include_text:
                self.confirm_text("check_document:release_text", binding, request_id)
            path = original.stage(directory)
            require_valid_source(path, path, policy="strict")
            findings = [item.model_dump() for item in lint(path, config)]
            return {**binding, "finding_count": len(findings), "findings": safe_result(findings, include_text=include_text)}

    def preview_format(self, source, output, rules=None):
        original = self.input(source)
        destination = self.workspace.output(output, DOCX)
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            config, rule_file = self.read_rules(rules, directory)
            path = original.stage(directory)
            plan = format_api(path, None, config, dry_run=True)
            binding = {**self.source_binding(original), **self.rules_binding(rule_file),
                       "output": destination, "plan_sha256": digest(plan)}
            details = {**binding, "change_count": plan["change_count"],
                       "skipped_count": len(plan["skipped"]),
                       "planned_change_sample": plan["changes"][:40],
                       "additional_planned_changes": max(0, plan["change_count"] - 40),
                       "effect": "Create a new DOCX after applying only deterministic formatting and verifying integrity."}
            approval = self.approvals.issue("format_document", binding, details)
            return {**binding, "plan": safe_result(plan), "preview_id": approval["request_id"], "approval": approval}

    def format_document(self, source, output, preview_id, rules=None):
        original = self.input(source)
        destination = self.workspace.output(output, DOCX)
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            config, rule_file = self.read_rules(rules, directory)
            path = original.stage(directory)
            plan = format_api(path, None, config, dry_run=True)
            binding = {**self.source_binding(original), **self.rules_binding(rule_file),
                       "output": destination, "plan_sha256": digest(plan)}
            self.approvals.consume(preview_id, "format_document", binding)
            candidate = directory / "candidate.docx"
            result = format_api(path, candidate, config)
            # The approved inputs must still be the same before publication.
            self.ensure_unchanged(original, rule_file)
            self.publish_document(candidate, destination, result, original.relative)
            return safe_result(result)

    def ensure_unchanged(self, original, rule_file=None):
        if self.input(original.relative).digest != original.digest:
            raise AccessError("Source changed after the approved snapshot")
        if rule_file is not None and self.input(rule_file.relative, RULES).digest != rule_file.digest:
            raise AccessError("Rule file changed after the approved snapshot")

    def publish_document(self, candidate, destination, result, source):
        if not result.get("integrity", {}).get("valid"):
            raise AccessError("Integrity validation did not pass")
        self.workspace.publish(candidate, destination, DOCX)
        result["output"] = destination
        result["integrity"].update(before=source, after=destination, published=True)

    def build_rules(self, sources, output, previous=None):
        if not sources or len(sources) > 8:
            raise AccessError("Provide between one and eight guideline files")
        destination = self.workspace.output(output, {".yaml", ".yml"})
        records = [self.input(source, GUIDELINES) for source in sources]
        if len({record.relative for record in records}) != len(records):
            raise AccessError("Duplicate guideline input")
        if sum(len(record.data) for record in records) > 96*1024*1024:
            raise AccessError("Combined guideline inputs exceed limit")
        prior = self.input(previous, {".yaml", ".yml"}) if previous else None
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            paths = [record.stage(directory, index) for index, record in enumerate(records)]
            prior_path = prior.stage(directory, 100) if prior else None
            bundle = build_guideline(paths, previous=prior_path, source_names=[record.relative for record in records])
            candidate = directory / "draft.yaml"
            save_bundle(bundle, candidate)
            self.workspace.publish(candidate, destination, {".yaml", ".yml"})
            return {"output": destination, "status": "draft", "evidence_count": len(bundle.evidence),
                    "validation": validation_summary(bundle), "ready_for_formatting": False}

    def validate_rules(self, rules, include_text=False, request_id=None):
        item = self.input(rules, RULES)
        binding = self.rules_binding(item)
        if include_text:
            self.confirm_text("validate_rules:release_text", binding, request_id)
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            path = item.stage(Path(tmp))
            raw = load_yaml(path.read_text(encoding="utf-8-sig")) if path.suffix != ".json" else json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict) and raw.get("kind") == FORMAT:
                return {**binding, "validation": validation_summary(Bundle.model_validate(raw), include_text=include_text)}
            config = RuleSet.load(path)
            return {**binding, "validation": {"schema_valid": True, "status": "direct_rules",
                                                "ready_for_formatting": True, "name": config.name if include_text else REDACTED}}

    def review_document(self, source, output, profile="academic", provider="offline", request_id=None):
        if profile != "academic":
            raise AccessError("Unsupported review profile")
        if provider == "offline":
            adapter = OfflineReviewer()
            disclosure = {"external_transfer": False, "provider": provider}
        elif provider == "openai-compatible":
            if not self.allow_external:
                raise AccessError("External review is disabled by the server owner")
            adapter = OpenAICompatibleReviewer(enabled=True)
            disclosure = {"external_transfer": True, "provider": provider, "endpoint": adapter.base_url,
                          "model": adapter.model,
                          "data_scope": "Main body paragraphs, top-level body tables and captions. May include personal data."}
        else:
            raise AccessError("Unsupported review provider")
        original = self.input(source)
        destination = self.workspace.output(output, DOCX)
        binding = {**self.source_binding(original), "output": destination, "profile": profile, **disclosure}
        details = {**binding, "effect": "Generate academic review suggestions and create a new DOCX with native comments."}
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            path = original.stage(directory)
            require_valid_source(path, path, policy="review")
            self.approvals.require("review_document", binding, details, request_id)
            candidate = directory / "reviewed.docx"
            result = review_manuscript(path, candidate, profile=profile, adapter=adapter)
            self.ensure_unchanged(original)
            self.publish_document(candidate, destination, result, original.relative)
            return safe_result(result)

    def insert_comments(self, source, output, issues, request_id=None):
        if not issues or len(issues) > 200:
            raise AccessError("Supply one to 200 exact-range academic comment candidates")
        typed = [ProposedIssue.model_validate(issue) for issue in issues]
        original = self.input(source)
        destination = self.workspace.output(output, DOCX)
        issue_dicts = [item.model_dump() for item in typed]
        binding = {**self.source_binding(original), "output": destination, "issues_sha256": digest(issue_dicts)}
        details = {**binding, "count": len(typed),
                   "ranges": [{"paragraph_id": item.paragraph_id, "start": item.start, "end": item.end,
                               "issue_code": item.issue_code} for item in typed],
                   "effect": "Create a new DOCX using validated exact source ranges and controlled academic suggestions."}
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            path = original.stage(directory)
            require_valid_source(path, path, policy="review")
            self.approvals.require("insert_comments", binding, details, request_id)
            candidate = directory / "commented.docx"
            result = review_manuscript(path, candidate, adapter=SuppliedIssues(issue_dicts))
            self.ensure_unchanged(original)
            self.publish_document(candidate, destination, result, original.relative)
            return safe_result(result)

    def compare_documents(self, original, modified, policy="general", include_text=False, request_id=None):
        before, after = self.input(original), self.input(modified)
        binding = {"original": before.relative, "original_sha256": before.digest,
                   "modified": after.relative, "modified_sha256": after.digest, "policy": policy}
        if include_text:
            self.confirm_text("compare_documents:release_text", binding, request_id)
        with TemporaryDirectory(prefix="paperlint-mcp-") as tmp:
            directory = Path(tmp)
            result = compare_api(before.stage(directory, 0), after.stage(directory, 1), policy=policy)
            result.update(before=before.relative, after=after.relative)
            return safe_result(result, include_text=include_text)

    def validate_document(self, original, modified, policy="general", include_text=False, request_id=None):
        return self.compare_documents(original, modified, policy, include_text, request_id)
