"""Persistent translation cache with thread-safe JSON file storage."""

from __future__ import annotations

import atexit
import json
import logging
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_DEFAULT_CACHE_DIR = Path.home() / ".cache" / "book-translator"
_DEFAULT_CACHE_FILE = _DEFAULT_CACHE_DIR / "cache.json"
_AUTO_SAVE_INTERVAL = 200


class TranslationCache:
    """Thread-safe translation cache with JSON file persistence.

    Entries are keyed by ``"{source_lang}:{target_lang}:{text}"`` and
    auto-saved to disk every *_AUTO_SAVE_INTERVAL* inserts.  An
    ``atexit`` hook guarantees unsaved entries are flushed on exit.
    """

    def __init__(self, cache_file: str | None = None) -> None:
        self._cache_file = Path(cache_file) if cache_file else _DEFAULT_CACHE_FILE
        self._lock = threading.Lock()
        self._data: dict[str, str] = {}
        self._hits = 0
        self._misses = 0
        self._inserts_since_save = 0

        self.load()
        atexit.register(self.save)

    # ------------------------------------------------------------------
    # Key helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _make_key(source_lang: str, target_lang: str, text: str) -> str:
        return f"{source_lang}:{target_lang}:{text}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get(self, source_lang: str, target_lang: str, text: str) -> str | None:
        """Return the cached translation, or *None* on a cache miss."""
        key = self._make_key(source_lang, target_lang, text)
        with self._lock:
            value = self._data.get(key)
            if value is not None:
                self._hits += 1
            else:
                self._misses += 1
            return value

    def put(
        self,
        source_lang: str,
        target_lang: str,
        text: str,
        translation: str,
    ) -> None:
        """Store a translation and auto-save every *_AUTO_SAVE_INTERVAL* inserts."""
        key = self._make_key(source_lang, target_lang, text)
        with self._lock:
            self._data[key] = translation
            self._inserts_since_save += 1
            if self._inserts_since_save >= _AUTO_SAVE_INTERVAL:
                self._save_unlocked()
                self._inserts_since_save = 0

    def save(self) -> None:
        """Flush the cache to disk as JSON."""
        with self._lock:
            self._save_unlocked()

    def load(self) -> None:
        """Load the cache from disk.  Missing or corrupt files are silently ignored."""
        with self._lock:
            if not self._cache_file.exists():
                return
            try:
                raw = self._cache_file.read_text(encoding="utf-8")
                self._data = json.loads(raw)
                logger.info(
                    "Loaded %d cached translations from %s",
                    len(self._data),
                    self._cache_file,
                )
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Could not load cache file %s: %s", self._cache_file, exc)
                self._data = {}

    def clear(self) -> None:
        """Empty the in-memory cache and delete the backing file."""
        with self._lock:
            self._data.clear()
            self._hits = 0
            self._misses = 0
            self._inserts_since_save = 0
            if self._cache_file.exists():
                try:
                    self._cache_file.unlink()
                    logger.info("Deleted cache file %s", self._cache_file)
                except OSError as exc:
                    logger.warning("Could not delete cache file %s: %s", self._cache_file, exc)

    @property
    def stats(self) -> dict:
        """Return cache performance statistics."""
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "total_entries": len(self._data),
            }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _save_unlocked(self) -> None:
        """Write the cache to disk.  Caller must already hold ``_lock``."""
        try:
            self._cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._cache_file)
            logger.debug(
                "Saved %d translations to %s", len(self._data), self._cache_file
            )
        except OSError as exc:
            logger.error("Failed to save cache to %s: %s", self._cache_file, exc)
