"""Command-line interface for Book Translator."""

import argparse
import os
import sys
from pathlib import Path

from . import __version__

SUPPORTED_INPUT_FORMATS = {"epub", "pdf"}
SUPPORTED_OUTPUT_FORMATS = {"docx", "pdf"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="book-translator",
        description="Translate EPUB/PDF books to any language.",
    )
    parser.add_argument(
        "input",
        help="Input file path (.epub or .pdf)",
    )
    parser.add_argument(
        "--output", "-o",
        default=None,
        help="Output file path (default: auto-generated from input name + target lang)",
    )
    parser.add_argument(
        "--output-format", "-f",
        default=None,
        choices=sorted(SUPPORTED_OUTPUT_FORMATS),
        help='Output format: "docx" or "pdf" (default: infer from --output extension, or "docx")',
    )
    parser.add_argument(
        "--source-lang", "-s",
        default="auto",
        help='Source language (default: "auto")',
    )
    parser.add_argument(
        "--target-lang", "-t",
        default="zh-TW",
        help='Target language (default: "zh-TW")',
    )
    parser.add_argument(
        "--workers", "-w",
        type=int,
        default=8,
        help="Number of parallel workers (default: 8)",
    )
    parser.add_argument(
        "--cache-file",
        default=None,
        help="Path to cache file (default: auto)",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable translation cache",
    )
    parser.add_argument(
        "--clear-cache",
        action="store_true",
        help="Clear cache before starting",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Retries per API call (default: 3)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose output",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse the book only; do not translate or write output",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _resolve_config(args: argparse.Namespace) -> argparse.Namespace:
    """Validate inputs and fill in derived values."""
    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        sys.exit(f"Error: input file not found: {input_path}")

    input_ext = input_path.suffix.lstrip(".").lower()
    if input_ext not in SUPPORTED_INPUT_FORMATS:
        sys.exit(
            f"Error: unsupported input format '.{input_ext}'. "
            f"Supported: {sorted(SUPPORTED_INPUT_FORMATS)}"
        )

    # Derive output format
    if args.output_format:
        output_format = args.output_format
    elif args.output:
        ext = Path(args.output).suffix.lstrip(".").lower()
        if ext in SUPPORTED_OUTPUT_FORMATS:
            output_format = ext
        else:
            output_format = "docx"
    else:
        output_format = "docx"

    # Derive output path
    if args.output:
        output_path = Path(args.output).resolve()
    else:
        stem = input_path.stem
        output_path = input_path.parent / f"{stem}_{args.target_lang}.{output_format}"

    args.input_path = str(input_path)
    args.input_format = input_ext
    args.output_path = str(output_path)
    args.output_format = output_format
    return args


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    config = _resolve_config(args)

    if config.verbose:
        print(f"Input:  {config.input_path} ({config.input_format})")
        print(f"Output: {config.output_path} ({config.output_format})")
        print(f"Langs:  {config.source_lang} -> {config.target_lang}")

    try:
        from . import pipeline
        pipeline.run(config)
    except KeyboardInterrupt:
        print("\nTranslation interrupted by user.", file=sys.stderr)
        sys.exit(130)
