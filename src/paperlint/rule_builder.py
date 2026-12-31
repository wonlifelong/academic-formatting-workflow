"""Versioned evidence-bearing rule drafts and explicit approval."""
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .guideline_extract import extract
from .guideline_parse import parse_segment
from .local_output import private_output
from .models import PageRule, ParagraphRule, RuleSet, TableRule
from .yaml_rules import load_yaml

FORMAT = "paperlint-rule-bundle"
SCOPES = {"body", "title", "abstract", "keywords", "caption", "references"}


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    format: Literal["docx", "pdf", "txt", "md", "markdown"]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^r-[a-f0-9]{16}$")
    source_file: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    location: str
    original_requirement: str = Field(min_length=1)
    matched_text: str
    path: str | None
    value: str | float | int | None
    confidence: float = Field(ge=0, le=1)
    needs_confirmation: bool = True
    decision: Literal["pending", "accepted", "rejected"] = "pending"
    issue: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def evidence_integrity(self):
        if not self.matched_text or self.matched_text not in self.original_requirement:
            raise ValueError("Matched text must appear in original requirement")
        if (self.path is None) != (self.value is None):
            raise ValueError("Rule path and value must both be present or absent")
        if self.needs_confirmation != (self.decision == "pending"):
            raise ValueError("Confirmation flag must agree with decision")
        if self.decision == "accepted" and (self.issue is not None or self.path is None):
            raise ValueError("Unresolved requirements cannot be accepted")
        return self


class Bundle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["paperlint-rule-bundle"] = FORMAT
    schema_version: Literal[1] = 1
    revision: int = Field(default=1, ge=1)
    previous_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    status: Literal["draft", "approved"] = "draft"
    name: str
    sources: list[Source] = Field(min_length=1)
    evidence: list[Evidence]
    limitations: list[str] = Field(default_factory=list)
    approval_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_bundle(self):
        identities = {(source.file, source.sha256) for source in self.sources}
        if len({item.id for item in self.evidence}) != len(self.evidence):
            raise ValueError("Duplicate evidence ID")
        for item in self.evidence:
            if (item.source_file, item.source_sha256) not in identities:
                raise ValueError("Evidence source does not match source manifest")
        if self.status == "draft" and self.approval_digest is not None:
            raise ValueError("Draft cannot have an approval digest")
        if self.status == "approved" and (
            self.approval_digest is None or any(item.decision == "pending" for item in self.evidence)
        ):
            raise ValueError("Approved bundle requires a recorded decision for every item")
        return self


def digest(bundle):
    payload = bundle.model_dump(mode="json", exclude={"approval_digest"})
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def read_bundle(path):
    return Bundle.model_validate(load_yaml(path.read_text(encoding="utf-8-sig")))


def save_bundle(bundle, output):
    if output.suffix.lower() not in {".yaml", ".yml"}:
        raise ValueError("Rule bundle output must be YAML")
    with private_output(output) as stream:
        yaml.safe_dump(bundle.model_dump(mode="json"), stream, allow_unicode=True, sort_keys=False)


def individual_schema(path, value):
    tokens = path.split(".")
    if tokens[0] in SCOPES and len(tokens) == 2 and tokens[1] in ParagraphRule.model_fields:
        return ParagraphRule.model_validate({tokens[1]: value})
    if tokens[0] == "headings" and len(tokens) == 3 and tokens[1] in set("123456789") and tokens[2] in ParagraphRule.model_fields:
        return ParagraphRule.model_validate({tokens[2]: value})
    if tokens[0] == "page" and len(tokens) == 2 and tokens[1] in PageRule.model_fields:
        return PageRule.model_validate({tokens[1]: value})
    if tokens[0] == "table" and len(tokens) == 2 and tokens[1] in TableRule.model_fields:
        return TableRule.model_validate({tokens[1]: value})
    raise ValueError(f"Unsupported rule path: {path}")


