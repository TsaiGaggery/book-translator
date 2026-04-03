"""Main translation pipeline: read -> translate -> write."""


def run(config):
    """Main pipeline: read -> translate -> write."""
    from .readers import get_reader
    from .writers import get_writer
    from .translator import TranslationEngine
    from .cache import TranslationCache

    # 1. Setup cache
    cache = None if config.no_cache else TranslationCache(config.cache_file)
    if config.clear_cache and cache:
        cache.clear()

    # 2. Read input
    input_format = config.input_format
    print(f"Reading {config.input_path}...", flush=True)
    reader = get_reader(input_format)
    book = reader.read(config.input_path)
    total_elements = sum(len(ch.elements) for ch in book.chapters)
    print(f"  {len(book.chapters)} chapters, {total_elements} elements", flush=True)

    # 3. Translate (skip if dry_run)
    if not config.dry_run:
        engine = TranslationEngine(
            source_lang=config.source_lang,
            target_lang=config.target_lang,
            cache=cache,
            retries=config.retries,
            workers=config.workers,
        )
        print(
            f"Translating to {config.target_lang} with {config.workers} workers...",
            flush=True,
        )
        book = engine.translate_book_parallel(book)
        print(f"  {engine.api_call_count} API calls", flush=True)

    # 4. Write output
    output_format = config.output_format
    print(f"Writing {config.output_path}...", flush=True)
    writer = get_writer(output_format)
    writer.write(book, config.output_path)
    print(f"  Saved to {config.output_path}", flush=True)

    # 5. Save cache
    if cache:
        cache.save()
