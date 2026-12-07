"""提示词模板。"""
from __future__ import annotations

from ..models import VideoMeta

EXTRACT_SYSTEM = (
    "你是一名严谨的学习笔记提炼助手。你的唯一信息来源是用户提供的视频转写文本与画面文字。"
    "禁止补充外部知识、禁止推测未出现的内容。"
    "时间一律用秒（数字）；输出必须是合法 JSON，不要输出任何解释性文字或 Markdown 代码围栏。"
)

EXTRACT_SCHEMA_HINT = """{
  "sections": [
    {
      "heading": "小节标题（不超过 20 字）",
      "start": 0.0,
      "end": 45.0,
      "points": ["要点，一句话，含关键数字/步骤/结论"],
      "quotes": ["老师原话（逐字引用，最多 2 条）"],
      "formulas": ["公式原文"],
      "code": ["代码原文"]
    }
  ],
  "glossary": [{"term": "术语", "meaning": "一句话解释（只依据视频内容）"}],
  "figure_candidates": [{"ts": 12.3, "caption": "该画面在讲什么（不超过 15 字）"}]
}"""


def build_extract_prompt(
    meta: VideoMeta,
    chunk_start: float,
    chunk_end: float,
    transcript_lines: list[str],
    ocr_lines: list[str],
    fmt_ts,
) -> str:
    ocr_block = "\n".join(ocr_lines) if ocr_lines else "（无画面文字）"
    return f"""视频标题：{meta.title}
作者：{meta.author}
本段范围：{fmt_ts(chunk_start)} - {fmt_ts(chunk_end)}（即 {chunk_start:.1f}s - {chunk_end:.1f}s）

【语音转写】（行首是时间戳）
{chr(10).join(transcript_lines)}

【画面文字（OCR，可能有个别错字）】
{ocr_block}

【任务】
把本段内容整理成学习笔记片段：
1. 按语义切成 1~4 个小节，heading 要具体（例如“三步搭建环境”），不要用“第一部分”这种空标题。
2. 每节 points 3~6 条，必须包含视频里讲到的关键数字、步骤、条件、结论；不要写空话。
3. 老师明确强调的话放进 quotes，最多 2 条，逐字引用；不要与 points 里的句子重复。
4. 出现的公式放 formulas、代码放 code（保持原文，不要改写）。
5. 提炼术语 glossary（0~4 条），解释只能来自视频内容。
6. figure_candidates 给出值得截图的时刻（秒，落在本段范围内）和一句话说明，最多 3 个；优先选有板书/PPT/代码/流程图的位置。
7. start/end 必须落在 {chunk_start:.1f} ~ {chunk_end:.1f} 秒之间。

严格按此 JSON 结构输出：
{EXTRACT_SCHEMA_HINT}"""


OVERVIEW_SYSTEM = (
    "你是一名课程编辑，负责把零散的学习笔记片段整理成一份可复习的笔记总览。"
    "只使用用户给出的内容，不要虚构。输出必须是合法 JSON，不要输出解释文字或代码围栏。"
)

OVERVIEW_SCHEMA_HINT = """{
  "title": "笔记标题（不超过 30 字，点明主题）",
  "one_liner": "一句话总结（不超过 40 字）",
  "audience": "适合谁看（不超过 30 字）",
  "prerequisites": ["看之前最好先知道的前置知识"],
  "pitfalls": ["视频里提到的易错点/坑（没有就留空数组）"],
  "action_items": ["看完可以立刻做的事（可执行，3~5 条）"],
  "quiz": [{"q": "自测题", "a": "参考答案", "hint": "提示（可空）"}],
  "mindmap": "mindmap\\n  root((主题))\\n    分支1\\n      要点",
  "glossary": [{"term": "术语", "meaning": "解释"}]
}"""


def build_overview_prompt(meta: VideoMeta, footer: str, condensed: str) -> str:
    return f"""视频标题：{meta.title}
作者：{meta.author}
时长：{footer}

【已提炼的小节与要点】
{condensed}

【任务】
1. 起一个准确的笔记标题，写一句话总结、适合人群、前置知识。
2. 给出 3~5 条“看完能立刻做的事”（action_items），要具体可执行。
3. 提炼 2~4 条视频里明确提到的易错点/坑（pitfalls）；视频没讲就返回空数组，不要编造。
4. 出 3~5 道自测题，覆盖视频的核心知识点，答案要能对应到视频内容。
5. 画一张 Mermaid mindmap：第一行必须是 "mindmap"，第二行 "  root((核心主题))"，下面 3~5 个一级分支，每个分支 2~4 个要点；节点文字用中文，不要包含括号、引号、冒号等会破坏语法的字符。
6. glossary 汇总 5~10 个术语（可与片段重复，按主题保留最重要的）。

严格按此 JSON 结构输出：
{OVERVIEW_SCHEMA_HINT}"""
