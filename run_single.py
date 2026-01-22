from __future__ import annotations

import argparse
from pathlib import Path

from paper_structured import convert_with_profile, serialize_outputs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a single PDF into structured JSON and Markdown."
    )
    parser.add_argument("--pdf", type=Path, required=True, help="Path to a PDF file.")
    parser.add_argument(
        "--profiles",
        type=Path,
        default=Path("config/profiles.yaml"),
        help="Path to profiles.yaml (default: config/profiles.yaml).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("scratch"),
        help="Output directory (default: scratch).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    pdf_path = args.pdf
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")
    args.out.mkdir(parents=True, exist_ok=True)

    doc, structured, profile = convert_with_profile(
        pdf_path=pdf_path, profiles_path=args.profiles
    )
    out_stem = args.out / pdf_path.stem
    serialize_outputs(doc=doc, structured=structured, out_stem=out_stem)

    print(f"Profile: {profile.profile_id}")
    print(f"Markdown: {out_stem.with_suffix('.md')}")
    print(f"JSON: {out_stem.with_suffix('.json')}")


if __name__ == "__main__":
    main()