def build_guideline(paths: list[Path], *, previous: Path | None = None, source_names: list[str] | None = None):
    sources, evidence, limitations = [], [], []
    if source_names is not None and len(source_names) != len(paths):
        raise ValueError("Source labels must match guideline inputs")
    for index, path in enumerate(paths):
        source, segments, notices = extract(path)
        if source_names is not None:
            source["file"] = source_names[index]
        sources.append(Source.model_validate(source))
        limitations.extend(f"{source['file']}: {notice}" for notice in notices)
        for segment in segments:
            for record in parse_segment(segment):
                key = json.dumps([source["sha256"], source["file"], segment.location, segment.text,
                                  record["path"], record["value"], record["matched_text"], record["issue"]], ensure_ascii=False)
                identifier = "r-" + sha256(key.encode("utf-8")).hexdigest()[:16]
                if any(item.id == identifier for item in evidence):
                    continue
                if record["path"] is not None:
                    try:
                        individual_schema(record["path"], record["value"])
                    except (ValueError, ValidationError):
                        record["issue"] = "unsupported_value"
                        record["confidence"] = 0.0
                evidence.append(Evidence(id=identifier, source_file=source["file"], source_sha256=source["sha256"],
                                         location=segment.location, original_requirement=segment.text, **record))
    revision, prior_hash = 1, None
    if previous is not None:
        prior = read_bundle(previous)
        revision = prior.revision + 1
        prior_hash = sha256(previous.read_bytes()).hexdigest()
    labels = source_names if source_names is not None else [p.name for p in paths]
    return Bundle(name="Draft from " + ", ".join(labels),
                  revision=revision, previous_sha256=prior_hash, sources=sources,
                  evidence=evidence, limitations=limitations)


def conflicts(items):
    groups = defaultdict(list)
    for item in items:
        if item.path is not None and item.decision != "rejected":
            groups[item.path].append(item)
    return [{"path": path, "evidence": [{"id": item.id, "value": item.value,
                    "source_file": item.source_file, "location": item.location} for item in group]}
            for path, group in groups.items() if len({item.value for item in group}) > 1]


def compile_items(name, items):
    if not items:
        raise ValueError("No accepted executable rules")
    if conflicts(items):
        raise ValueError("Accepted rules contain conflicting values")
    # Empty explicit page/body profiles disable legacy fallback formatting.
    data = {"name": name, "page": {}, "body": {}, "check_candidates": False}
    for item in items:
        if item.path is None or item.issue is not None:
            raise ValueError("Cannot compile unresolved rule")
        individual_schema(item.path, item.value)
        keys = item.path.split(".")
        target = data
        for key in keys[:-1]:
            target = target.setdefault(key, {})
        target[keys[-1]] = item.value
    table = data.get("table", {})
    if table.get("border") == "single" and "border_width_pt" not in table:
        raise ValueError("Single table border requires an explicit border width; the source does not specify it")
    if "border_width_pt" in table and table.get("border") != "single":
        raise ValueError("Border width requires an explicit single-border style")
    return RuleSet.model_validate(data)


def approved_rules(bundle):
    if bundle.status != "approved":
        raise ValueError("Rule bundle is draft; run paperlint rules confirm before using it for formatting")
    if bundle.approval_digest != digest(bundle):
        raise ValueError("Approved rule bundle changed after confirmation")
    return compile_items(bundle.name, [item for item in bundle.evidence if item.decision == "accepted"])


