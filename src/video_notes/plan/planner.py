"""从结构化笔记生成学习计划（LLM）。"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ErrorCode, VNError
from ..notes.llm import LLMClient
from .prompt import PLAN_GENERATION_PROMPT, PLAN_SYSTEM

logger = logging.getLogger(__name__)


def build_plan_user_input(note_doc: dict[str, Any], meta: dict[str, Any], goal: str, today: str) -> str:
    """把笔记内容构造成计划生成输入：目标是「掌握这份资料」。"""
    title = str(note_doc.get("title") or meta.get("title") or "").strip()
    one_liner = str(note_doc.get("one_liner") or "").strip()
    audience = str(note_doc.get("audience") or "").strip()
    prerequisites = note_doc.get("prerequisites") or []
    pitfalls = note_doc.get("pitfalls") or []
    outline = note_doc.get("outline") or []
    glossary = note_doc.get("glossary") or []
    action_items = note_doc.get("action_items") or []
    quiz = note_doc.get("quiz") or []

    goal_line = goal.strip() or f"掌握《{title}》的核心内容，并能独立复述与应用"
    lines: list[str] = []
    lines.append(f"学习目标：{goal_line}")
    lines.append("达成标准：能复述核心概念、完成资料中的实践动作、通过资料中的自测题。")
    lines.append(f"当前日期：{today}")
    lines.append(f"计划开始日期：{today}")

    if one_liner:
        lines.append(f"内容主题：{one_liner}")
    if audience:
        lines.append(f"适合人群：{audience}")
    if prerequisites:
        lines.append("前置知识：" + "、".join(str(x) for x in prerequisites))
    if pitfalls:
        lines.append("易错点：" + "、".join(str(x) for x in pitfalls))

    if outline:
        lines.append("")
        lines.append("【学习资料大纲】（务必围绕它规划，不要偏离）")
        for sec in outline:
            heading = str(sec.get("heading") or "").strip()
            points = sec.get("points") or []
            if not heading and not points:
                continue
            lines.append(f"- {heading}")
            for p in points[:6]:
                lines.append(f"    · {p}")
    if glossary:
        terms = "；".join(f"{g.get('term')}：{g.get('meaning')}" for g in glossary[:15])
        lines.append(f"术语表：{terms}")
    if action_items:
        lines.append("行动清单：" + "；".join(str(x) for x in action_items))
    if quiz:
        qs = "；".join(str(q.get("q")) for q in quiz[:5])
        lines.append(f"自测题：{qs}")

    return "\n".join(lines)


def _plan_sidecar(md_path: str | None, video_id: str | None) -> Path | None:
    if not md_path or not video_id:
        return None
    return Path(md_path).parent / f"{video_id}.plan.json"


class Planner:
    """把一份学习笔记转成学习计划（复用 LLMClient，成本计入）。"""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.llm = LLMClient(settings)

    def generate(
        self,
        note_doc: dict[str, Any],
        meta: dict[str, Any],
        md_path: str | None = None,
        goal: str = "",
        today: str | None = None,
    ) -> dict[str, Any]:
        today = today or date.today().isoformat()
        sidecar = _plan_sidecar(md_path, meta.get("video_id"))

        # 命中缓存直接复用（同一份笔记的同一目标，计划稳定）
        if sidecar and sidecar.exists():
            try:
                cached = json.loads(sidecar.read_text(encoding="utf-8"))
                if cached.get("isComplete") is True:
                    logger.info("复用已生成计划：%s", sidecar)
                    return cached
            except Exception:
                pass

        user_input = build_plan_user_input(note_doc, meta, goal, today)
        data = self.llm.json_chat(PLAN_SYSTEM, PLAN_GENERATION_PROMPT + "\n\n" + user_input, max_tokens=8000, temperature=0.3)
        if not isinstance(data, dict):
            raise VNError(ErrorCode.E_LLM, "计划生成返回异常")

        if sidecar:
            try:
                sidecar.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                logger.warning("计划结果落盘失败：%s", sidecar)
        return data
