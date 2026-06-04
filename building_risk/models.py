from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["low", "medium", "high", "critical"]
DocumentSuitability = Literal["inspection_report", "out_of_scope", "uncertain"]
DefectCategory = Literal[
    "structural_crack",
    "structural",
    "water_ingress",
    "corrosion",
    "concrete_spalling",
    "fire_safety",
    "building_envelope",
    "roofing",
    "mechanical",
    "plumbing",
    "electrical",
    "vertical_transportation",
    "accessibility",
    "site",
    "interior",
    "other",
]
CostType = Literal["immediate", "short_term", "capital_reserve", "not_stated"]


class Page(BaseModel):
    page_number: int
    text: str


class DocumentClassification(BaseModel):
    suitability: DocumentSuitability
    reason: str


class Defect(BaseModel):
    category: DefectCategory
    description: str
    location: str
    severity: Severity = "medium"
    recommended_action: str
    source_page: int
    source_quote: str
    confidence: float = Field(default=0.7, ge=0, le=1)
    estimated_cost: float | None = Field(default=None, ge=0)
    cost_type: CostType = "not_stated"


class DefectList(BaseModel):
    defects: list[Defect]


class RiskAssessment(BaseModel):
    score: int = Field(ge=0, le=100)
    priority: Severity
    summary: str
    reasons: list[str]
