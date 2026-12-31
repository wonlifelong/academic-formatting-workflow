from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ParagraphRule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    font_name: str | None = Field(default=None, min_length=1)
    east_asia_font: str | None = Field(default=None, min_length=1)
    font_size_pt: float | None = Field(default=None, gt=0, le=100, multiple_of=0.5)
    line_spacing: float | None = Field(default=None, gt=0, le=5)
    space_before_pt: float | None = Field(default=None, ge=0)
    space_after_pt: float | None = Field(default=None, ge=0)
    first_line_indent_pt: float | None = None
    alignment: Literal["left", "right", "center", "both", "justify"] | None = None


class PageRule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    width_cm: float | None = Field(default=None, gt=0, le=55)
    height_cm: float | None = Field(default=None, gt=0, le=55)
    top_cm: float | None = Field(default=None, ge=0, le=20)
    bottom_cm: float | None = Field(default=None, ge=0, le=20)
    left_cm: float | None = Field(default=None, ge=0, le=20)
    right_cm: float | None = Field(default=None, ge=0, le=20)


    @model_validator(mode="after")
    def validate_page(self):
        if (self.width_cm is not None and self.left_cm is not None and self.right_cm is not None
                and self.left_cm + self.right_cm >= self.width_cm):
            raise ValueError("Horizontal margins must leave positive page width")
        if (self.height_cm is not None and self.top_cm is not None and self.bottom_cm is not None
                and self.top_cm + self.bottom_cm >= self.height_cm):
            raise ValueError("Vertical margins must leave positive page height")
        return self


class TableRule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    alignment: Literal["left", "center", "right"] | None = None
    border: Literal["none", "single"] | None = None
    border_width_pt: float = Field(default=0.5, ge=0.25, le=6, multiple_of=0.125)


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = "Default"
    page: PageRule | None = None
    body: ParagraphRule | None = None
    title: ParagraphRule | None = None
    headings: dict[int, ParagraphRule] = Field(default_factory=dict)
    abstract: ParagraphRule | None = None
    keywords: ParagraphRule | None = None
    caption: ParagraphRule | None = None
    references: ParagraphRule | None = None
    table: TableRule | None = None
    body_style: str = "Normal"
    font_size_pt: float = Field(default=12, gt=0, le=100, multiple_of=0.5)
    font_name: str | None = None
    east_asia_font: str | None = None
    line_spacing: float = Field(default=1.5, gt=0, le=5)
    space_before_pt: float | None = Field(default=None, ge=0)
    space_after_pt: float | None = Field(default=None, ge=0)
    first_line_indent_pt: float | None = None
    alignment: Literal["left", "right", "center", "both", "justify"] | None = None
    margin_cm: float = Field(default=2.54, gt=0, le=10)
    unit_spacing: Literal["space", "none", "consistent"] = "consistent"
    caption_start: int = Field(default=1, ge=1)
    check_candidates: bool = True
    abbreviation_allowlist: list[str] = Field(default_factory=lambda: ["DNA", "RNA", "PCR", "ANOVA", "USA", "DOI", "ISBN"])

    @field_validator("headings", mode="before")
    @classmethod
    def unique_heading_levels(cls, headings):
        if isinstance(headings, dict):
            if any(str(key) not in "123456789" or len(str(key)) != 1 for key in headings):
                raise ValueError("Heading keys must be integers from 1 to 9")
            if len({str(key) for key in headings}) != len(headings):
                raise ValueError("Duplicate heading level")
        return headings

    @field_validator("headings")
    @classmethod
    def valid_heading_levels(cls, headings):
        if any(level < 1 or level > 9 for level in headings):
            raise ValueError("Heading levels must be between 1 and 9")
        return headings

    @classmethod
    def load(cls, path: Path | None = None) -> "RuleSet":
        if path is None:
            return cls()
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() in {".yaml", ".yml"}:
            from .yaml_rules import load_yaml
            data = load_yaml(text)
            if isinstance(data, dict) and data.get("kind") == "paperlint-rule-bundle":
                from .rule_builder import Bundle, approved_rules
                return approved_rules(Bundle.model_validate(data))
        else:
            import json
            def unique(pairs):
                result = dict(pairs)
                if len(result) != len(pairs):
                    raise ValueError("Duplicate JSON rule key")
                return result
            data = json.loads(text, object_pairs_hook=unique)
        # Built-in defaults apply only when no file is supplied.
        if isinstance(data, dict):
            flat = {key: data.pop(key) for key in ParagraphRule.model_fields if key in data}
            if flat and "body" in data:
                raise ValueError("Use either flat paragraph properties or body, not both")
            data.setdefault("body", flat)
            if "margin_cm" in data and "page" in data:
                raise ValueError("Use either margin_cm or page, not both")
            if "margin_cm" not in data:
                data.setdefault("page", {})
            if data["body"] is None or ("page" in data and data["page"] is None):
                raise ValueError("Use an empty mapping instead of null for body or page")
        return cls.model_validate(data)

    def paragraph_rule(self, item: dict) -> ParagraphRule | None:
        kind = item["kind"]
        if kind == "heading":
            return self.headings.get(item["heading_level"])
        if kind == "title":
            return self.title
        if kind in {"abstract", "abstract_body"}:
            return self.abstract
        if kind == "keywords":
            return self.keywords
        if kind == "caption":
            return self.caption
        if kind in {"reference_entry", "references_heading"}:
            return self.references
        if kind in {"body", "unknown"} and item["style"] == self.body_style:
            if self.body is not None:
                return self.body
            return ParagraphRule.model_validate({
                key: getattr(self, key) for key in ParagraphRule.model_fields
            })
        return None


class Finding(BaseModel):
    rule_id: str
    severity: Literal["error", "warning", "info"] = "warning"
    location: str
    original_value: float | str | int | None = None
    expected_value: float | str | int | None = None
    suggestion: str
    confidence: float = Field(default=1, ge=0, le=1)
    autofixable: bool = False
    status: Literal["confirmed", "needs_review", "unknown"] = "confirmed"
    paragraph_index: int | None = None

    @property
    def rule(self):
        return self.rule_id

    @property
    def message(self):
        return self.suggestion

    @property
    def expected(self):
        return self.expected_value

    @property
    def actual(self):
        return self.original_value


class SemanticSuggestion(BaseModel):
    paragraph_index: int = Field(ge=0)
    message: str = Field(min_length=1)



