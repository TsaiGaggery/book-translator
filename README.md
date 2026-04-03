# Book Translator

A CLI tool to translate EPUB and PDF books to any language while preserving images, tables, code blocks, and formatting.

## Features

- **EPUB support** -- reads and writes EPUB files, preserving internal structure and metadata.
- **PDF support** -- extracts text from PDF pages and rebuilds translated PDFs with matching layout.
- **DOCX output** -- optionally write translated content to Word documents for easy editing.
- **Image preservation** -- images are carried through untouched; no re-encoding or quality loss.
- **Table preservation** -- tables are detected, translated cell-by-cell, and reconstructed.
- **Code block detection** -- pre-formatted and code blocks are left untranslated by default.
- **Google Translate backend** -- powered by `deep-translator` for free, no-API-key translation.
- **Dry-run mode** -- preview detected elements without sending anything to the translator.
- **Configurable chunk size** -- control how much text is sent per translation request.

## Installation

```bash
# From source (editable install)
pip install -e .

# Or install dependencies only
pip install -r requirements.txt
```

## Quick Start

Translate an EPUB to Traditional Chinese and output as DOCX:

```bash
book-translator input.epub -o output.docx -t zh-TW
```

Translate a PDF to Japanese and output as PDF:

```bash
book-translator input.pdf -o output.pdf -t ja
```

Preview detected structure without translating:

```bash
book-translator input.epub --dry-run
```

## CLI Reference

| Flag | Long form | Description | Default |
|------|-----------|-------------|---------|
| positional | | Input file path (EPUB or PDF) | *required* |
| `-o` | `--output` | Output file path (.epub, .pdf, or .docx) | `<input>_translated.<ext>` |
| `-t` | `--target-lang` | Target language code (e.g. `zh-TW`, `ja`, `fr`, `de`) | `en` |
| `-s` | `--source-lang` | Source language code; `auto` for auto-detect | `auto` |
| | `--dry-run` | Parse and display structure without translating | `false` |
| | `--chunk-size` | Max characters per translation request | `4500` |
| | `--skip-code` | Skip code/pre blocks (on by default) | `true` |
| | `--no-skip-code` | Translate code blocks too | `false` |
| `-v` | `--verbose` | Enable verbose logging | `false` |
| `-V` | `--version` | Show version and exit | |

## Supported Elements

| Element | EPUB | PDF |
|---------|------|-----|
| Paragraphs | Yes | Yes |
| Headings | Yes | Yes (heuristic) |
| Bold / Italic / Underline | Yes | Partial |
| Bulleted and numbered lists | Yes | Yes (heuristic) |
| Tables | Yes | Partial |
| Images | Yes (preserved) | Yes (preserved) |
| Code blocks | Yes (skipped) | Yes (skipped) |
| Footnotes | Yes | No |
| Table of contents | Yes (rebuilt) | No |

## How It Works

Book Translator uses a three-phase pipeline:

1. **Read** -- The input file is parsed into a unified intermediate representation (IR). EPUB files are unpacked and each XHTML document is walked with BeautifulSoup. PDF files are processed page-by-page with PyMuPDF, extracting text blocks, images, and table regions.

2. **Translate** -- Translatable text nodes in the IR are batched into chunks (respecting the `--chunk-size` limit) and sent to Google Translate via `deep-translator`. Code blocks, image references, and markup tags are excluded from translation. A short delay is inserted between requests to stay within rate limits.

3. **Write** -- The translated IR is serialized back to the chosen output format. EPUB output re-packs the modified XHTML into a valid EPUB archive. PDF output uses ReportLab to render pages with translated text overlaid at the original coordinates. DOCX output builds a Word document with `python-docx`, mapping headings, paragraphs, tables, and images to native Word elements.

## Limitations

- **Google Translate rate limits** -- Free translation through Google Translate is subject to throttling. For large books, expect the process to take a while. If you hit rate limits the tool will retry with exponential backoff, but very large volumes may require breaking the work into sessions.
- **PDF fidelity** -- PDF is a presentation format, not a semantic one. Extracted text may lose some ordering, and the rebuilt PDF will not be a pixel-perfect replica of the original. Fonts, exact spacing, and complex multi-column layouts may differ.
- **Right-to-left and CJK layout** -- Basic support is included, but complex bidirectional or vertical text layouts may not render perfectly in PDF output.
- **Scanned / image-only PDFs** -- The tool does not perform OCR. If a PDF contains only scanned images with no embedded text, there is nothing to translate.
- **DRM-protected files** -- DRM-encrypted EPUB or PDF files cannot be processed.
- **Translation quality** -- Output quality depends entirely on Google Translate. Technical, literary, or domain-specific texts may need manual post-editing.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
