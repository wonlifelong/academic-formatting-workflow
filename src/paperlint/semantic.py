"""Optional semantic review interface. No network access or provider by default."""
from pathlib import Path
from typing import Protocol

from .document import inspect_document
from .models import SemanticSuggestion


class SemanticReviewer(Protocol):
    def review(self, paragraphs: list[dict]) -> list[SemanticSuggestion]: ...


def review_document(source: Path, reviewer: SemanticReviewer) -> list[SemanticSuggestion]:
    paragraphs = inspect_document(source)["paragraphs"]
    suggestions = [SemanticSuggestion.model_validate(item) for item in reviewer.review(paragraphs)]
    if any(item.paragraph_index >= len(paragraphs) for item in suggestions):
        raise ValueError("Reviewer returned an invalid paragraph index")
    return suggestions
