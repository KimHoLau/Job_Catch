# -*- coding: utf-8 -*-
"""把职位列表导出为 PDF: 横版 A4 表格, reportlab 实现。

中文字体按优先级自动回退: 微软雅黑/黑体(Windows) → 苹方/macOS 与 Noto/Linux →
内置 STSong-Light CID 字体, 保证在中文 Windows 环境下开箱即用。
"""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle
from urllib.parse import quote

_FONT_CACHE: tuple[str, str] | None = None  # (regular, bold)

HEADERS = ["职位名称", "薪资", "地区", "经验", "学历", "公司", "行业 / 规模", "技能标签", "招聘者"]
# 横版 A4 (842pt) 减去左右页边距后可用约 786pt
COL_WIDTHS = [140, 58, 92, 46, 46, 108, 88, 148, 58]

ACCENT = HexColor("#2F54EB")
ZEBRA = HexColor("#F5F8FF")
GRID = HexColor("#D6E0F0")
DIM = HexColor("#6B7280")


def _get_fonts() -> tuple[str, str]:
    """注册并返回 (regular, bold) 中文字体名, 全部失败时回退到内置 CID 字体。"""
    global _FONT_CACHE
    if _FONT_CACHE:
        return _FONT_CACHE

    win = Path("C:/Windows/Fonts")
    candidates = [
        (win / "msyh.ttc", 0),      # 微软雅黑
        (win / "msyh.ttf", None),
        (win / "simhei.ttf", None),  # 黑体
        (Path("/System/Library/Fonts/PingFang.ttc"), 0),
        (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 0),
        (Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"), 0),
    ]
    for path, idx in candidates:
        if not path.exists():
            continue
        try:
            name = "JC-" + path.stem
            if idx is None:
                pdfmetrics.registerFont(TTFont(name, str(path)))
            else:
                pdfmetrics.registerFont(TTFont(name, str(path), subfontIndex=idx))
            bold = name
            bold_path = path.with_name(path.name.replace("msyh", "msyhbd"))
            if bold_path.exists():
                try:
                    pdfmetrics.registerFont(TTFont(name + "-Bold", str(bold_path), subfontIndex=0))
                    bold = name + "-Bold"
                except Exception:
                    pass
            _FONT_CACHE = (name, bold)
            return _FONT_CACHE
        except Exception:
            continue

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _FONT_CACHE = ("STSong-Light", "STSong-Light")
    return _FONT_CACHE


def _link_cell(job: str, link: str, styles):
    name = escape(job) or "—"
    if link.startswith("http"):
        return Paragraph(f'<a href="{quote(link, safe=":/?&=%.")}">{name}</a>', styles["link"])
    return Paragraph(name, styles["cell"])


def _two_line(top: str, bottom: str, styles) -> Paragraph:
    top, bottom = escape(top or ""), escape(bottom or "")
    if not top and not bottom:
        return Paragraph("—", styles["cell"])
    html = top or "&nbsp;"
    if bottom:
        html += f'<br/><font size="6.3" color="#6B7280">{bottom}</font>'
    return Paragraph(html, styles["cell"])


def export_pdf(jobs: list[dict], kw: str | None = None) -> bytes:
    """生成 PDF 并返回字节内容。kw 为网页端筛选关键词时, 在页眉注明。"""
    regular, bold = _get_fonts()
    buf = io.BytesIO()

    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4),
        leftMargin=28, rightMargin=28, topMargin=30, bottomMargin=36,
        title="Boss直聘职位信息汇总", author="Job Catch",
    )
    page_w = landscape(A4)[0]

    styles = {
        "title": ParagraphStyle("title", fontName=bold, fontSize=15, leading=20, textColor=HexColor("#1F2D3D")),
        "meta": ParagraphStyle("meta", fontName=regular, fontSize=8.5, leading=12, textColor=DIM),
        "cell": ParagraphStyle("cell", fontName=regular, fontSize=7.5, leading=9.8, textColor=HexColor("#24292F")),
        "link": ParagraphStyle("link", parent=None, fontName=regular, fontSize=7.5, leading=9.8,
                               textColor=HexColor("#1D4ED8")),
    }

    def footer(canv, _doc):
        canv.saveState()
        canv.setFont(regular, 7.5)
        canv.setFillColor(HexColor("#8A93A6"))
        canv.drawString(28, 16, "Job Catch · 数据来源: Boss直聘 · 仅供个人求职参考")
        canv.drawRightString(page_w - 28, 16, f"第 {canv.getPageNumber()} 页")
        canv.restoreState()

    story = [Paragraph("Boss直聘职位信息汇总", styles["title"]), Spacer(1, 4)]
    meta_bits = [f"共 {len(jobs)} 条", f"生成时间 {datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    if kw:
        meta_bits.insert(0, f"筛选关键词: {kw}")
    story.append(Paragraph(" · ".join(meta_bits), styles["meta"]))
    story.append(Spacer(1, 8))

    if not jobs:
        story.append(Paragraph("暂无数据。请先在网页端点击「开始抓取」, 或运行 catch.py 抓取后重试。",
                               styles["cell"]))
    else:
        data = [HEADERS]
        for j in jobs:
            salary = escape(j.get("salary") or "")
            salary_html = f'<font color="#FF6A00">{salary}</font>' if salary else "—"
            data.append([
                _link_cell(j.get("job") or "", j.get("link") or "", styles),
                Paragraph(salary_html, styles["cell"]),
                Paragraph(escape(j.get("area") or "") or "—", styles["cell"]),
                Paragraph(escape(j.get("exp") or "") or "—", styles["cell"]),
                Paragraph(escape(j.get("edu") or "") or "—", styles["cell"]),
                Paragraph(escape(j.get("company") or "") or "—", styles["cell"]),
                _two_line(j.get("industry") or "", f'{j.get("stage") or ""} {j.get("scale") or ""}'.strip(), styles),
                Paragraph(escape(j.get("skills") or "") or "—", styles["cell"]),
                _two_line(j.get("hr") or "", j.get("hr_title") or "", styles),
            ])
        table = LongTable(data, colWidths=COL_WIDTHS, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), bold),
            ("FONTSIZE", (0, 0), (-1, 0), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
            ("GRID", (0, 0), (-1, -1), 0.4, GRID),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
