from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["low", "medium", "high", "critical"]


class Page(BaseModel):
    page_number: int
    text: str


class Defect(BaseModel):
    category: str
    description: str
    location: str = "Not stated"
    severity: Severity = "medium"
    recommended_action: str = "Review during the next inspection."
    source_page: int
    source_quote: str
    confidence: float = Field(default=0.7, ge=0, le=1)


class DefectList(BaseModel):
    defects: list[Defect]


class RiskAssessment(BaseModel):
    score: int = Field(ge=0, le=100)
    priority: Severity
    summary: str
    reasons: list[str]


class Citation(BaseModel):
    page: int
    quote: str


class Answer(BaseModel):
    text: str
    citations: list[Citation]

