"""LLM 输出校验模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class ExtractedSection(BaseModel):
    heading: str
    start: float = 0.0
    end: float = 0.0
    points: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)
    formulas: list[str] = Field(default_factory=list)
    code: list[str] = Field(default_factory=list)


class FigureCandidate(BaseModel):
    ts: float = 0.0
    caption: str = ""


class ExtractedChunk(BaseModel):
    sections: list[ExtractedSection] = Field(default_factory=list)
    glossary: list[dict[str, str]] = Field(default_factory=list)
    figure_candidates: list[FigureCandidate] = Field(default_factory=list)


class Overview(BaseModel):
    title: str = ""
    one_liner: str = ""
    audience: str = ""
    prerequisites: list[str] = Field(default_factory=list)
    pitfalls: list[str] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)
    quiz: list[dict[str, str]] = Field(default_factory=list)
    mindmap: str = ""
    glossary: list[dict[str, str]] = Field(default_factory=list)
