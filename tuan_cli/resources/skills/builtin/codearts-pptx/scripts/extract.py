#!/usr/bin/env python3
"""Extract content from various file formats for PPT generation.

Supports: docx, pdf, xlsx, csv, md, txt, jpg, png (via OCR)
"""

import argparse
import sys
from pathlib import Path


def extract_docx(filepath):
    import docx
    doc = docx.Document(filepath)
    content = []
    for para in doc.paragraphs:
        if para.text.strip():
            content.append(para.text)
    return "\n".join(content)


def extract_pdf(filepath):
    import PyPDF2
    content = ""
    with open(filepath, "rb") as f:
        reader = PyPDF2.PdfReader(f)
        for page in reader.pages:
            content += page.extract_text() + "\n"
    return content.strip()


def extract_excel(filepath):
    import pandas as pd
    df = pd.read_excel(filepath)
    return df.to_markdown(index=False)


def extract_csv(filepath):
    import pandas as pd
    df = pd.read_csv(filepath)
    return df.to_markdown(index=False)


def extract_text(filepath):
    return filepath.read_text(encoding="utf-8")


def extract_image_ocr(filepath):
    from PIL import Image
    try:
        import pytesseract
        img = Image.open(filepath)
        return pytesseract.image_to_string(img)
    except ImportError:
        return f"OCR requires pytesseract. Install with: pip install pytesseract"
    except Exception as e:
        return f"OCR failed: {str(e)}"


def main():
    parser = argparse.ArgumentParser(description="Extract content from files")
    parser.add_argument("input_file", help="Input file path")
    parser.add_argument("--ocr", action="store_true", help="Enable OCR for images")
    args = parser.parse_args()

    filepath = Path(args.input_file)

    if not filepath.exists():
        print(f"Error: {filepath} not found", file=sys.stderr)
        sys.exit(1)

    ext = filepath.suffix.lower()

    if ext == ".docx":
        content = extract_docx(filepath)
    elif ext == ".pdf":
        content = extract_pdf(filepath)
    elif ext in (".xlsx", ".xls"):
        content = extract_excel(filepath)
    elif ext == ".csv":
        content = extract_csv(filepath)
    elif ext in (".md", ".txt"):
        content = extract_text(filepath)
    elif ext in (".jpg", ".jpeg", ".png"):
        if args.ocr:
            content = extract_image_ocr(filepath)
        else:
            print(f"Use --ocr flag to extract text from images", file=sys.stderr)
            sys.exit(1)
    else:
        print(f"Unsupported file type: {ext}", file=sys.stderr)
        sys.exit(1)

    print(content)


if __name__ == "__main__":
    main()