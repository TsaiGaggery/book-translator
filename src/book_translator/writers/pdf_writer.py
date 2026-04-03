"""Convert the book IR to a PDF file using ReportLab."""

from __future__ import annotations

from io import BytesIO
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    PageBreak,
    Paragraph as RLParagraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table as RLTable,
    TableStyle,
)

from ..models import (
    Blockquote,
    Book,
    Caption,
    Chapter,
    CodeBlock,
    Heading,
    HorizontalRule,
    Image,
    InlineImage,
    ListItem,
    Paragraph,
    Run,
    Table,
    TableCell,
)
from ..utils import get_image_dimensions_from_bytes


class PdfWriter:
    """Render a :class:`Book` as a PDF document."""

    _CJK_FONT = "STSong-Light"

    def __init__(self) -> None:
        self._register_fonts()
        self.styles = self._build_styles()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def write(self, book: Book, output_path: str) -> None:
        """Write *book* to *output_path* as a PDF file."""
        doc = SimpleDocTemplate(
            output_path,
            pagesize=A4,
            topMargin=2.54 * cm,
            bottomMargin=2.54 * cm,
            leftMargin=2.54 * cm,
            rightMargin=2.54 * cm,
        )

        story: list = []
        for chapter in book.chapters:
            for element in chapter.elements:
                flowables = self._element_to_flowables(element)
                story.extend(flowables)

        doc.build(story)

    # ------------------------------------------------------------------
    # Font registration
    # ------------------------------------------------------------------

    def _register_fonts(self) -> None:
        try:
            pdfmetrics.registerFont(UnicodeCIDFont(self._CJK_FONT))
        except Exception:
            # Font may already be registered or unavailable; continue
            # gracefully so the writer still works for Latin-only content.
            pass

    # ------------------------------------------------------------------
    # Style definitions
    # ------------------------------------------------------------------

    def _build_styles(self) -> dict[str, ParagraphStyle]:
        """Return a dict of named :class:`ParagraphStyle` objects."""
        ss = getSampleStyleSheet()
        base_font = "Helvetica"
        mono_font = "Courier"

        styles: dict[str, ParagraphStyle] = {}

        styles["Normal"] = ParagraphStyle(
            "BookNormal",
            parent=ss["Normal"],
            fontName=base_font,
            fontSize=11,
            leading=14,
            spaceAfter=6,
        )

        for level in range(1, 6):
            size = {1: 24, 2: 20, 3: 16, 4: 14, 5: 12}[level]
            styles[f"Heading{level}"] = ParagraphStyle(
                f"BookHeading{level}",
                parent=ss["Normal"],
                fontName=f"{base_font}-Bold",
                fontSize=size,
                leading=size + 4,
                spaceBefore=12,
                spaceAfter=6,
            )

        styles["Code"] = ParagraphStyle(
            "BookCode",
            parent=ss["Normal"],
            fontName=mono_font,
            fontSize=8,
            leading=10,
            spaceAfter=6,
            backColor=colors.Color(0.95, 0.95, 0.95),
            leftIndent=18,
            rightIndent=18,
        )

        styles["Caption"] = ParagraphStyle(
            "BookCaption",
            parent=ss["Normal"],
            fontName=f"{base_font}-Oblique",
            fontSize=9,
            leading=11,
            alignment=1,  # centre
            spaceAfter=8,
        )

        styles["Blockquote"] = ParagraphStyle(
            "BookBlockquote",
            parent=ss["Normal"],
            fontName=f"{base_font}-Oblique",
            fontSize=11,
            leading=14,
            leftIndent=36,
            textColor=colors.Color(0.33, 0.33, 0.33),
            spaceAfter=6,
        )

        styles["ListItem"] = ParagraphStyle(
            "BookListItem",
            parent=ss["Normal"],
            fontName=base_font,
            fontSize=11,
            leading=14,
            leftIndent=36,
            firstLineIndent=-18,
            spaceAfter=4,
        )

        return styles

    # ------------------------------------------------------------------
    # Element dispatch
    # ------------------------------------------------------------------

    def _element_to_flowables(self, element) -> list:
        """Convert a single IR element into a list of ReportLab flowables."""
        if isinstance(element, Heading):
            return self._heading(element)
        if isinstance(element, Paragraph):
            return self._paragraph(element)
        if isinstance(element, Image):
            return self._image(element)
        if isinstance(element, Caption):
            return self._caption(element)
        if isinstance(element, Table):
            return self._table(element)
        if isinstance(element, CodeBlock):
            return self._code_block(element)
        if isinstance(element, ListItem):
            return self._list_item(element)
        if isinstance(element, Blockquote):
            return self._blockquote(element)
        if isinstance(element, HorizontalRule):
            return self._horizontal_rule()
        return []

    # ------------------------------------------------------------------
    # Individual element renderers
    # ------------------------------------------------------------------

    def _heading(self, heading: Heading) -> list:
        level = min(max(heading.level, 1), 5)
        style = self.styles[f"Heading{level}"]
        return [RLParagraph(xml_escape(heading.text), style)]

    def _paragraph(self, para: Paragraph) -> list:
        markup = self._runs_to_markup(para.runs)
        style = self.styles["Normal"]

        if para.indent:
            style = ParagraphStyle(
                "Indented",
                parent=style,
                leftIndent=36,
            )

        if para.alignment == "center":
            style = ParagraphStyle("Centered", parent=style, alignment=1)
        elif para.alignment == "right":
            style = ParagraphStyle("Right", parent=style, alignment=2)
        elif para.alignment == "justify":
            style = ParagraphStyle("Justify", parent=style, alignment=4)

        return [RLParagraph(markup, style)]

    def _image(self, image: Image) -> list:
        width = image.width_inches or get_image_dimensions_from_bytes(image.image_data)
        # Cap to usable page width (~6 inches for A4 with 2.54 cm margins)
        width = min(width, 6.0)

        flowables: list = []
        rl_img = RLImage(BytesIO(image.image_data), width=width * inch)
        # Let ReportLab compute the proportional height
        rl_img.hAlign = "CENTER"
        flowables.append(rl_img)

        if image.caption:
            flowables.extend(self._caption(Caption(text=image.caption)))

        return flowables

    def _caption(self, caption: Caption) -> list:
        style = self.styles["Caption"]
        return [RLParagraph(xml_escape(caption.text), style)]

    def _table(self, table: Table) -> list:
        if not table.rows:
            return []

        # Build data grid (list of lists of cell content).
        data: list[list] = []
        header_rows: list[int] = []
        span_cmds: list = []

        for row_idx, row_cells in enumerate(table.rows):
            row_data: list = []
            col_cursor = 0
            row_has_header = False

            for cell in row_cells:
                if col_cursor >= table.max_cols:
                    break

                # Build cell content
                cell_parts: list = []
                if cell.text:
                    cell_style = ParagraphStyle(
                        "CellText",
                        parent=self.styles["Normal"],
                        fontSize=9,
                        leading=11,
                        fontName=(
                            "Helvetica-Bold" if cell.is_header else "Helvetica"
                        ),
                    )
                    cell_parts.append(
                        RLParagraph(xml_escape(cell.text), cell_style)
                    )

                for img in cell.images:
                    w = img.width_inches or get_image_dimensions_from_bytes(
                        img.image_data
                    )
                    w = min(w, 2.0)
                    cell_parts.append(
                        RLImage(BytesIO(img.image_data), width=w * inch)
                    )

                # Use the list directly if multiple items, else a single item
                content = cell_parts if len(cell_parts) != 1 else cell_parts[0]
                if not cell_parts:
                    content = ""

                row_data.append(content)

                # Handle colspan: fill merged columns with empty strings
                if cell.colspan > 1:
                    end_col = min(col_cursor + cell.colspan - 1, table.max_cols - 1)
                    span_cmds.append(
                        ("SPAN", (col_cursor, row_idx), (end_col, row_idx))
                    )
                    for _ in range(cell.colspan - 1):
                        row_data.append("")

                if cell.is_header:
                    row_has_header = True

                col_cursor += cell.colspan

            # Pad row to max_cols if needed
            while len(row_data) < table.max_cols:
                row_data.append("")

            data.append(row_data)
            if row_has_header:
                header_rows.append(row_idx)

        rl_table = RLTable(data, repeatRows=1 if header_rows else 0)

        # Table styling
        style_cmds: list = [
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]

        for hr in header_rows:
            style_cmds.append(
                ("BACKGROUND", (0, hr), (-1, hr), colors.Color(0.9, 0.9, 0.9))
            )

        style_cmds.extend(span_cmds)
        rl_table.setStyle(TableStyle(style_cmds))
        rl_table.hAlign = "CENTER"

        return [rl_table, Spacer(1, 6)]

    def _code_block(self, code: CodeBlock) -> list:
        style = self.styles["Code"]
        return [Preformatted(code.text, style), Spacer(1, 4)]

    def _list_item(self, item: ListItem) -> list:
        prefix = f"{item.index}. " if item.ordered else "\u2022 "
        text = xml_escape(prefix + item.text)
        style = self.styles["ListItem"]
        return [RLParagraph(text, style)]

    def _blockquote(self, bq: Blockquote) -> list:
        style = self.styles["Blockquote"]
        return [RLParagraph(xml_escape(bq.text), style)]

    def _horizontal_rule(self) -> list:
        return [
            Spacer(1, 6),
            HRFlowable(
                width="80%",
                thickness=1,
                color=colors.Color(0.7, 0.7, 0.7),
                spaceBefore=4,
                spaceAfter=4,
            ),
            Spacer(1, 6),
        ]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _runs_to_markup(runs: list[Run | InlineImage]) -> str:
        """Convert a list of :class:`Run` / :class:`InlineImage` items into
        ReportLab-compatible XML markup for a :class:`Paragraph`."""
        parts: list[str] = []
        for item in runs:
            if isinstance(item, InlineImage):
                # ReportLab Paragraph supports <img> tags
                width = item.width_inches or 0.5
                width = min(width, 2.0)
                # We cannot embed raw bytes in markup; skip inline images
                # in PDF paragraphs (they are rare). A placeholder is emitted.
                parts.append(f"[image {width:.1f}in]")
                continue

            text = xml_escape(item.text)

            if item.code:
                text = f'<font face="Courier" size="9">{text}</font>'
            if item.bold:
                text = f"<b>{text}</b>"
            if item.italic:
                text = f"<i>{text}</i>"
            if item.superscript:
                text = f"<super>{text}</super>"
            if item.subscript:
                text = f"<sub>{text}</sub>"
            if item.link:
                text = f'<a href="{xml_escape(item.link)}" color="blue">{text}</a>'

            parts.append(text)

        return "".join(parts)
