from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml
from docling.backend.docling_parse_v4_backend import DoclingParseV4DocumentBackend
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.utils.utils import create_file_hash
from docling_core.types.doc import (
    DocItemLabel,
    DoclingDocument,
    SectionHeaderItem,
    TableItem,
    TextItem,
)

DOI_PATTERN = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b", re.IGNORECASE)

SECTION_PATTERNS = {
    "abstract": [r"^abstract$"],
    "introduction": [r"^introduction$"],
    "methods": [
        r"^methods$",
        r"^materials and methods$",
        r"^materials & methods$",
        r"^methodology$",
        r"^experimental$",
    ],
    "results": [r"^results$"],
    "discussion": [r"^discussion$"],
    "conclusion": [r"^conclusion$|^conclusions$"],
    "results_discussion_merged": [
        r"^results and discussion$",
        r"^results & discussion$",
    ],
    "references": [r"^references$|^bibliography$"],
}


@dataclass(frozen=True)
class Profile:
    profile_id: str
    doi_prefixes: list[str]
    text_signatures: list[str]
    ocr_enabled: bool
    header_area: float
    footer_area: float
    imrad_strict_mode: bool


def load_profiles(path: Path) -> list[Profile]:
    if not path.exists():
        raise FileNotFoundError(f"profiles.yaml not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    profiles = []
    for raw in data.get("profiles", []):
        matchers = raw.get("matchers", {}) or {}
        pipeline = raw.get("pipeline", {}) or {}
        postprocess = raw.get("postprocess", {}) or {}
        backend = pipeline.get("backend", "DoclingParse")
        if backend != "DoclingParse":
            raise ValueError(
                f"Unsupported backend {backend} for profile {raw.get('id')}. "
                "Only DoclingParse is allowed."
            )
        profiles.append(
            Profile(
                profile_id=raw.get("id", "unknown"),
                doi_prefixes=matchers.get("doi_prefixes", []) or [],
                text_signatures=matchers.get("text_signatures", []) or [],
                ocr_enabled=bool(pipeline.get("ocr_enabled", True)),
                header_area=float(postprocess.get("header_area", 0.05)),
                footer_area=float(postprocess.get("footer_area", 0.05)),
                imrad_strict_mode=bool(postprocess.get("imrad_strict_mode", False)),
            )
        )
    if not any(p.profile_id == "unknown_fallback" for p in profiles):
        raise ValueError("profiles.yaml must include an unknown_fallback profile.")
    return profiles


def extract_doi(text: str) -> Optional[str]:
    match = DOI_PATTERN.search(text)
    return match.group(0) if match else None


def select_profile(
    *,
    profiles: list[Profile],
    doi: Optional[str],
    text: str,
) -> Profile:
    doi_prefix = doi.split("/", 1)[0] if doi else None
    if doi_prefix:
        for profile in profiles:
            if doi_prefix in profile.doi_prefixes:
                return profile
    lowered = text.lower()
    for profile in profiles:
        if any(signature.lower() in lowered for signature in profile.text_signatures):
            return profile
    return next(p for p in profiles if p.profile_id == "unknown_fallback")


def build_converter(profile: Profile) -> DocumentConverter:
    pipeline_options = PdfPipelineOptions(do_ocr=profile.ocr_enabled)
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(
                backend=DoclingParseV4DocumentBackend,
                pipeline_options=pipeline_options,
            )
        }
    )


def normalize_heading(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip().lower())
    return re.sub(r"[^a-z0-9& ]+", "", cleaned)


def match_section(heading: str, strict: bool) -> Optional[str]:
    normalized = normalize_heading(heading)
    for key, patterns in SECTION_PATTERNS.items():
        for pattern in patterns:
            if strict:
                if re.match(pattern, normalized):
                    return key
            else:
                if re.search(pattern.replace("^", "").replace("$", ""), normalized):
                    return key
    return None


def item_bbox(item: Any) -> Optional[list[float]]:
    bbox = None
    if hasattr(item, "bbox"):
        bbox = getattr(item, "bbox")
    elif hasattr(item, "prov") and getattr(item, "prov"):
        prov = getattr(item, "prov")[0]
        bbox = getattr(prov, "bbox", None)
    if bbox is None:
        return None
    if hasattr(bbox, "as_tuple"):
        return list(bbox.as_tuple())
    if hasattr(bbox, "model_dump"):
        data = bbox.model_dump()
        if {"l", "b", "r", "t"}.issubset(data.keys()):
            return [data["l"], data["b"], data["r"], data["t"]]
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        return list(bbox)
    return None


def item_page_span(item: Any) -> Optional[list[int]]:
    if hasattr(item, "prov") and getattr(item, "prov"):
        pages = sorted({getattr(p, "page", None) for p in item.prov})
        pages = [p for p in pages if p is not None]
        if pages:
            return [pages[0], pages[-1]]
    return None


