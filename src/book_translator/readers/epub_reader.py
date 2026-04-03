"""EPUB reader -- parses .epub files into the Book / Chapter IR."""

from __future__ import annotations

import os
import tempfile
import warnings
import zipfile
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup, NavigableString, Tag, XMLParsedAsHTMLWarning

from book_translator.models import (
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
from book_translator.utils import get_image_dimensions_from_bytes, is_code_like

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

# Image extensions we recognise
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".tiff"}


class EpubReader:
    """Read an EPUB file and return a :class:`Book` IR."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def read(self, input_path: str) -> Book:
        """Extract *input_path* and convert every spine item to a Chapter."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            with zipfile.ZipFile(input_path, "r") as zf:
                zf.extractall(tmp_dir)

            opf_path = self._find_opf(tmp_dir)
            opf_dir = os.path.dirname(opf_path)

            spine_paths, metadata = self._parse_opf(opf_path, opf_dir)

            chapters: list[Chapter] = []
            for xhtml_path in spine_paths:
                if os.path.isfile(xhtml_path):
                    chapter = self._process_xhtml(xhtml_path, opf_dir)
                    chapters.append(chapter)

        return Book(chapters=chapters, metadata=metadata)

    # ------------------------------------------------------------------
    # OPF helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _find_opf(tmp_dir: str) -> str:
        """Locate the OPF file via META-INF/container.xml."""
        container_path = os.path.join(tmp_dir, "META-INF", "container.xml")
        if os.path.isfile(container_path):
            with open(container_path, "r", encoding="utf-8") as fh:
                soup = BeautifulSoup(fh, features="xml")
            rootfile = soup.find("rootfile")
            if rootfile and rootfile.get("full-path"):
                return os.path.join(tmp_dir, rootfile["full-path"])

        # Fallback: search for an .opf file
        for dirpath, _dirs, filenames in os.walk(tmp_dir):
            for fn in filenames:
                if fn.endswith(".opf"):
                    return os.path.join(dirpath, fn)

        raise FileNotFoundError("No OPF content file found in EPUB archive")

    @staticmethod
    def _parse_opf(opf_path: str, opf_dir: str) -> tuple[list[str], dict]:
        """Return (list_of_xhtml_paths_in_spine_order, metadata_dict)."""
        with open(opf_path, "r", encoding="utf-8") as fh:
            soup = BeautifulSoup(fh, features="xml")

        # Build manifest id -> href mapping
        manifest: dict[str, str] = {}
        manifest_tag = soup.find("manifest")
        if manifest_tag:
            for item in manifest_tag.find_all("item"):
                item_id = item.get("id", "")
                href = item.get("href", "")
                if item_id and href:
                    manifest[item_id] = href

        # Walk spine to get ordered list of content files
        spine_paths: list[str] = []
        spine_tag = soup.find("spine")
        if spine_tag:
            for itemref in spine_tag.find_all("itemref"):
                idref = itemref.get("idref", "")
                href = manifest.get(idref, "")
                if href:
                    full_path = os.path.normpath(
                        os.path.join(opf_dir, unquote(href))
                    )
                    spine_paths.append(full_path)

        # Extract common metadata
        metadata: dict[str, str] = {}
        meta_tag = soup.find("metadata")
        if meta_tag:
            for field_name in ("title", "creator", "language", "publisher", "date"):
                tag = meta_tag.find(
                    lambda t: t.name and t.name.endswith(field_name)
                )
                if tag and tag.string:
                    metadata[field_name] = tag.string.strip()

        return spine_paths, metadata

    # ------------------------------------------------------------------
    # XHTML -> Chapter
    # ------------------------------------------------------------------
    def _process_xhtml(self, xhtml_path: str, images_dir: str) -> Chapter:
        """Parse a single XHTML file and return a :class:`Chapter`."""
        with open(xhtml_path, "r", encoding="utf-8") as fh:
            soup = BeautifulSoup(fh, "lxml")

        # Use the directory of the XHTML file for resolving relative image paths
        xhtml_dir = os.path.dirname(xhtml_path)

        elements: list = []
        body = soup.find("body")
        if body:
            self._collect_elements(body, elements, xhtml_dir)
        else:
            # Some EPUBs wrap everything in <html> without a proper <body>
            self._collect_elements(soup, elements, xhtml_dir)

        source = os.path.basename(xhtml_path)
        return Chapter(elements=elements, source_file=source)

    # ------------------------------------------------------------------
    # Recursive DOM walkers
    # ------------------------------------------------------------------
    def _collect_elements(self, parent: Tag, elements: list, images_dir: str) -> None:
        """Iterate over direct children of *parent* and dispatch."""
        for child in parent.children:
            if isinstance(child, NavigableString):
                text = child.strip()
                if text:
                    elements.append(Paragraph(runs=[Run(text=text)]))
                continue
            if isinstance(child, Tag):
                self._collect_element(child, elements, images_dir)

    def _collect_element(self, el: Tag, elements: list, images_dir: str) -> None:  # noqa: C901
        """Convert a single HTML element into one or more IR nodes."""
        tag = el.name.lower() if el.name else ""

        # --- Headings ------------------------------------------------
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(tag[1])
            text = el.get_text(separator=" ", strip=True)
            if text:
                elements.append(Heading(text=text, level=level))
            return

        # --- Figures --------------------------------------------------
        if tag == "figure":
            self._collect_figure(el, elements, images_dir)
            return

        # --- Tables ---------------------------------------------------
        if tag == "table":
            self._collect_table(el, elements, images_dir)
            return

        # --- Standalone images (not inside figure) --------------------
        if tag == "img":
            result = self._resolve_image(el.get("src", ""), images_dir)
            if result:
                data, fmt = result
                width = get_image_dimensions_from_bytes(data)
                elements.append(Image(image_data=data, fmt=fmt, width_inches=width))
            return

        # --- Lists ----------------------------------------------------
        if tag in ("ul", "ol"):
            ordered = tag == "ol"
            for idx, li in enumerate(el.find_all("li", recursive=False), start=1):
                text = li.get_text(separator=" ", strip=True)
                if text:
                    elements.append(
                        ListItem(text=text, ordered=ordered, index=idx)
                    )
            return

        # --- Pre / code blocks ----------------------------------------
        if tag == "pre":
            # <pre> may wrap a <code> child
            code_child = el.find("code")
            text = code_child.get_text() if code_child else el.get_text()
            if text:
                elements.append(CodeBlock(text=text))
            return

        # --- Blockquote -----------------------------------------------
        if tag == "blockquote":
            text = el.get_text(separator=" ", strip=True)
            if text:
                elements.append(Blockquote(text=text))
            return

        # --- Horizontal rules -----------------------------------------
        if tag == "hr":
            elements.append(HorizontalRule())
            return

        # --- Nav (skip navigation blocks) -----------------------------
        if tag == "nav":
            return

        # --- Paragraphs / divs ----------------------------------------
        if tag in ("p", "div"):
            classes = [c for c in (el.get("class") or [])]
            if is_code_like(tag, classes):
                text = el.get_text()
                if text:
                    elements.append(CodeBlock(text=text))
                return

            runs: list[Run | InlineImage] = []
            self._collect_inline(el, runs, images_dir)
            if runs:
                # Detect simple alignment
                style = (el.get("style") or "").lower()
                alignment = "left"
                if "text-align" in style:
                    for align_val in ("center", "right", "justify"):
                        if align_val in style:
                            alignment = align_val
                            break
                align_attr = (el.get("align") or "").lower()
                if align_attr in ("center", "right", "justify"):
                    alignment = align_attr

                # Detect indent (margin-left or padding-left, or class)
                indent = False
                if "margin-left" in style or "padding-left" in style:
                    indent = True
                if any("indent" in c.lower() for c in classes):
                    indent = True

                elements.append(
                    Paragraph(runs=runs, alignment=alignment, indent=indent)
                )
            return

        # --- Section / article / aside — recurse into children --------
        if tag in ("section", "article", "aside", "header", "footer", "main", "span", "a"):
            self._collect_elements(el, elements, images_dir)
            return

        # --- Fallback: any other block-ish element — recurse ----------
        # This catches <div>-equivalents that didn't match above, custom tags, etc.
        if el.find(True):  # has child tags -> recurse
            self._collect_elements(el, elements, images_dir)
        else:
            text = el.get_text(separator=" ", strip=True)
            if text:
                elements.append(Paragraph(runs=[Run(text=text)]))

    # ------------------------------------------------------------------
    # Inline collector
    # ------------------------------------------------------------------
    def _collect_inline(self, el: Tag, runs: list, images_dir: str) -> None:  # noqa: C901
        """Walk the children of *el* collecting inline Runs and InlineImages."""
        for child in el.children:
            # --- Plain text -------------------------------------------
            if isinstance(child, NavigableString):
                text = str(child)
                if text and not text.isspace():
                    runs.append(Run(text=text))
                elif text and runs:
                    # Preserve a single space between inline elements
                    runs.append(Run(text=" "))
                continue

            if not isinstance(child, Tag):
                continue

            child_tag = child.name.lower() if child.name else ""

            # --- Line breaks ------------------------------------------
            if child_tag == "br":
                runs.append(Run(text="\n"))
                continue

            # --- Inline images ----------------------------------------
            if child_tag == "img":
                result = self._resolve_image(child.get("src", ""), images_dir)
                if result:
                    data, fmt = result
                    width = get_image_dimensions_from_bytes(data)
                    runs.append(
                        InlineImage(image_data=data, fmt=fmt, width_inches=width)
                    )
                continue

            # --- Bold --------------------------------------------------
            if child_tag in ("b", "strong"):
                self._collect_styled_inline(child, runs, images_dir, bold=True)
                continue

            # --- Italic ------------------------------------------------
            if child_tag in ("i", "em"):
                self._collect_styled_inline(child, runs, images_dir, italic=True)
                continue

            # --- Superscript -------------------------------------------
            if child_tag == "sup":
                self._collect_styled_inline(
                    child, runs, images_dir, superscript=True
                )
                continue

            # --- Subscript ---------------------------------------------
            if child_tag == "sub":
                self._collect_styled_inline(
                    child, runs, images_dir, subscript=True
                )
                continue

            # --- Inline code ------------------------------------------
            if child_tag in ("code", "samp", "kbd", "tt"):
                text = child.get_text()
                if text:
                    runs.append(Run(text=text, code=True))
                continue

            # --- Links ------------------------------------------------
            if child_tag == "a":
                href = child.get("href", "") or ""
                text = child.get_text()
                if text:
                    runs.append(Run(text=text, link=href or None))
                continue

            # --- Span and other inlines — recurse ---------------------
            if child_tag in ("span", "abbr", "cite", "dfn", "small", "mark", "u", "s", "del", "ins", "q"):
                self._collect_inline(child, runs, images_dir)
                continue

            # Fallback: just grab text
            text = child.get_text()
            if text:
                runs.append(Run(text=text))

    def _collect_styled_inline(
        self,
        el: Tag,
        runs: list,
        images_dir: str,
        *,
        bold: bool = False,
        italic: bool = False,
        superscript: bool = False,
        subscript: bool = False,
    ) -> None:
        """Collect children of a styled wrapper (b/i/sup/sub) and apply style flags."""
        for child in el.children:
            if isinstance(child, NavigableString):
                text = str(child)
                if text and not text.isspace():
                    runs.append(
                        Run(
                            text=text,
                            bold=bold,
                            italic=italic,
                            superscript=superscript,
                            subscript=subscript,
                        )
                    )
                elif text and runs:
                    runs.append(Run(text=" "))
                continue

            if not isinstance(child, Tag):
                continue

            child_tag = child.name.lower() if child.name else ""

            if child_tag == "img":
                result = self._resolve_image(child.get("src", ""), images_dir)
                if result:
                    data, fmt = result
                    width = get_image_dimensions_from_bytes(data)
                    runs.append(
                        InlineImage(image_data=data, fmt=fmt, width_inches=width)
                    )
                continue

            if child_tag in ("code", "samp", "kbd", "tt"):
                text = child.get_text()
                if text:
                    runs.append(
                        Run(
                            text=text,
                            bold=bold,
                            italic=italic,
                            code=True,
                            superscript=superscript,
                            subscript=subscript,
                        )
                    )
                continue

            if child_tag == "a":
                href = child.get("href", "") or ""
                text = child.get_text()
                if text:
                    runs.append(
                        Run(
                            text=text,
                            bold=bold,
                            italic=italic,
                            superscript=superscript,
                            subscript=subscript,
                            link=href or None,
                        )
                    )
                continue

            # Nested style: accumulate
            new_bold = bold or child_tag in ("b", "strong")
            new_italic = italic or child_tag in ("i", "em")
            new_sup = superscript or child_tag == "sup"
            new_sub = subscript or child_tag == "sub"
            self._collect_styled_inline(
                child,
                runs,
                images_dir,
                bold=new_bold,
                italic=new_italic,
                superscript=new_sup,
                subscript=new_sub,
            )

    # ------------------------------------------------------------------
    # Figures
    # ------------------------------------------------------------------
    def _collect_figure(self, el: Tag, elements: list, images_dir: str) -> None:
        """Extract an image and optional caption from a <figure> element."""
        img_tag = el.find("img")
        if img_tag:
            result = self._resolve_image(img_tag.get("src", ""), images_dir)
            if result:
                data, fmt = result
                width = get_image_dimensions_from_bytes(data)
                caption_tag = el.find("figcaption")
                caption_text = (
                    caption_tag.get_text(separator=" ", strip=True)
                    if caption_tag
                    else None
                )
                elements.append(
                    Image(
                        image_data=data,
                        fmt=fmt,
                        width_inches=width,
                        caption=caption_text,
                    )
                )
                if caption_text:
                    elements.append(Caption(text=caption_text))
                return

        # No <img> found -- perhaps the figure contains other content
        self._collect_elements(el, elements, images_dir)

    # ------------------------------------------------------------------
    # Tables
    # ------------------------------------------------------------------
    def _collect_table(self, el: Tag, elements: list, images_dir: str) -> None:
        """Convert an HTML <table> into a Table IR node."""
        rows: list[list[TableCell]] = []
        max_cols = 0

        for tr in el.find_all("tr"):
            cells: list[TableCell] = []
            for cell_tag in tr.find_all(["td", "th"]):
                is_header = cell_tag.name.lower() == "th"
                colspan = 1
                try:
                    colspan = int(cell_tag.get("colspan", 1))
                except (ValueError, TypeError):
                    pass

                text = cell_tag.get_text(separator=" ", strip=True)

                # Collect any images inside the cell
                cell_images: list[Image] = []
                for img_tag in cell_tag.find_all("img"):
                    result = self._resolve_image(
                        img_tag.get("src", ""), images_dir
                    )
                    if result:
                        data, fmt = result
                        width = get_image_dimensions_from_bytes(data)
                        cell_images.append(
                            Image(image_data=data, fmt=fmt, width_inches=width)
                        )

                cells.append(
                    TableCell(
                        text=text,
                        colspan=colspan,
                        is_header=is_header,
                        images=cell_images,
                    )
                )

            if cells:
                col_span_total = sum(c.colspan for c in cells)
                max_cols = max(max_cols, col_span_total)
                rows.append(cells)

        if rows:
            elements.append(Table(rows=rows, max_cols=max_cols))

    # ------------------------------------------------------------------
    # Image resolution
    # ------------------------------------------------------------------
    def _resolve_image(
        self, src: str, images_dir: str
    ) -> tuple[bytes, str] | None:
        """Resolve a (possibly relative) image *src* and return ``(bytes, format)``."""
        if not src:
            return None

        # Strip any fragment or query string
        clean_src = src.split("#")[0].split("?")[0]
        clean_src = unquote(clean_src)

        # Build candidate paths
        candidates: list[str] = []

        # 1. Relative to the XHTML file directory
        candidates.append(os.path.normpath(os.path.join(images_dir, clean_src)))

        # 2. Maybe the src is already an absolute-ish path inside the archive
        # (e.g. "OEBPS/Images/fig1.png" or "../Images/fig1.png")
        # Already covered by normpath join above for relative refs.

        for path in candidates:
            if os.path.isfile(path):
                ext = os.path.splitext(path)[1].lower()
                if ext not in _IMAGE_EXTENSIONS:
                    continue
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                    fmt = ext.lstrip(".")
                    if fmt == "jpg":
                        fmt = "jpeg"
                    return data, fmt
                except OSError:
                    continue

        return None
