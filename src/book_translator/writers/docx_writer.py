"""Convert the book IR to a DOCX file using python-docx."""

from __future__ import annotations

from io import BytesIO

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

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


class DocxWriter:
    """Render a :class:`Book` as a ``.docx`` document."""

    def __init__(self, cjk_font: str = "新細明體") -> None:
        self.cjk_font = cjk_font

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def write(self, book: Book, output_path: str) -> None:
        """Write *book* to *output_path* as a DOCX file."""
        doc = Document()
        self._setup_styles(doc)

        for chapter in book.chapters:
            for element in chapter.elements:
                self._add_element(doc, element)

        doc.save(output_path)

    # ------------------------------------------------------------------
    # Document-level setup
    # ------------------------------------------------------------------

    def _setup_styles(self, doc: Document) -> None:
        """Configure base styles and page layout."""
        # -- Page margins: 2.54 cm on every side --
        for section in doc.sections:
            section.top_margin = Cm(2.54)
            section.bottom_margin = Cm(2.54)
            section.left_margin = Cm(2.54)
            section.right_margin = Cm(2.54)

        # -- Normal style --
        style = doc.styles["Normal"]
        font = style.font
        font.name = "Times New Roman"
        font.size = Pt(11)

        # East-Asian font via the underlying XML element
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.insert(0, rfonts)
        rfonts.set(qn("w:eastAsia"), self.cjk_font)

        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.space_before = Pt(0)

    # ------------------------------------------------------------------
    # Element dispatch
    # ------------------------------------------------------------------

    def _add_element(self, doc: Document, element) -> None:
        """Add a single IR element to *doc*."""
        if isinstance(element, Heading):
            self._add_heading(doc, element)
        elif isinstance(element, Paragraph):
            self._add_paragraph(doc, element)
        elif isinstance(element, Image):
            self._add_image(doc, element)
        elif isinstance(element, Caption):
            self._add_caption(doc, element)
        elif isinstance(element, Table):
            self._add_table(doc, element)
        elif isinstance(element, CodeBlock):
            self._add_code_block(doc, element)
        elif isinstance(element, ListItem):
            self._add_list_item(doc, element)
        elif isinstance(element, Blockquote):
            self._add_blockquote(doc, element)
        elif isinstance(element, HorizontalRule):
            self._add_horizontal_rule(doc, element)

    # ------------------------------------------------------------------
    # Individual element renderers
    # ------------------------------------------------------------------

    def _add_heading(self, doc: Document, heading: Heading) -> None:
        level = min(max(heading.level, 1), 9)
        doc.add_heading(heading.text, level=level)

    def _add_paragraph(self, doc: Document, para: Paragraph) -> None:
        p = doc.add_paragraph()
        self._apply_alignment(p, para.alignment)

        if para.indent:
            p.paragraph_format.left_indent = Cm(1.27)

        for run_item in para.runs:
            if isinstance(run_item, InlineImage):
                self._add_inline_image(p, run_item)
            elif isinstance(run_item, Run):
                self._add_run(p, run_item)

    def _add_run(self, paragraph, run: Run) -> None:
        """Append a formatted :class:`Run` to *paragraph*."""
        r = paragraph.add_run(run.text)

        if run.bold:
            r.bold = True
        if run.italic:
            r.italic = True
        if run.code:
            r.font.name = "Courier New"
            r.font.size = Pt(9)
            r.font.color.rgb = RGBColor(0x40, 0x40, 0x40)
        if run.superscript:
            r.font.superscript = True
        if run.subscript:
            r.font.subscript = True
        if run.link:
            # python-docx does not have a direct hyperlink API on runs.
            # We approximate by colouring the text blue and underlining it.
            r.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
            r.font.underline = True

    def _add_inline_image(self, paragraph, img: InlineImage) -> None:
        """Insert a small image inline within a paragraph."""
        width = img.width_inches or get_image_dimensions_from_bytes(img.image_data)
        # Inline images are usually small; cap at 2 inches.
        width = min(width, 2.0)
        r = paragraph.add_run()
        r.add_picture(BytesIO(img.image_data), width=Inches(width))

    def _add_image(self, doc: Document, image: Image) -> None:
        """Add a standalone, centred image."""
        width = image.width_inches or get_image_dimensions_from_bytes(image.image_data)
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run()
        r.add_picture(BytesIO(image.image_data), width=Inches(width))

        if image.caption:
            self._add_caption(doc, Caption(text=image.caption))

    def _add_caption(self, doc: Document, caption: Caption) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(caption.text)
        r.italic = True
        r.font.size = Pt(9)

    def _add_table(self, doc: Document, table: Table) -> None:
        if not table.rows:
            return

        num_rows = len(table.rows)
        num_cols = table.max_cols

        tbl = doc.add_table(rows=num_rows, cols=num_cols)
        tbl.style = "Table Grid"
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

        for row_idx, row_cells in enumerate(table.rows):
            col_cursor = 0
            for cell in row_cells:
                if col_cursor >= num_cols:
                    break

                docx_cell = tbl.cell(row_idx, col_cursor)

                # Handle colspan by merging cells
                if cell.colspan > 1:
                    end_col = min(col_cursor + cell.colspan - 1, num_cols - 1)
                    merge_cell = tbl.cell(row_idx, end_col)
                    docx_cell.merge(merge_cell)

                # Write text content
                # Clear default empty paragraph first
                if docx_cell.paragraphs:
                    p = docx_cell.paragraphs[0]
                else:
                    p = docx_cell.add_paragraph()

                r = p.add_run(cell.text)
                if cell.is_header:
                    r.bold = True

                # Add any cell-level images
                for img in cell.images:
                    img_width = img.width_inches or get_image_dimensions_from_bytes(
                        img.image_data
                    )
                    # Cell images should be small
                    img_width = min(img_width, 2.5)
                    ip = docx_cell.add_paragraph()
                    ir = ip.add_run()
                    ir.add_picture(BytesIO(img.image_data), width=Inches(img_width))

                col_cursor += cell.colspan

    def _add_code_block(self, doc: Document, code: CodeBlock) -> None:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.63)
        r = p.add_run(code.text)
        r.font.name = "Courier New"
        r.font.size = Pt(8)
        r.font.color.rgb = RGBColor(0x33, 0x33, 0x33)

        # Light grey shading via XML
        ppr = p._element.get_or_add_pPr()
        shd = ppr.makeelement(
            qn("w:shd"),
            {
                qn("w:val"): "clear",
                qn("w:color"): "auto",
                qn("w:fill"): "F2F2F2",
            },
        )
        ppr.append(shd)

    def _add_list_item(self, doc: Document, item: ListItem) -> None:
        prefix = f"{item.index}. " if item.ordered else "\u2022 "
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(1.27)
        p.paragraph_format.first_line_indent = Cm(-0.63)
        p.add_run(prefix + item.text)

    def _add_blockquote(self, doc: Document, bq: Blockquote) -> None:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(1.27)
        r = p.add_run(bq.text)
        r.italic = True
        r.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    def _add_horizontal_rule(self, doc: Document, _hr: HorizontalRule) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run("\u2500" * 50)
        r.font.color.rgb = RGBColor(0xAA, 0xAA, 0xAA)
        r.font.size = Pt(8)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _apply_alignment(paragraph, alignment: str) -> None:
        mapping = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
            "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
        }
        paragraph.alignment = mapping.get(alignment, WD_ALIGN_PARAGRAPH.LEFT)
