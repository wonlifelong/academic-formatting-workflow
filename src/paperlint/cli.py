import json
from enum import Enum
from pathlib import Path

import typer
import yaml

from .diff_report import render_diff, report_format, write_diff
from .document import inspect_document
from .integrity import IntegrityError, compare_documents
from .models import RuleSet, SemanticSuggestion
from .report import report
from .rules import lint
from .rules_cli import app as rules_app
from .workflow import annotate, format_document

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
app.add_typer(rules_app, name="rules")


def load_rules(path):
    try:
        return RuleSet.load(path)
    except (ValueError, OSError, yaml.YAMLError) as error:
        raise typer.BadParameter(str(error), param_hint="--rules") from None


def emit(data):
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@app.command("inspect")
def inspect_cmd(source: Path):
    emit(inspect_document(source))


class ReportFormat(str, Enum):
    json = "json"
    markdown = "markdown"
    terminal = "terminal"


class DiffFormat(str, Enum):
    json = "json"
    markdown = "markdown"
    html = "html"


class IntegrityPolicy(str, Enum):
    general = "general"
    format = "format"
    review = "review"
    strict = "strict"


def run_with_integrity_report(action, source, destination, report_path, selected_format):
    if report_path is not None:
        if not report_path.parent.is_dir():
            raise typer.BadParameter("Difference report parent directory must exist.")
        if report_path.exists() or report_path.resolve() in {source.resolve(), destination.resolve()}:
            raise typer.BadParameter("Difference report must use a new, separate file.")
    try:
        result = action()
    except IntegrityError as error:
        if report_path is not None:
            write_diff(error.report, report_path, selected_format)
        typer.echo(render_diff(error.report, report_format(report_path, selected_format)))
        raise typer.Exit(1) from None
    except (ValueError, OSError, RuntimeError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from None
    if report_path is not None:
        write_diff(result["integrity"], report_path, selected_format)
    emit(result)

@app.command("check")
@app.command("lint")
def lint_cmd(source: Path, rules: Path | None = typer.Option(None), report_format: ReportFormat = typer.Option(ReportFormat.json, "--format")):
    findings = lint(source, load_rules(rules))
    typer.echo(report(findings, report_format.value))
    if findings:
        raise typer.Exit(1)


@app.command("format")
def format_cmd(
    source: Path,
    legacy_output: Path | None = typer.Argument(None),
    rules: Path | None = typer.Option(None),
    output: Path | None = typer.Option(None, "--output", "-o"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    diff_report: Path | None = typer.Option(None, "--diff-report"),
    diff_format: DiffFormat | None = typer.Option(None, "--diff-format"),
):
    if output is not None and legacy_output is not None:
        raise typer.BadParameter("Specify only one output path.")
    if dry_run:
        if diff_report is not None:
            raise typer.BadParameter("Dry-run creates a plan; a difference report requires an actual candidate.")
        try:
            emit(format_document(source, output or legacy_output, load_rules(rules), dry_run=True))
        except IntegrityError as error:
            emit(error.report)
            raise typer.Exit(1) from None
        return
    destination = output or legacy_output or source.with_name(source.stem + ".formatted.docx")
    run_with_integrity_report(lambda: format_document(source, destination, load_rules(rules)),
                              source, destination, diff_report, diff_format)

@app.command("annotate")
def annotate_cmd(source: Path, output: Path, rules: Path | None = typer.Option(None),
                 suggestions: Path | None = typer.Option(None),
                 diff_report: Path | None = typer.Option(None, "--diff-report"),
                 diff_format: DiffFormat | None = typer.Option(None, "--diff-format")):
    items = [] if suggestions is None else [
        SemanticSuggestion.model_validate(item)
        for item in json.loads(suggestions.read_text(encoding="utf-8-sig"))
    ]
    run_with_integrity_report(lambda: annotate(source, output, load_rules(rules), items),
                              source, output, diff_report, diff_format)


@app.command("review")
def review_cmd(
    source: Path,
    profile: str = typer.Option("academic", "--profile"),
    output: Path = typer.Option(..., "--output", "-o"),
    provider: str = typer.Option("offline", "--provider"),
    enable_external: bool = typer.Option(False, "--enable-external"),
    diff_report: Path | None = typer.Option(None, "--diff-report"),
    diff_format: DiffFormat | None = typer.Option(None, "--diff-format"),
):
    from .review import review_manuscript
    from .review_adapters import OfflineReviewer, OpenAICompatibleReviewer
    if provider == "offline":
        adapter = OfflineReviewer()
    elif provider == "openai-compatible":
        if not enable_external:
            raise typer.BadParameter("External provider requires --enable-external.")
        try:
            adapter = OpenAICompatibleReviewer(enabled=True)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--provider") from None
    else:
        raise typer.BadParameter("Unknown review provider.")
    run_with_integrity_report(lambda: review_manuscript(source, output, profile=profile, adapter=adapter),
                              source, output, diff_report, diff_format)

@app.command("validate")
@app.command("diff")
@app.command("verify")
def verify_cmd(
    source: Path,
    output: Path,
    policy: IntegrityPolicy = typer.Option(IntegrityPolicy.general, "--policy"),
    selected_format: DiffFormat | None = typer.Option(None, "--format"),
    report_path: Path | None = typer.Option(None, "--report", "--output", "-o"),
):
    if report_path is not None and report_path.exists():
        raise typer.BadParameter("Difference report must use a new file.")
    result = compare_documents(source, output, policy=policy.value)
    if report_path is not None:
        write_diff(result, report_path, selected_format)
    typer.echo(render_diff(result, report_format(report_path, selected_format)))
    if not result["valid"]:
        raise typer.Exit(1)

if __name__ == "__main__":
    app()









