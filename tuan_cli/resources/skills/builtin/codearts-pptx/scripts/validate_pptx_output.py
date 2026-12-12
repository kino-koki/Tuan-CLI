"""Validate a generated PPTX file for structural correctness.

Ensures the file can be opened by PowerPoint without repair prompts.
Runs XML validation, relationship checks, and Content_Types verification.

Usage:
    python scripts/validate_pptx_output.py output.pptx [-v]
    python scripts/validate_pptx_output.py unpacked/ [-v]

Exit codes:
    0 — All validations passed
    1 — Validation failed (file may not open correctly)
"""

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "office"))

from unpack import unpack
from validators.pptx import PPTXSchemaValidator


def validate_pptx(path: str, verbose: bool = False) -> bool:
    p = Path(path)

    with tempfile.TemporaryDirectory() as tmp:
        unpacked_dir = Path(tmp) / "unpacked"

        if p.is_file() and p.suffix.lower() == ".pptx":
            success, msg = unpack(str(p), str(unpacked_dir))
            if not success:
                print(f"FAILED — Cannot unpack {p}: {msg}")
                return False
        elif p.is_dir():
            unpacked_dir = p
        else:
            print(f"FAILED — {p} is not a .pptx file or unpacked directory")
            return False

        validator = PPTXSchemaValidator(unpacked_dir, None, verbose=verbose)

        repairs = validator.repair()
        if repairs:
            print(f"Auto-repaired {repairs} issue(s)")

        success = validator.validate()

        if success:
            print("PASSED — All structural validations passed. File should open correctly.")
        else:
            print(
                "FAILED — Structural errors detected. "
                "The file may trigger PowerPoint repair prompts or fail to open."
            )

        return success


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Validate a PPTX file for structural correctness"
    )
    parser.add_argument("path", help="PPTX file or unpacked directory to validate")
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Verbose output"
    )
    args = parser.parse_args()

    ok = validate_pptx(args.path, args.verbose)
    sys.exit(0 if ok else 1)