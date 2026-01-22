# %% [markdown]
# Compare PDF backends (PyPdfium vs Docling Parse v4).
#
# What this example does
# - Runs the same PDF through two PDF backends.
# - Exports plain text and structured JSON for each backend.
#
# How to run
# - From the repository root:
#     python docs/examples/pdf_backends.py --pdf path/to/input.pdf --out scratch
# - If `scratch/` does not exist, create it before running.
#
# Notes
# - `PdfFormatOption` is defined in `docling.document_converter`.
# - Use `export_to_dict()` + `json.dumps(...)` for JSON serialization.

# %%

from __future__ import annotations

import argparse
import json
from pathlib import Path

from docling.backend.abstract_backend import AbstractDocumentBackend
from docling.backend.docling_parse_v4_backend import DoclingParseV4DocumentBackend
from docling.backend.pypdfium2_backend import PyPdfiumDocumentBackend
from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter, PdfFormatOption


def convert_with_backend(
    *,
    pdf_path: Path,
    out_dir: Path,
    backend: type[AbstractDocumentBackend],
    suffix: str,
) -> None:
    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(backend=backend),
        }
    )
    doc = converter.convert(pdf_path).document

    out_txt = out_dir / f"{pdf_path.stem}_{suffix}.txt"
    out_json = out_dir / f"{pdf_path.stem}_{suffix}.json"

    out_txt.write_text(doc.export_to_text(), encoding="utf-8")
    out_json.write_text(
        json.dumps(doc.export_to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a PDF through multiple Docling PDF backends."
    )
    parser.add_argument(
        "--pdf",
        type=Path,
        required=True,
        help="Path to a local PDF file.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("scratch"),
        help="Output directory for text/JSON files (default: scratch).",
    )
    parser.add_argument(
        "--backend",
        choices=["pypdfium", "docling-parse", "both"],
        default="both",
        help="Which backend(s) to run (default: both).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    pdf_path = args.pdf
    out_dir = args.out
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.backend in {"pypdfium", "both"}:
        convert_with_backend(
            pdf_path=pdf_path,
            out_dir=out_dir,
            backend=PyPdfiumDocumentBackend,
            suffix="pypdfium",
        )

    if args.backend in {"docling-parse", "both"}:
        convert_with_backend(
            pdf_path=pdf_path,
            out_dir=out_dir,
            backend=DoclingParseV4DocumentBackend,
            suffix="docling_parse",
        )


if __name__ == "__main__":
    main()
