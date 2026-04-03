from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    superscript: bool = False
    subscript: bool = False
    link: str | None = None


@dataclass
class InlineImage:
    image_data: bytes
    fmt: str
    width_inches: float | None = None


@dataclass
class Paragraph:
    runs: list[Run | InlineImage]
    alignment: str = "left"
    indent: bool = False


@dataclass
class Heading:
    text: str
    level: int


@dataclass
class CodeBlock:
    text: str


@dataclass
class ListItem:
    text: str
    ordered: bool = False
    index: int = 0


@dataclass
class Image:
    image_data: bytes
    fmt: str
    width_inches: float | None = None
    caption: str | None = None


@dataclass
class Caption:
    text: str


@dataclass
class TableCell:
    text: str
    colspan: int = 1
    is_header: bool = False
    images: list[Image] = field(default_factory=list)


@dataclass
class Table:
    rows: list[list[TableCell]]
    max_cols: int


@dataclass
class Blockquote:
    text: str


@dataclass
class HorizontalRule:
    pass


@dataclass
class Chapter:
    elements: list
    source_file: str | None = None


@dataclass
class Book:
    chapters: list[Chapter]
    metadata: dict = field(default_factory=dict)