def is_header_footer_bbox(
    bbox: Optional[list[float]], header_area: float, footer_area: float
) -> bool:
    if not bbox or len(bbox) != 4:
        return False
    if not all(0 <= value <= 1.5 for value in bbox):
        return False
    _l, b, _r, t = bbox
    if t >= 1 - header_area:
        return True
    if b <= footer_area:
        return True
    return False


def iter_text_items(doc: DoclingDocument) -> Iterable[TextItem]:
    for item, _level in doc.iterate_items():
        if isinstance(item, TextItem):
            yield item


def build_structured_output(
    *,
    doc: DoclingDocument,
    profile: Profile,
    doc_id: str,
    source_path: Path,
) -> dict[str, Any]:
    title = None
    section_text: dict[str, list[str]] = {
        "abstract": [],
        "introduction": [],
        "methods": [],
        "results": [],
        "discussion": [],
        "conclusion": [],
    }
    other_paragraphs: list[str] = []
    current_section: Optional[str] = None
    merged_results_discussion = False
    in_references = False

    for item, _level in doc.iterate_items():
        label = getattr(item, "label", None)
        if label in {DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER}:
            continue
        bbox = item_bbox(item)
        if is_header_footer_bbox(
            bbox, profile.header_area, profile.footer_area
        ):
            continue
        if isinstance(item, SectionHeaderItem) or label == DocItemLabel.SECTION_HEADER:
            heading = item.text.strip() if getattr(item, "text", None) else ""
            if not heading:
                continue
            matched = match_section(heading, profile.imrad_strict_mode)
            if matched == "references":
                in_references = True
                continue
            if matched == "results_discussion_merged":
                merged_results_discussion = True
                current_section = "results"
                continue
            if matched in section_text:
                current_section = matched
                continue
        if in_references:
            continue
        if isinstance(item, TextItem):
            text = item.text.strip()
            if not text:
                continue
            if label == DocItemLabel.TITLE and title is None:
                title = text
                continue
            if current_section in section_text:
                section_text[current_section].append(text)
            else:
                other_paragraphs.append(text)

    combined_sections = {k: "\n\n".join(v).strip() for k, v in section_text.items()}

    doi = extract_doi("\n".join(other_paragraphs[:50]))

    tables = []
    for idx, table in enumerate(doc.tables):
        content = None
        try:
            content = table.export_to_html(doc=doc)
        except Exception:
            content = None
        tables.append(
            {
                "id": f"tab_{idx + 1:02d}",
                "caption": getattr(table, "caption", None),
                "bbox": item_bbox(table),
                "page_span": item_page_span(table),
                "structure_confidence": getattr(table, "confidence", None),
                "content": content,
            }
        )

    metadata_qa = {
        "section_coverage": {
            "methods_present": bool(combined_sections["methods"]),
            "results_discussion_merged": merged_results_discussion,
        },
        "quality_flags": [],
    }

    return {
        "schema_version": "paper_struct_v1",
        "doc_id": doc_id,
        "provenance": {
            "profile_id": profile.profile_id,
            "backend": "docling_parse_v4",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source_path": str(source_path),
        },
        "metadata": {
            "title": title,
            "doi": doi,
            "qa": metadata_qa,
        },
        "body_structured": combined_sections,
        "tables": tables,
    }


def structured_to_markdown(
    *,
    structured: dict[str, Any],
) -> str:
    lines = []
    title = structured.get("metadata", {}).get("title")
    if title:
        lines.append(f"# {title}")
        lines.append("")
    body = structured.get("body_structured", {})
    for key, label in [
        ("abstract", "Abstract"),
        ("introduction", "Introduction"),
        ("methods", "Methods"),
        ("results", "Results"),
        ("discussion", "Discussion"),
        ("conclusion", "Conclusion"),
    ]:
        text = body.get(key)
        if text:
            lines.append(f"## {label}")
            lines.append("")
            lines.append(text)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def serialize_outputs(
    *,
    doc: DoclingDocument,
    structured: dict[str, Any],
    out_stem: Path,
) -> None:
    out_stem.with_suffix(".md").write_text(
        structured_to_markdown(structured=structured), encoding="utf-8"
    )
    out_stem.with_suffix(".json").write_text(
        json.dumps(structured, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def convert_with_profile(
    *,
    pdf_path: Path,
    profiles_path: Path,
) -> tuple[DoclingDocument, dict[str, Any], Profile]:
    profiles = load_profiles(profiles_path)

    bootstrap_profile = next(
        p for p in profiles if p.profile_id == "unknown_fallback"
    )
    converter = build_converter(bootstrap_profile)
    first_pass = converter.convert(pdf_path).document

    bootstrap_text = first_pass.export_to_text()
    doi = extract_doi(bootstrap_text)
    profile = select_profile(profiles=profiles, doi=doi, text=bootstrap_text)

    if profile.profile_id != bootstrap_profile.profile_id:
        converter = build_converter(profile)
        doc = converter.convert(pdf_path).document
    else:
        doc = first_pass

    doc_id = create_file_hash(pdf_path)
    structured = build_structured_output(
        doc=doc, profile=profile, doc_id=doc_id, source_path=pdf_path
    )
    return doc, structured, profile
