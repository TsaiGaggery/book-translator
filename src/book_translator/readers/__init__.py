from .epub_reader import EpubReader
from .pdf_reader import PdfReader

def get_reader(input_format: str):
    readers = {"epub": EpubReader, "pdf": PdfReader}
    if input_format not in readers:
        raise ValueError(f"Unsupported input format: {input_format}. Supported: {list(readers.keys())}")
    return readers[input_format]()
