"""Constrained academic-review schema and provider-independent profile."""
from hashlib import sha256
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The model selects an issue and a literal range. All displayed advice is
# controlled by this catalog, so generated citations or numerical claims
# cannot be inserted into a document.
CATALOG = {
    "expression": ("academic_expression", "Review academic wording, clarity and precision in this passage."),
    "logic": ("academic_expression", "Check whether the transition and reasoning are sufficiently explicit."),
    "method_detail": ("methods", "Check whether the procedure, materials, conditions and reproducibility details are sufficiently specified."),
    "design": ("design_statistics", "Review the experimental design, controls, independence and possible confounding factors."),
    "statistics": ("design_statistics", "Check whether the statistical method, assumptions and reporting are appropriate for the design."),
    "sample_size": ("replication", "Clarify the sample size, experimental unit and the number of independent observations where applicable."),
    "replicate_type": ("replication", "Clarify whether these are independent biological replicates or technical repeats and how repeats were analyzed."),
    "overclaim": ("inference", "Check whether this inference is supported by the reported evidence and whether uncertainty or limitations should be stated."),
    "terminology": ("terminology", "Check consistency of this term with definitions and usage elsewhere in the manuscript."),
    "figure_table": ("figure_table", "Compare this statement with the corresponding figure or table, including labels, units and values."),
    "evidence": ("citations_evidence", "Check whether this claim requires an appropriate supporting source or additional evidence."),
}


class ReviewParagraph(BaseModel):
    paragraph_id: str
    index: int
    text: str
    kind: str


class ReviewContext(BaseModel):
    profile: Literal["academic"] = "academic"
    paragraphs: list[ReviewParagraph]
    tables: list[dict] = Field(default_factory=list)
    captions: list[dict] = Field(default_factory=list)


class ProposedIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    paragraph_id: str = Field(min_length=1, max_length=128)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=2000)
    issue_code: str
    confidence: float = Field(ge=0, le=1, default=0.5)

    @model_validator(mode="after")
    def validate_issue(self):
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        if self.issue_code not in CATALOG:
            raise ValueError("Unknown academic review issue")
        return self


class ReviewAdapter(Protocol):
    name: str

    def review(self, context: ReviewContext) -> list[dict | ProposedIssue]: ...


def paragraph_id(index: int, text: str) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()[:20]
    return f"p{index}:{digest}"


def fingerprint(issue: ProposedIssue) -> str:
    key = f"{issue.paragraph_id}|{issue.start}|{issue.end}|{issue.issue_code}"
    return sha256(key.encode("utf-8")).hexdigest()


def comment_message(issue: ProposedIssue) -> str:
    dimension, suggestion = CATALOG[issue.issue_code]
    return f"[PaperLint academic | {dimension}] {suggestion}\nPaperLint-ID: {fingerprint(issue)}"
