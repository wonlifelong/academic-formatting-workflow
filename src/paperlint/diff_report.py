"""Human-readable, escaped reports for integrity comparisons."""
import json
from html import escape
from pathlib import Path

from .local_output import private_output


def display(value):
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def render_diff(report, output_format="json"):
    if output_format == "json":
        return json.dumps(report, ensure_ascii=False, indent=2)
    if output_format == "markdown":
        def cell(value):
            return escape(display(value)).replace("|", "&#124;").replace("\n", "<br>")
        summary = report["summary"]
        lines = ["# PaperLint integrity report", "",
                 f"- Status: {'STRUCTURAL PASS' if report['valid'] else 'BLOCKED'}",
                 "- Scope: OOXML structural validation; Microsoft Word rendering not executed.",
                 f"- Policy: {report['policy']}",
                 f"- Before: {cell(report['before'])}", f"- After: {cell(report['after'])}",
                 (f"- Formatting: {summary['formatting']}; content: {summary['content']}; "
                 f"annotations: {summary['annotation']}; unexpected: {summary['unexpected']}"), "",
                 "| Classification | Category | Location | Change | Before | After | Expected | Reason |",
                 "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for item in report["changes"]:
            fields = ("classification", "category", "location", "change", "before", "after", "expected", "reason")
            lines.append("| " + " | ".join(cell(item[field]) for field in fields) + " |")
        lines.extend(["", "## Checks not executed or not fully supported"])
        for item in report.get("unsupported_checks", []):
            qualifier = f" ({item.get('stage')}, {item.get('location')})" if item.get("stage") else ""
            lines.append(f"- {cell(item['check_id'])}{cell(qualifier)} — {cell(item['status'])}: {cell(item['reason'])}")
        for stage, package in report.get("package_validation", {}).items():
            lines.extend(["", f"## {stage.capitalize()} package checks"])
            lines.extend(f"- {cell(item['check_id'])}: {cell(item['status'])}" for item in package["checks"])
        return "\n".join(lines) + "\n"
    if output_format == "html":
        def text(value):
            return escape(display(value), quote=True)
        summary = report["summary"]
        status = "STRUCTURAL PASS" if report["valid"] else "BLOCKED"
        status_class = "pass" if report["valid"] else "blocked"
        lines = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
                 '<meta name="viewport" content="width=device-width,initial-scale=1">',
                 '<title>PaperLint integrity report</title>',
                 ('<style>body{font-family:system-ui,sans-serif;margin:2rem;color:#182331}'
                 'main{max-width:1200px;margin:auto}table{border-collapse:collapse;width:100%;table-layout:fixed}'
                 'th,td{border:1px solid #ccd4de;padding:.55rem;vertical-align:top;text-align:left;'
                 'overflow-wrap:anywhere;white-space:pre-wrap}th{background:#eef2f6}'
                 '.unexpected{background:#fff0ee}.pass{color:#176339}.blocked{color:#a7281c}'
                 '.summary{display:flex;gap:1rem;flex-wrap:wrap}p{overflow-wrap:anywhere}</style></head><body><main>'),
                 '<h1>PaperLint integrity report</h1>',
                 f'<h2 class="{status_class}">{status}</h2>',
                 '<p>Scope: OOXML structural validation; Microsoft Word rendering not executed.</p>',
                 f'<p>Policy: {text(report["policy"])}</p><p>Before: {text(report["before"])}<br>After: {text(report["after"])}</p>',
                 '<div class="summary">' + "".join(f'<p><strong>{text(key)}</strong> {text(value)}</p>' for key, value in summary.items()) + '</div>',
                 ('<table><thead><tr><th>Class</th><th>Category</th><th>Location</th><th>Change</th>'
                 '<th>Before</th><th>After</th><th>Expected</th><th>Reason</th></tr></thead><tbody>')]
        for item in report["changes"]:
            css = "" if item["expected"] else ' class="unexpected"'
            fields = ("classification", "category", "location", "change", "before", "after", "expected", "reason")
            lines.append(f'<tr{css}>' + "".join(f'<td>{text(item[field])}</td>' for field in fields) + '</tr>')
        lines.append("</tbody></table><h2>Checks not executed or not fully supported</h2><ul>")
        for item in report.get("unsupported_checks", []):
            qualifier = f" ({item.get('stage')}, {item.get('location')})" if item.get("stage") else ""
            lines.append(f"<li>{text(item['check_id'])}{text(qualifier)} — {text(item['status'])}: {text(item['reason'])}</li>")
        lines.append("</ul>")
        for stage, package in report.get("package_validation", {}).items():
            lines.append(f"<h2>{text(stage.capitalize())} package checks</h2><ul>")
            lines.extend(f"<li>{text(item['check_id'])}: {text(item['status'])}</li>" for item in package["checks"])
            lines.append("</ul>")
        lines.append("</main></body></html>")
        return "\n".join(lines)
    raise ValueError("Unsupported integrity report format")


def report_format(path: Path | None, selected=None):
    if selected is not None:
        return selected.value if hasattr(selected, "value") else selected
    if path is not None:
        suffix = path.suffix.lower()
        if suffix in {".md", ".markdown"}:
            return "markdown"
        if suffix in {".htm", ".html"}:
            return "html"
    return "json"


def write_diff(report, path, output_format=None):
    rendered = render_diff(report, report_format(path, output_format))
    with private_output(path) as stream:
        stream.write(rendered)

