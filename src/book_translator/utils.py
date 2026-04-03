from __future__ import annotations

import re
from io import BytesIO

from PIL import Image


def is_code_like(tag_name: str, classes: list[str]) -> bool:
    """Return True if the element looks like a code/preformatted block."""
    if tag_name in ("code", "pre", "samp", "kbd"):
        return True
    code_keywords = ("code", "listing", "pre", "monospace", "syntax", "program")
    for cls in classes:
        if any(kw in cls.lower() for kw in code_keywords):
            return True
    return False


def should_translate(text: str, is_code: bool = False) -> bool:
    """Decide whether a piece of text is worth sending for translation."""
    if not text or text.isspace():
        return False
    if is_code:
        return False
    if len(text) > 5:
        alpha_count = sum(1 for ch in text if ch.isalpha())
        if alpha_count / len(text) < 0.30:
            return False
    return True


def get_image_dimensions_from_bytes(
    image_data: bytes, max_width: float = 6.0
) -> float:
    """Return image width in inches (capped at *max_width*). Returns 4.0 on error."""
    try:
        img = Image.open(BytesIO(image_data))
        dpi = img.info.get("dpi", (96, 96))[0] or 96
        width_inches = img.width / dpi
        return min(width_inches, max_width)
    except Exception:
        return 4.0


def get_image_dimensions_from_path(path: str, max_width: float = 6.0) -> float:
    """Return image width in inches (capped at *max_width*). Returns 4.0 on error."""
    try:
        img = Image.open(path)
        dpi = img.info.get("dpi", (96, 96))[0] or 96
        width_inches = img.width / dpi
        return min(width_inches, max_width)
    except Exception:
        return 4.0


def chunk_text(text: str, max_length: int = 4500) -> list[str]:
    """Split text into chunks at sentence boundaries, each up to *max_length* chars."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for sentence in sentences:
        added_len = len(sentence) + (1 if current else 0)
        if current and current_len + added_len > max_length:
            chunks.append(" ".join(current))
            current = [sentence]
            current_len = len(sentence)
        else:
            current.append(sentence)
            current_len += added_len

    if current:
        chunks.append(" ".join(current))

    return chunks
