"""PDF reader that converts PDF files into the book-translator intermediate representation.

Uses PyMuPDF (fitz) to extract text with font metadata, images, and tables.
"""

from __future__ import annotations

import logging
import statistics
from pathlib import Path

import fitz  # PyMuPDF

from ..models import (
    Book,
    Chapter,
    CodeBlock,
    Heading,
    Image,
    Paragraph,
    Run,
    Table,
    TableCell,
)

logger = logging.getLogger(__name__)

# Span flag bitmasks defined by PyMuPDF (font descriptor flags)
_BOLD_FLAG = 1 << 4       # bit 4: bold
_ITALIC_FLAG = 1 << 1     # bit 1: italic
_SUPERSCRIPT_FLAG = 1 << 0  # bit 0: superscripted


class PdfReader:
    """Read a PDF file and produce a ``Book`` in the intermediate representation."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def read(self, input_path: str) -> Book:
        """Open *input_path* and return a :class:`Book`.

        Raises ``RuntimeError`` if the file cannot be opened.
        """
        path = Path(input_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF file not found: {input_path}")

        try:
            doc = fitz.open(input_path)
        except Exception as exc:
            raise RuntimeError(
                f"Failed to open PDF '{input_path}': {exc}"
            ) from exc

        metadata = self._extract_metadata(doc)

        # Collect font sizes across the entire document to compute the median.
        all_font_sizes: list[float] = []
        for page_num in range(len(doc)):
            page = doc[page_num]
            all_font_sizes.extend(self._collect_font_sizes(page))

        median_size = (
            statistics.median(all_font_sizes) if all_font_sizes else 12.0
        )

        all_elements: list = []
        for page_num in range(len(doc)):
            page = doc[page_num]
            elements = self._process_page(page, doc, median_size)
            all_elements.extend(elements)

        doc.close()

        chapters = self._group_into_chapters(all_elements, input_path)
        return Book(chapters=chapters, metadata=metadata)

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_metadata(doc: fitz.Document) -> dict:
        meta: dict[str, str] = {}
        doc_meta = doc.metadata or {}
        if doc_meta.get("title"):
            meta["title"] = doc_meta["title"]
        if doc_meta.get("author"):
            meta["author"] = doc_meta["author"]
        if doc_meta.get("subject"):
            meta["subject"] = doc_meta["subject"]
        if doc_meta.get("keywords"):
            meta["keywords"] = doc_meta["keywords"]
        return meta

    # ------------------------------------------------------------------
    # Font-size survey (used to compute median for heading detection)
    # ------------------------------------------------------------------

    @staticmethod
    def _collect_font_sizes(page: fitz.Page) -> list[float]:
        sizes: list[float] = []
        try:
            blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
        except Exception:
            return sizes
        for block in blocks:
            if block.get("type") != 0:  # 0 = text block
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text", "").strip()
                    size = span.get("size", 0)
                    if text and size > 0:
                        sizes.append(size)
        return sizes

    # ------------------------------------------------------------------
    # Page processing
    # ------------------------------------------------------------------

    def _process_page(
        self,
        page: fitz.Page,
        doc: fitz.Document,
        median_size: float,
    ) -> list:
        """Return a list of IR elements extracted from *page*."""
        elements: list = []

        # --- 1. Table detection (if supported) ---------------------------
        table_rects: list[fitz.Rect] = []
        tables_ir = self._extract_tables(page, table_rects)

        # --- 2. Text blocks ----------------------------------------------
        try:
            text_data = page.get_text(
                "dict", flags=fitz.TEXT_PRESERVE_WHITESPACE
            )
        except Exception:
            text_data = {"blocks": []}

        blocks = text_data.get("blocks", [])

        for block in blocks:
            btype = block.get("type", -1)

            if btype == 1:
                # Image block embedded directly in the page content stream.
                img_bytes = block.get("image")
                if img_bytes:
                    ext = block.get("ext", "png")
                    width_pts = block.get("width", 0)
                    width_inches = width_pts / 72.0 if width_pts else None
                    elements.append(
                        Image(
                            image_data=img_bytes,
                            fmt=ext,
                            width_inches=width_inches,
                        )
                    )
                continue

            if btype != 0:
                continue

            # Text block -- check if it overlaps a detected table area.
            block_rect = fitz.Rect(block["bbox"])
            if self._rect_overlaps_any(block_rect, table_rects):
                continue  # Already captured by table extraction.

            # Accumulate consecutive code spans into CodeBlock elements, and
            # other spans into Paragraph / Heading elements.
            self._process_text_block(block, median_size, elements)

        # --- 3. Images via xref (covers images not in content stream) -----
        self._extract_xref_images(page, doc, elements)

        # --- 4. Append tables at positions relative to page order ---------
        # We simply append them; more sophisticated positional merging is out
        # of scope for the initial reader.
        elements.extend(tables_ir)

        return elements

    # ------------------------------------------------------------------
    # Text-block -> IR elements
    # ------------------------------------------------------------------

    def _process_text_block(
        self,
        block: dict,
        median_size: float,
        elements: list,
    ) -> None:
        """Convert a PyMuPDF text block into IR Heading / Paragraph / CodeBlock."""
        code_lines: list[str] = []

        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue

            # Determine whether the entire line is monospace (-> code).
            all_mono = all(
                self._is_monospace(s.get("font", "")) for s in spans
            )
            line_text = "".join(s.get("text", "") for s in spans)

            if not line_text.strip():
                # Blank line inside a code sequence keeps the block going.
                if code_lines:
                    code_lines.append("")
                continue

            if all_mono:
                code_lines.append(line_text.rstrip())
                continue

            # Flush any accumulated code lines before emitting non-code.
            if code_lines:
                elements.append(CodeBlock(text="\n".join(code_lines)))
                code_lines.clear()

            # Check for heading.
            first_span = spans[0]
            font_size = first_span.get("size", 0)
            flags = first_span.get("flags", 0)
            heading_level = self._is_heading(font_size, flags, median_size)

            if heading_level is not None:
                elements.append(Heading(text=line_text.strip(), level=heading_level))
            else:
                runs = self._spans_to_runs(spans)
                if runs:
                    elements.append(Paragraph(runs=runs))

        # Flush trailing code block.
        if code_lines:
            elements.append(CodeBlock(text="\n".join(code_lines)))

    # ------------------------------------------------------------------
    # Span -> Run conversion
    # ------------------------------------------------------------------

    @staticmethod
    def _spans_to_runs(spans: list[dict]) -> list[Run]:
        runs: list[Run] = []
        for span in spans:
            text = span.get("text", "")
            if not text:
                continue
            flags = span.get("flags", 0)
            bold = bool(flags & _BOLD_FLAG)
            italic = bool(flags & _ITALIC_FLAG)
            superscript = bool(flags & _SUPERSCRIPT_FLAG)
            runs.append(
                Run(
                    text=text,
                    bold=bold,
                    italic=italic,
                    superscript=superscript,
                )
            )
        return runs

    # ------------------------------------------------------------------
    # Heading detection
    # ------------------------------------------------------------------

    @staticmethod
    def _is_heading(font_size: float, flags: int, median_size: float) -> int | None:
        """Return heading level 1--3 if the span looks like a heading, else ``None``."""
        if median_size <= 0:
            return None
        ratio = font_size / median_size
        bold = bool(flags & _BOLD_FLAG)
        if ratio > 1.8:
            return 1
        if ratio > 1.4:
            return 2
        if ratio > 1.2 and bold:
            return 3
        return None

    # ------------------------------------------------------------------
    # Monospace detection
    # ------------------------------------------------------------------

    @staticmethod
    def _is_monospace(font_name: str) -> bool:
        mono_indicators = [
            "courier",
            "consolas",
            "mono",
            "menlo",
            "source code",
            "dejavu sans mono",
            "fira code",
            "inconsolata",
        ]
        name_lower = font_name.lower()
        return any(m in name_lower for m in mono_indicators)

    # ------------------------------------------------------------------
    # Image extraction via xref
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_xref_images(
        page: fitz.Page,
        doc: fitz.Document,
        elements: list,
    ) -> None:
        """Extract images referenced by the page (not inline image blocks)."""
        try:
            image_list = page.get_images(full=True)
        except Exception:
            return

        seen_xrefs: set[int] = set()
        for img_info in image_list:
            xref = img_info[0]
            if xref in seen_xrefs:
                continue
            seen_xrefs.add(xref)
            try:
                extracted = doc.extract_image(xref)
            except Exception:
                logger.debug("Could not extract image xref %s", xref)
                continue
            if not extracted or not extracted.get("image"):
                continue
            elements.append(
                Image(
                    image_data=extracted["image"],
                    fmt=extracted.get("ext", "png"),
                    width_inches=None,
                )
            )

    # ------------------------------------------------------------------
    # Table extraction
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_tables(
        page: fitz.Page,
        table_rects: list[fitz.Rect],
    ) -> list[Table]:
        """Try PyMuPDF's built-in table finder (>= 1.23).

        Populates *table_rects* with bounding boxes of detected tables so
        that text extraction can skip those regions.

        Returns a list of :class:`Table` IR elements.
        """
        tables_ir: list[Table] = []

        find_tables = getattr(page, "find_tables", None)
        if find_tables is None:
            # Older PyMuPDF without table support -- degrade gracefully.
            return tables_ir

        try:
            table_finder = find_tables()
        except Exception:
            logger.debug("find_tables() failed on page; skipping table detection")
            return tables_ir

        for table in table_finder.tables:
            try:
                bbox = fitz.Rect(table.bbox)
                table_rects.append(bbox)
            except Exception:
                pass

            try:
                extracted = table.extract()
            except Exception:
                continue

            if not extracted:
                continue

            rows_ir: list[list[TableCell]] = []
            max_cols = 0
            for row_idx, row in enumerate(extracted):
                cells_ir: list[TableCell] = []
                for cell_text in row:
                    cells_ir.append(
                        TableCell(
                            text=cell_text if cell_text else "",
                            is_header=(row_idx == 0),
                        )
                    )
                if cells_ir:
                    max_cols = max(max_cols, len(cells_ir))
                    rows_ir.append(cells_ir)

            if rows_ir:
                tables_ir.append(Table(rows=rows_ir, max_cols=max_cols))

        return tables_ir

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _rect_overlaps_any(rect: fitz.Rect, rects: list[fitz.Rect]) -> bool:
        """Return ``True`` if *rect* overlaps any rectangle in *rects*."""
        for other in rects:
            if rect.intersects(other):
                return True
        return False

    # ------------------------------------------------------------------
    # Chapter grouping
    # ------------------------------------------------------------------

    @staticmethod
    def _group_into_chapters(
        elements: list,
        source_file: str | None = None,
    ) -> list[Chapter]:
        """Split *elements* at level-1 or level-2 headings into chapters.

        If no suitable headings are found the entire element list is returned
        as a single chapter.
        """
        if not elements:
            return [Chapter(elements=[], source_file=source_file)]

        # Find indices of heading elements that start a new chapter.
        split_indices: list[int] = []
        for idx, el in enumerate(elements):
            if isinstance(el, Heading) and el.level in (1, 2):
                split_indices.append(idx)

        if not split_indices:
            return [Chapter(elements=elements, source_file=source_file)]

        chapters: list[Chapter] = []

        # Elements before the first chapter heading become a preamble chapter.
        if split_indices[0] > 0:
            chapters.append(
                Chapter(
                    elements=elements[: split_indices[0]],
                    source_file=source_file,
                )
            )

        for i, start in enumerate(split_indices):
            end = split_indices[i + 1] if i + 1 < len(split_indices) else len(elements)
            chapters.append(
                Chapter(elements=elements[start:end], source_file=source_file)
            )

        return chapters