def validate_bundle(bundle):
    problems = []
    for item in bundle.evidence:
        if item.path is not None:
            try:
                individual_schema(item.path, item.value)
            except (ValueError, ValidationError):
                problems.append({"id": item.id, "reason": "Rule does not fit executable schema"})
    conflict_list = conflicts(bundle.evidence)
    accepted = [item for item in bundle.evidence if item.decision == "accepted"]
    eligible = [item for item in bundle.evidence if item.issue is None and item.path is not None and item.decision != "rejected"]
    compile_error = None
    if bundle.status == "approved":
        try:
            approved_rules(bundle)
        except (ValueError, ValidationError) as error:
            compile_error = str(error)
    elif eligible and not conflicts(eligible):
        try:
            compile_items(bundle.name, eligible)
        except (ValueError, ValidationError) as error:
            compile_error = str(error)
    provided = {item.path for item in bundle.evidence if item.path is not None and item.decision != "rejected"}
    known_paths = {f"page.{field}" for field in PageRule.model_fields}
    known_paths |= {f"{scope}.{field}" for scope in SCOPES for field in ParagraphRule.model_fields}
    known_paths |= {f"headings.{level}.{field}" for level in range(1, 10) for field in ParagraphRule.model_fields}
    known_paths |= {f"table.{field}" for field in TableRule.model_fields}
    return {"schema_valid": True, "status": bundle.status, "revision": bundle.revision,
            "unspecified_supported_fields": sorted(known_paths - provided),
            "ready_for_formatting": bundle.status == "approved" and compile_error is None and not conflicts(accepted),
            "conflicts": conflict_list, "schema_issues": problems,
            "compile_error": compile_error, "pending": sum(item.needs_confirmation for item in bundle.evidence),
            "accepted": len(accepted), "rejected": sum(item.decision == "rejected" for item in bundle.evidence),
            "unresolved": [item.model_dump() for item in bundle.evidence if item.issue is not None and item.decision != "rejected"],
            "limitations": bundle.limitations}


def confirm_bundle(draft, previous_hash, *, accept, reject, accept_clear=False, reject_unselected=False):
    if draft.status != "draft":
        raise ValueError("Only draft bundles can be confirmed")
    all_ids = {item.id for item in draft.evidence}
    accept, reject = set(accept), set(reject)
    if not (accept | reject) <= all_ids or accept & reject:
        raise ValueError("Unknown or conflicting decision IDs")
    conflicting = {item["id"] for group in conflicts(draft.evidence) for item in group["evidence"]}
    if accept_clear:
        accept |= {item.id for item in draft.evidence if item.issue is None and item.path and item.id not in conflicting and item.id not in reject}
    if reject_unselected:
        reject |= all_ids - accept
    if accept & reject:
        raise ValueError("Conflicting explicit decisions")
    if accept | reject != all_ids:
        raise ValueError("Every draft item needs an explicit accept/reject decision")
    items = []
    for item in draft.evidence:
        decision = "accepted" if item.id in accept else "rejected"
        items.append(Evidence.model_validate({**item.model_dump(), "decision": decision, "needs_confirmation": False}))
    compile_items(draft.name, [item for item in items if item.decision == "accepted"])
    payload = {**draft.model_dump(), "revision": draft.revision + 1, "previous_sha256": previous_hash,
               "status": "approved", "evidence": items}
    # A content digest detects accidental changes to the approval decision.
    payload["approval_digest"] = "0" * 64
    provisional = Bundle.model_validate(payload)
    return Bundle.model_validate({**payload, "approval_digest": digest(provisional)})


def explain_bundle(bundle):
    validation = validate_bundle(bundle)
    lines = [f"# {bundle.name}", "", f"Status: {bundle.status} | Revision: {bundle.revision}",
             f"Ready for formatting: {validation['ready_for_formatting']}", "", "## Sources"]
    for source in bundle.sources:
        lines.append(f"- {source.file} ({source.format}, SHA-256 {source.sha256})")
    lines.extend(["", "## Evidence"])
    for item in bundle.evidence:
        lines.extend([f"- **{item.id}** — {item.path or 'unresolved'} = {item.value!r}",
                      f"  - Source: {item.source_file}, {item.location}",
                      f"  - Requirement: {item.original_requirement}",
                      f"  - Matched text: {item.matched_text}",
                      f"  - Confidence: {item.confidence:.2f}; decision: {item.decision}; issue: {item.issue or 'none'}",
                      f"  - Note: {item.note or 'none'}"])
    lines.extend(["", "## Conflicts and limitations"])
    lines.append(f"- {len(validation['unspecified_supported_fields'])} supported fields lack extracted values; they remain unspecified.")
    for group in validation["conflicts"]:
        lines.append(f"- Conflict {group['path']}: " + ", ".join(f"{item['id']}={item['value']}" for item in group["evidence"]))
    for item in validation["schema_issues"]:
        lines.append(f"- {item['id']}: {item['reason']}")
    if validation["compile_error"]:
        lines.append(f"- {validation['compile_error']}")
    for notice in bundle.limitations:
        lines.append(f"- {notice}")
    return "\n".join(lines)



