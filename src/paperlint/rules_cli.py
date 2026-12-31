"""Typer commands for evidence-bearing drafting and approval."""
import json
from hashlib import sha256
from pathlib import Path

import typer
import yaml

from .models import RuleSet
from .rule_builder import (
    FORMAT,
    Bundle,
    build_guideline,
    confirm_bundle,
    explain_bundle,
    read_bundle,
    save_bundle,
    validate_bundle,
)
from .yaml_rules import load_yaml

app = typer.Typer(no_args_is_help=True)


def emit(data):
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@app.command("build")
def build(sources: list[Path] = typer.Argument(...), output: Path = typer.Option(..., "--output", "-o"),
          previous: Path | None = typer.Option(None, "--previous")):
    try:
        bundle = build_guideline(sources, previous=previous)
        save_bundle(bundle, output)
        emit({"output": str(output), "evidence_count": len(bundle.evidence), **validate_bundle(bundle)})
    except (ValueError, OSError, yaml.YAMLError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


@app.command("validate")
def validate(path: Path):
    try:
        data = load_yaml(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and data.get("kind") == FORMAT:
            result = validate_bundle(Bundle.model_validate(data))
            emit(result)
            if result["conflicts"] or result["schema_issues"] or result["compile_error"]:
                raise typer.Exit(1)
        else:
            rules = RuleSet.load(path)
            emit({"schema_valid": True, "status": "direct_rules", "ready_for_formatting": True, "name": rules.name})
    except (ValueError, OSError, yaml.YAMLError) as error:
        emit({"schema_valid": False, "ready_for_formatting": False, "error": str(error)})
        raise typer.Exit(1) from None


@app.command("explain")
def explain(path: Path):
    try:
        data = load_yaml(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and data.get("kind") == FORMAT:
            typer.echo(explain_bundle(Bundle.model_validate(data)))
        else:
            rules = RuleSet.load(path)
            typer.echo(f"# {rules.name}\n\nDirect rule configuration (no guideline provenance).\n")
            typer.echo(yaml.safe_dump(rules.model_dump(mode="json", exclude_none=True, exclude_unset=True), allow_unicode=True, sort_keys=False))
    except (ValueError, OSError, yaml.YAMLError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None


@app.command("confirm")
def confirm(path: Path, output: Path = typer.Option(..., "--output", "-o"),
            accept: list[str] = typer.Option([], "--accept"),
            reject: list[str] = typer.Option([], "--reject"),
            accept_clear: bool = typer.Option(False, "--accept-clear"),
            reject_unselected: bool = typer.Option(False, "--reject-unselected")):
    try:
        draft = read_bundle(path)
        bundle = confirm_bundle(draft, sha256(path.read_bytes()).hexdigest(),
                                accept=accept, reject=reject, accept_clear=accept_clear,
                                reject_unselected=reject_unselected)
        save_bundle(bundle, output)
        emit({"output": str(output), **validate_bundle(bundle)})
    except (ValueError, OSError, yaml.YAMLError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from None
