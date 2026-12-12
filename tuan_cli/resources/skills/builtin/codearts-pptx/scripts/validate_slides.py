#!/usr/bin/env python3
"""Validate slide count for presentations.

Default: 5-10 slides recommended, maximum 20 slides allowed.
"""

import argparse
import sys
from pathlib import Path

DEFAULT_MIN = 5
DEFAULT_MAX = 10
HARD_LIMIT = 20


def count_slides(unpacked_dir: Path) -> int:
    slides_dir = unpacked_dir / "ppt" / "slides"
    if not slides_dir.exists():
        return 0
    slide_files = list(slides_dir.glob("slide*.xml"))
    return len(slide_files)


def validate_slide_count(slide_count: int, verbose: bool = False) -> bool:
    if verbose:
        print(f"Slide count: {slide_count}")
        print(f"Recommended range: {DEFAULT_MIN}-{DEFAULT_MAX} slides")
        print(f"Hard limit: {HARD_LIMIT} slides")

    if slide_count > HARD_LIMIT:
        print(f"ERROR: Slide count ({slide_count}) exceeds hard limit of {HARD_LIMIT}.")
        print(f"Please reduce slides to {HARD_LIMIT} or fewer.")
        return False

    if slide_count < DEFAULT_MIN:
        print(f"WARNING: Slide count ({slide_count}) is below recommended minimum of {DEFAULT_MIN}.")
        print(f"Consider adding more content to reach {DEFAULT_MIN}-{DEFAULT_MAX} slides.")
        return True

    if slide_count > DEFAULT_MAX:
        print(f"WARNING: Slide count ({slide_count}) exceeds recommended maximum of {DEFAULT_MAX}.")
        print(f"For better audience engagement, consider condensing to {DEFAULT_MAX} slides or fewer.")
        print(f"(Hard limit is {HARD_LIMIT} slides)")
        return True

    if verbose:
        print(f"Slide count is within recommended range ({DEFAULT_MIN}-{DEFAULT_MAX}).")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Validate slide count for presentations"
    )
    parser.add_argument(
        "unpacked_dir",
        help="Path to unpacked PPTX directory"
    )
    parser.add_argument(
        "--min",
        type=int,
        default=DEFAULT_MIN,
        help=f"Minimum recommended slides (default: {DEFAULT_MIN})"
    )
    parser.add_argument(
        "--max",
        type=int,
        default=DEFAULT_MAX,
        help=f"Maximum recommended slides (default: {DEFAULT_MAX})"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=HARD_LIMIT,
        help=f"Hard limit for slides (default: {HARD_LIMIT})"
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as errors"
    )
    args = parser.parse_args()

    unpacked_dir = Path(args.unpacked_dir)

    if not unpacked_dir.exists():
        print(f"Error: Directory not found: {unpacked_dir}", file=sys.stderr)
        sys.exit(1)

    slide_count = count_slides(unpacked_dir)

    if slide_count == 0:
        print(f"Warning: No slides found in {unpacked_dir}", file=sys.stderr)

    is_valid = validate_slide_count(slide_count, verbose=True)

    if args.strict and not is_valid:
        sys.exit(1)

    sys.exit(0 if is_valid else 1)


if __name__ == "__main__":
    main()