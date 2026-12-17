"""Deck JSON -> .pptx with python-pptx. Chart and table data come straight
from query results, so what is plotted is exactly what the warehouse returned.

With a company template, set `layouts` in config.yaml to the template's
layout names; fonts, colours and logos then come from the template."""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

from .analysis import Formatter, is_numeric
from .schema import Deck, Slide
from .warehouse import QueryResult

DEFAULT_LAYOUTS = {"title": "Title Slide", "section": "Section Header",
                   "content": "Title and Content", "title_only": "Title Only"}
_CHART = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS,
          "pie": XL_CHART_TYPE.PIE}


class Renderer:
    def __init__(self, template: str | Path | None = None, layouts: dict | None = None,
                 formatter: Formatter | None = None):
        self.prs = Presentation(str(template)) if template else Presentation()
        if not template:  # default template is 4:3; use 16:9
            self.prs.slide_width, self.prs.slide_height = Inches(13.333), Inches(7.5)
        names = {**DEFAULT_LAYOUTS, **(layouts or {})}
        by_name = {l.name: l for l in self.prs.slide_layouts}
        missing = [n for n in names.values() if n not in by_name]
        if missing:
            raise ValueError(f"template has no layouts named {missing}; available: {list(by_name)}")
        self.layouts = {k: by_name[v] for k, v in names.items()}
        self.fmt = formatter or Formatter()
        self.own_template = bool(template)
        self.W, self.H = self.prs.slide_width, self.prs.slide_height
        self.margin = Inches(0.6)
        self.top = Inches(1.6)

    # ---------- helpers ----------
    def _new(self, layout_key: str, title: str):
        slide = self.prs.slides.add_slide(self.layouts[layout_key])
        if not self.own_template:  # stretch the 4:3 default placeholders across 16:9
            for ph in slide.placeholders:
                ph.left, ph.width = self.margin, self.W - 2 * self.margin
            if layout_key == "title_only" and slide.shapes.title is not None:
                t = slide.shapes.title
                t.top, t.height = Inches(0.4), Inches(1.0)
                t.text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
            elif layout_key in ("title", "section") and len(slide.placeholders) > 1:
                slide.placeholders[0].top, slide.placeholders[0].height = Inches(2.0), Inches(2.0)
                slide.placeholders[1].top, slide.placeholders[1].height = Inches(4.2), Inches(1.0)
        if slide.shapes.title is not None:
            slide.shapes.title.text = title
            if not self.own_template and layout_key == "title_only":
                slide.shapes.title.text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
                slide.shapes.title.text_frame.paragraphs[0].font.size = Pt(30)
        return slide

    def _num_format(self, cols: list[str], values: list) -> str:
        kind = self.fmt.kind(cols[0])
        big = max((abs(v) for v in values if isinstance(v, (int, float))), default=0)
        if kind == "percent":
            return "0%"
        prefix = f'"{self.fmt.currency}"' if kind == "currency" else ""
        if big >= 1e6:
            return prefix + '#,##0.0,,"M"'
        if big >= 1e4:
            return prefix + '#,##0,"K"'
        return prefix + "#,##0"

    def _body_box(self):
        return self.margin, self.top, self.W - 2 * self.margin, self.H - self.top - Inches(0.5)

    def _text(self, slide, bullets, left, top, width, height, size=18):
        tf = slide.shapes.add_textbox(left, top, width, height).text_frame
        tf.word_wrap = True
        for i, b in enumerate(bullets):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = f"• {b}"
            p.font.size = Pt(size)
            p.space_after = Pt(10)

    def _cell(self, v, col: str) -> str:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return self.fmt.fmt(v, self.fmt.kind(col))
        return "" if v is None else str(v)

    # ---------- layouts ----------
    def add(self, s: Slide, results: dict[str, QueryResult]):
        {"title": self._title, "section": self._section, "bullets": self._bullets,
         "kpi": self._kpi, "chart": self._chart, "table": self._table}[s.layout](s, results)

    def _title(self, s, _):
        slide = self._new("title", s.title)
        if s.subtitle and len(slide.placeholders) > 1:
            slide.placeholders[1].text = s.subtitle
        self._notes(slide, s)

    def _section(self, s, _):
        slide = self._new("section", s.title)
        if s.subtitle and len(slide.placeholders) > 1:
            slide.placeholders[1].text = s.subtitle
        self._notes(slide, s)

    def _bullets(self, s, _):
        slide = self._new("title_only", s.title)
        self._text(slide, s.bullets, *self._body_box(), size=22)
        self._notes(slide, s)

    def _kpi(self, s, _):
        slide = self._new("title_only", s.title)
        left, top, width, _h = self._body_box()
        top += Inches(0.5)
        n, gap = len(s.kpis), Inches(0.3)
        w = int((width - gap * (n - 1)) / n)
        for i, k in enumerate(s.kpis):
            x = left + i * (w + gap)
            box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, top, w, Inches(2.4))  # rectangle
            box.fill.solid()
            box.fill.fore_color.rgb = RGBColor(0xF2, 0xF4, 0xF7)
            box.line.fill.background()
            tf = box.text_frame
            tf.word_wrap = True
            lines = [(k.value, 40, True), (k.label, 16, False)] + ([(k.delta, 14, False)] if k.delta else [])
            for j, (text, size, bold) in enumerate(lines):
                p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                p.text, p.alignment = text, PP_ALIGN.CENTER
                p.font.size, p.font.bold = Pt(size), bold
                p.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)
        if s.bullets:
            self._text(slide, s.bullets, left, top + Inches(2.9), width, Inches(2))
        self._notes(slide, s)

    def _chart(self, s, results):
        slide = self._new("title_only", s.title)
        spec, r = s.chart, results[s.chart.query_id]
        left, top, width, height = self._body_box()
        chart_w = int(width * (0.66 if s.bullets else 1.0))
        data = CategoryChartData()
        data.categories = [self._cell(v, spec.x) for v in r.column(spec.x)]
        for col in spec.y:
            data.add_series(col.replace("_", " ").title(), [v or 0 for v in r.column(col)])
        gframe = slide.shapes.add_chart(_CHART[spec.type], left, top, chart_w, height, data)
        chart = gframe.chart
        chart.has_legend = len(spec.y) > 1 or spec.type == "pie"
        if spec.type != "pie":
            values = [v for c in spec.y for v in r.column(c)]
            axis = chart.value_axis
            axis.tick_labels.number_format = self._num_format(spec.y, values)
            axis.tick_labels.number_format_is_linked = False
            axis.has_major_gridlines = True
            if spec.type == "bar":
                axis.minimum_scale = 0  # truncated bar axes exaggerate differences
            chart.font.size = Pt(12)
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        if spec.title:
            chart.has_title = True
            chart.chart_title.text_frame.text = spec.title
        if spec.type == "pie":
            plot = chart.plots[0]
            plot.has_data_labels = True
            plot.data_labels.number_format, plot.data_labels.number_format_is_linked = "0%", False
            plot.data_labels.show_percentage, plot.data_labels.show_value = True, False
        if s.bullets:
            gap = Inches(0.3)
            self._text(slide, s.bullets, left + chart_w + gap, top, width - chart_w - gap, height, size=16)
        self._notes(slide, s)

    def _table(self, s, results):
        slide = self._new("title_only", s.title)
        spec, r = s.table, results[s.table.query_id]
        cols = spec.columns or r.columns
        idx = [r.columns.index(c) for c in cols]
        rows = r.rows[: spec.max_rows]
        left, top, width, height = self._body_box()
        row_h = Inches(0.4)
        shape = slide.shapes.add_table(len(rows) + 1, len(cols), left, top, width,
                                       Emu(min(height, row_h * (len(rows) + 1))))
        table = shape.table
        numeric = [is_numeric(r.column(c)) for c in cols]
        for j, c in enumerate(cols):
            table.cell(0, j).text = c.replace("_", " ").title()
        for i, row in enumerate(rows, 1):
            for j, k in enumerate(idx):
                cell = table.cell(i, j)
                cell.text = self._cell(row[k], cols[j])
                para = cell.text_frame.paragraphs[0]
                para.font.size = Pt(12)
                if numeric[j]:
                    para.alignment = PP_ALIGN.RIGHT
        self._notes(slide, s)

    def _notes(self, slide, s: Slide):
        if s.notes:
            slide.notes_slide.notes_text_frame.text = s.notes

    def render(self, deck: Deck, results: dict[str, QueryResult], out: str | Path) -> Path:
        for s in deck.slides:
            self.add(s, results)
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(str(out))
        return out
