from __future__ import annotations

import argparse
import json
from pathlib import Path

from paper_structured import convert_with_profile, serialize_outputs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Batch convert PDFs into structured JSON and Markdown."
    )
    parser.add_argument(
        "--pdf_dir",
        type=Path,
        required=True,
        help="Directory containing PDF files.",
    )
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
    if not args.pdf_dir.exists():
        raise FileNotFoundError(f"PDF directory not found: {args.pdf_dir}")
    args.out.mkdir(parents=True, exist_ok=True)

    failures = []
    for pdf_path in sorted(args.pdf_dir.glob("*.pdf")):
        try:
            doc, structured, _profile = convert_with_profile(
                pdf_path=pdf_path, profiles_path=args.profiles
            )
            out_stem = args.out / pdf_path.stem
            serialize_outputs(doc=doc, structured=structured, out_stem=out_stem)
        except Exception as exc:  # noqa: BLE001 - batch processing continues
            failures.append({"file": str(pdf_path), "error": str(exc)})

    if failures:
        fail_path = args.out / "failed.jsonl"
        with fail_path.open("w", encoding="utf-8") as fp:
            for item in failures:
                fp.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(f"Failures: {len(failures)} (details in {fail_path})")
    else:
        print("Batch conversion finished with no failures.")


if __name__ == "__main__":
    main()
