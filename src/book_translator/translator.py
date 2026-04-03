"""Thread-safe parallel translation engine backed by Google Translate."""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy

from deep_translator import GoogleTranslator

from .cache import TranslationCache
from .models import (
    Blockquote,
    Book,
    Caption,
    Chapter,
    CodeBlock,
    Heading,
    ListItem,
    Paragraph,
    Run,
    Table,
    TableCell,
)
from .utils import chunk_text, should_translate

logger = logging.getLogger(__name__)

# Matches strings that consist only of digits, punctuation, symbols, and whitespace.
_NON_TRANSLATABLE_RE = re.compile(r"^[\d\s\W]+$", re.UNICODE)


class TranslationEngine:
    """Parallel translation engine using Google Translate.

    Each worker thread gets its own ``GoogleTranslator`` instance (via
    ``threading.local``) so the engine is fully thread-safe.
    """

    def __init__(
        self,
        source_lang: str = "en",
        target_lang: str = "zh-TW",
        cache: TranslationCache | None = None,
        retries: int = 3,
        workers: int = 8,
    ) -> None:
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.cache = cache or TranslationCache()
        self.retries = retries
        self.workers = workers

        self._local = threading.local()
        self._api_call_count = 0
        self._api_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Per-thread translator
    # ------------------------------------------------------------------

    def _get_translator(self) -> GoogleTranslator:
        """Return (or create) a per-thread ``GoogleTranslator`` instance."""
        translator = getattr(self._local, "translator", None)
        if translator is None:
            translator = GoogleTranslator(
                source=self.source_lang, target=self.target_lang
            )
            self._local.translator = translator
        return translator

    def _reset_translator(self) -> None:
        """Discard the current thread's translator so the next call creates a fresh one."""
        self._local.translator = None

    # ------------------------------------------------------------------
    # Core translation
    # ------------------------------------------------------------------

    def translate(self, text: str) -> str:
        """Translate a single string, respecting the cache and retry logic.

        * Leading/trailing whitespace is preserved.
        * Strings that contain only numbers, punctuation, or symbols are returned as-is.
        * Strings of length <= 2 that are not purely alphabetic are returned as-is.
        * Long texts (> 4500 chars) are chunked at sentence boundaries before
          being sent to the API.
        """
        if not text:
            return text

        # Preserve surrounding whitespace.
        leading = text[: len(text) - len(text.lstrip())]
        trailing = text[len(text.rstrip()) :]
        stripped = text.strip()

        if not stripped:
            return text

        # Skip non-translatable content.
        if _NON_TRANSLATABLE_RE.match(stripped):
            return text
        if len(stripped) <= 2 and not stripped.isalpha():
            return text

        # Cache lookup.
        cached = self.cache.get(self.source_lang, self.target_lang, stripped)
        if cached is not None:
            return f"{leading}{cached}{trailing}"

        # Handle long text by chunking.
        if len(stripped) > 4500:
            chunks = chunk_text(stripped, max_length=4500)
            translated_chunks = [self._translate_with_retry(c) for c in chunks]
            result = "".join(translated_chunks)
        else:
            result = self._translate_with_retry(stripped)

        self.cache.put(self.source_lang, self.target_lang, stripped, result)
        return f"{leading}{result}{trailing}"

    def _translate_with_retry(self, text: str) -> str:
        """Call Google Translate with exponential back-off and retry."""
        last_exc: Exception | None = None
        for attempt in range(self.retries):
            try:
                translator = self._get_translator()
                result = translator.translate(text)
                with self._api_lock:
                    self._api_call_count += 1
                return result
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Translation attempt %d/%d failed: %s",
                    attempt + 1,
                    self.retries,
                    exc,
                )
                self._reset_translator()
                if attempt < self.retries - 1:
                    time.sleep(2 ** attempt)

        logger.error("Translation failed after %d retries, returning original text", self.retries)
        raise last_exc  # type: ignore[misc]

    # ------------------------------------------------------------------
    # Element-level translation helpers
    # ------------------------------------------------------------------

    def _translate_run(self, run: Run) -> Run:
        """Return a new ``Run`` with translated text (code runs are skipped)."""
        if run.code or not should_translate(run.text):
            return deepcopy(run)
        return Run(
            text=self.translate(run.text),
            bold=run.bold,
            italic=run.italic,
            code=run.code,
            superscript=run.superscript,
            subscript=run.subscript,
            link=run.link,
        )

    def _translate_paragraph(self, para: Paragraph) -> Paragraph:
        new_runs = []
        for item in para.runs:
            if isinstance(item, Run):
                new_runs.append(self._translate_run(item))
            else:
                # InlineImage or other non-text element -- keep as-is.
                new_runs.append(deepcopy(item))
        return Paragraph(runs=new_runs, alignment=para.alignment, indent=para.indent)

    def _translate_table(self, table: Table) -> Table:
        new_rows: list[list[TableCell]] = []
        for row in table.rows:
            new_row: list[TableCell] = []
            for cell in row:
                if should_translate(cell.text):
                    translated_text = self.translate(cell.text)
                else:
                    translated_text = cell.text
                new_row.append(
                    TableCell(
                        text=translated_text,
                        colspan=cell.colspan,
                        is_header=cell.is_header,
                        images=deepcopy(cell.images),
                    )
                )
            new_rows.append(new_row)
        return Table(rows=new_rows, max_cols=table.max_cols)

    def _translate_element(self, element: object) -> object:
        """Translate a single chapter element, returning a new instance."""
        if isinstance(element, CodeBlock):
            return deepcopy(element)

        if isinstance(element, Paragraph):
            return self._translate_paragraph(element)

        if isinstance(element, Heading):
            text = self.translate(element.text) if should_translate(element.text) else element.text
            return Heading(text=text, level=element.level)

        if isinstance(element, Caption):
            text = self.translate(element.text) if should_translate(element.text) else element.text
            return Caption(text=text)

        if isinstance(element, ListItem):
            text = self.translate(element.text) if should_translate(element.text) else element.text
            return ListItem(text=text, ordered=element.ordered, index=element.index)

        if isinstance(element, Blockquote):
            text = self.translate(element.text) if should_translate(element.text) else element.text
            return Blockquote(text=text)

        if isinstance(element, Table):
            return self._translate_table(element)

        # Unknown element types (Image, HorizontalRule, etc.) -- pass through.
        return deepcopy(element)

    # ------------------------------------------------------------------
    # Chapter / Book translation
    # ------------------------------------------------------------------

    def translate_chapter(self, chapter: Chapter) -> Chapter:
        """Translate every translatable element in a chapter.

        Returns a **new** ``Chapter``; the original is not modified.
        """
        translated_elements = [self._translate_element(el) for el in chapter.elements]
        return Chapter(elements=translated_elements, source_file=chapter.source_file)

    def translate_book_parallel(self, book: Book) -> Book:
        """Translate all chapters in parallel using a thread pool.

        Chapter ordering is preserved regardless of completion order.
        Returns a **new** ``Book``; the original is not modified.
        """
        translated_chapters: list[Chapter | None] = [None] * len(book.chapters)

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            future_to_index = {
                pool.submit(self.translate_chapter, ch): idx
                for idx, ch in enumerate(book.chapters)
            }
            for future in as_completed(future_to_index):
                idx = future_to_index[future]
                translated_chapters[idx] = future.result()

        logger.info(
            "Translated %d chapters (%d API calls, cache %s)",
            len(book.chapters),
            self._api_call_count,
            self.cache.stats,
        )

        return Book(
            chapters=[ch for ch in translated_chapters if ch is not None],
            metadata=deepcopy(book.metadata),
        )
