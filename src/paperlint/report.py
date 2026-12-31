import json

from .models import Finding


def report(findings: list[Finding], output_format: str) -> str:
    if output_format == "json":
        return json.dumps([item.model_dump() for item in findings], indent=2, ensure_ascii=False)
    if output_format == "markdown":
        def escape(value):
            return str(value if value is not None else "unknown").replace("|", "\\|").replace("\n", " ")
        fields = ["rule_id", "severity", "location", "original_value", "expected_value", "suggestion", "confidence", "autofixable", "status"]
        lines = ["# PaperLint report", "", f"Findings: {len(findings)}", "",
                 "| " + " | ".join(fields) + " |", "| " + " | ".join(["---"] * len(fields)) + " |"]
        for item in findings:
            lines.append("| " + " | ".join(escape(getattr(item, field)) for field in fields) + " |")
        return "\n".join(lines)
    if output_format == "terminal":
        lines = [f"PaperLint: {len(findings)} finding(s)"]
        for item in findings:
            lines.extend([f"[{item.severity}/{item.status}] {item.rule_id} @ {item.location}",
                          f"  {item.original_value!s} -> {item.expected_value!s}",
                          f"  {item.suggestion} (confidence={item.confidence:.2f}, autofixable={item.autofixable})"])
        return "\n".join(lines)
    raise ValueError(f"Unsupported report format: {output_format}")
