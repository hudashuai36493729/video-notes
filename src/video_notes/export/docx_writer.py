"""Word（.docx）导出。"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

from ..notes.chunker import fmt_ts
from .service import ExportData

FONT = "Microsoft YaHei"
CODE_FONT = "Consolas"
GRAY = RGBColor(0x6B, 0x72, 0x80)
DARK = RGBColor(0x1F, 0x29, 0x37)


def _set_east_asian(target, name: str) -> None:
    """给 style / run 的 rPr 设置中文字体，避免 Word 里中文回退成宋体。"""
    r_pr = target.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    r_fonts.set(qn("w:eastAsia"), name)
    r_fonts.set(qn("w:ascii"), name)
    r_fonts.set(qn("w:hAnsi"), name)


def _setup(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(1.8)

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(10.5)
    _set_east_asian(normal.element, FONT)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.35

    for name, size in (("Heading 1", 15), ("Heading 2", 12.5)):
        style = doc.styles[name]
        style.font.name = FONT
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = DARK
        _set_east_asian(style.element, FONT)


def _shade(paragraph, fill: str = "F3F4F6") -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    p_pr.append(shd)


def _cell_shade(cell, fill: str = "E5E7EB") -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def write_docx(data: ExportData, out: Path) -> Path:
    doc = Document()
    _setup(doc)
    note = data.doc
    meta = data.meta

    # 标题与摘要
    title = doc.add_paragraph()
    run = title.add_run(note.title)
    run.bold = True
    run.font.size = Pt(22)
    run.font.name = FONT
    _set_east_asian(run._element, FONT)
    title.paragraph_format.space_after = Pt(6)

    if note.one_liner:
        line = doc.add_paragraph()
        quote = line.add_run(note.one_liner)
        quote.italic = True
        quote.font.color.rgb = GRAY
        quote.font.size = Pt(11)

    # 元信息
    info = doc.add_paragraph()
    info_run = info.add_run(
        f"来源：{meta.url}\n作者：{meta.author or '—'}    时长：{fmt_ts(meta.duration)}"
        + (f"    适合：{note.audience}" if note.audience else "")
    )
    info_run.font.size = Pt(9)
    info_run.font.color.rgb = GRAY

    if note.prerequisites:
        doc.add_heading("前置知识", level=2)
        for item in note.prerequisites:
            doc.add_paragraph(item, style="List Bullet")

    if note.outline:
        doc.add_heading("目录", level=2)
        table = doc.add_table(rows=1, cols=2)
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        header = table.rows[0].cells
        for cell, text in zip(header, ("时间", "小节")):
            cell.paragraphs[0].add_run(text).bold = True
            _cell_shade(cell)
        for section in note.outline:
            row = table.add_row().cells
            row[0].text = (
                f"{fmt_ts(section.start)}–{fmt_ts(section.end)}" if section.end > section.start else fmt_ts(section.start)
            )
            row[1].text = section.heading
        for row in table.rows:
            row.cells[0].width = Cm(3.4)

    # 正文
    doc.add_page_break()
    doc.add_heading("笔记正文", level=1)
    for index, section in enumerate(note.outline, start=1):
        doc.add_heading(f"{index}. {section.heading}", level=2)
        span = f"{fmt_ts(section.start)}–{fmt_ts(section.end)}" if section.end > section.start else fmt_ts(section.start)
        stamp = doc.add_paragraph()
        stamp_run = stamp.add_run(f"⏱ {span}")
        stamp_run.font.size = Pt(9)
        stamp_run.font.color.rgb = GRAY

        for point in section.points:
            doc.add_paragraph(point, style="List Bullet")
        for item in section.quotes:
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Cm(0.6)
            run = paragraph.add_run(f"“{item}”")
            run.italic = True
            run.font.color.rgb = GRAY

        for code_item in section.formulas:
            _add_code(doc, code_item)
        for code_item in section.code:
            _add_code(doc, code_item)

        for figure in section.figures:
            path = data.figure_file(figure.path) if figure.path else None
            if path and path.exists():
                try:
                    doc.add_picture(str(path), width=Inches(6.0))
                    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                except Exception:
                    continue
                caption = doc.add_paragraph()
                caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
                caption_run = caption.add_run(f"{fmt_ts(figure.ts)} · {figure.caption or '关键画面'}")
                caption_run.italic = True
                caption_run.font.size = Pt(8.5)
                caption_run.font.color.rgb = GRAY

    if note.pitfalls:
        doc.add_heading("易错点", level=1)
        for item in note.pitfalls:
            doc.add_paragraph(f"⚠ {item}", style="List Bullet")

    if note.glossary:
        doc.add_heading("术语表", level=1)
        table = doc.add_table(rows=1, cols=2)
        table.style = "Table Grid"
        header = table.rows[0].cells
        for cell, text in zip(header, ("术语", "解释")):
            cell.paragraphs[0].add_run(text).bold = True
            _cell_shade(cell)
        for item in note.glossary:
            row = table.add_row().cells
            row[0].text = item.term
            row[1].text = item.meaning
        for row in table.rows:
            row.cells[0].width = Cm(4.2)

    if note.action_items:
        doc.add_heading("行动清单", level=1)
        for item in note.action_items:
            doc.add_paragraph(f"☐ {item}")

    if note.quiz:
        doc.add_heading("自测题", level=1)
        for index, item in enumerate(note.quiz, start=1):
            question = doc.add_paragraph()
            question_run = question.add_run(f"第 {index} 题：{item.q}")
            question_run.bold = True
            answer = doc.add_paragraph()
            answer.add_run("参考答案：").bold = True
            answer.add_run(item.a)
            if item.hint:
                hint = doc.add_paragraph()
                hint_run = hint.add_run(f"提示：{item.hint}")
                hint_run.font.size = Pt(9)
                hint_run.font.color.rgb = GRAY

    if note.mindmap:
        doc.add_heading("思维导图（Mermaid 源码）", level=1)
        _add_code(doc, note.mindmap)
        tip = doc.add_paragraph()
        tip_run = tip.add_run("提示：把上面这段贴到支持 Mermaid 的编辑器（Obsidian / Typora / 语雀）即可渲染成图。")
        tip_run.font.size = Pt(8.5)
        tip_run.font.color.rgb = GRAY

    footer = doc.add_paragraph()
    footer_run = footer.add_run(
        f"由 video-notes 生成 · 模型 {note.meta.model} · 转写 {note.meta.asr_source} · "
        f"仅供个人学习，版权归原作者所有"
    )
    footer_run.font.size = Pt(8)
    footer_run.font.color.rgb = GRAY

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def _add_code(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(6)
    paragraph.paragraph_format.left_indent = Cm(0.3)
    run = paragraph.add_run(text)
    run.font.name = CODE_FONT
    run.font.size = Pt(9)
    _set_east_asian(run._element, CODE_FONT)
    _shade(paragraph)
