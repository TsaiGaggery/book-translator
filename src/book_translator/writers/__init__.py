from .docx_writer import DocxWriter
from .pdf_writer import PdfWriter

def get_writer(output_format: str):
    writers = {"docx": DocxWriter, "pdf": PdfWriter}
    if output_format not in writers:
        raise ValueError(f"Unsupported output format: {output_format}. Supported: {list(writers.keys())}")
    return writers[output_format]()
