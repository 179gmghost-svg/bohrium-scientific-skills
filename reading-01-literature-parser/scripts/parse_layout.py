#!/usr/bin/env python3
"""
parse_layout.py - Column-aware scientific PDF layout parser.

Features:
  - Horizontal banding around full-width spanning elements (title, abstract, wide figures/tables)
  - Left-column then right-column reading order within two-column bands (eliminates column scrambling)
  - Repeating header/footer isolation + bottom footnote separation
  - End-of-line hyphenation repair (dehyphenation)
  - Hierarchical section heading detection (Abstract, numbered sections, References, Appendix)
  - Figure/Table caption extraction and numbered equation / Greek-math symbol detection
  - Block-level provenance: block_id, pdf_page, column, bbox, font_size_median, extraction_method
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import pdfplumber  # type: ignore
except ImportError:
    pdfplumber = None  # type: ignore

CAPTION_RE = re.compile(
    r"^(?:Fig(?:ure)?\.?\s*\d+|Table\s*\d+|Algorithm\s*\d+|图\s*\d+|表\s*\d+)[\s:.：\-]",
    re.IGNORECASE,
)
SECTION_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+){0,3}|[IVX]+)\.?\s+[A-Z\u4e00-\u9fff]|"
    r"(?:Abstract|Introduction|Related Work|Background|Method(?:s|ology)?|"
    r"Experiment(?:s|al Setup)?|Results?|Discussion|Conclusion(?:s)?|"
    r"Limitations?|Acknowledgments?|References|Appendix|摘要|引言|方法|实验|结果|讨论|结论|参考文献)\b)",
    re.IGNORECASE,
)
EQ_NUM_RE = re.compile(r"\(\s*\d+(?:\.\d+)?\s*\)\s*$")
MATH_SYMBOLS_RE = re.compile(r"[α-ωΑ-Ω∑∏∫∂∇≈≠≤≥±×÷∞∈∉⊂⊃∪∩→←⇒⇔√λμσπθφψωΔΣΩ]")
PAGE_NUM_RE = re.compile(r"^(?:[-–—]\s*)?\d{1,4}(?:\s*[-–—])?$|^page\s+\d+(?:\s+of\s+\d+)?$", re.IGNORECASE)
FOOTNOTE_RE = re.compile(r"^(?:\d+|[†‡*§])\s+\S+")


def normalize_hf_text(s: str) -> str:
    return re.sub(r"\d+", "<N>", re.sub(r"\s+", " ", s.strip())).lower()


def group_words_into_lines(words: List[Dict[str, Any]], y_tol: float = 3.0) -> List[Dict[str, Any]]:
    if not words:
        return []
    sorted_w = sorted(words, key=lambda w: (round(w["top"] / max(0.5, y_tol)), w["x0"]))
    lines: List[List[Dict[str, Any]]] = []
    for w in sorted_w:
        if not lines:
            lines.append([w])
            continue
        last_line = lines[-1]
        ref_top = statistics.median(x["top"] for x in last_line)
        if abs(w["top"] - ref_top) <= y_tol:
            last_line.append(w)
        else:
            lines.append([w])

    out_lines: List[Dict[str, Any]] = []
    for ln in lines:
        ln.sort(key=lambda x: x["x0"])
        sizes = [float(x.get("size", 10.0)) for x in ln if x.get("size")]
        out_lines.append({
            "x0": round(min(x["x0"] for x in ln), 2),
            "top": round(min(x["top"] for x in ln), 2),
            "x1": round(max(x["x1"] for x in ln), 2),
            "bottom": round(max(x["bottom"] for x in ln), 2),
            "text": " ".join(x["text"] for x in ln).strip(),
            "font_size": round(statistics.median(sizes), 2) if sizes else 10.0,
            "words": ln,
        })
    return out_lines


def split_two_column_line(line: Dict[str, Any], gutter_x: float, page_width: float) -> List[Dict[str, Any]]:
    """If a grouped y-line actually contains both left-column and right-column words separated by gutter, split it."""
    words = line["words"]
    left_w = [w for w in words if w["x1"] <= gutter_x + 4]
    right_w = [w for w in words if w["x0"] >= gutter_x - 4]
    cross_w = [w for w in words if w["x0"] < gutter_x - 4 and w["x1"] > gutter_x + 4]

    if left_w and right_w and not cross_w:
        gap = min(w["x0"] for w in right_w) - max(w["x1"] for w in left_w)
        if gap >= 8.0:
            res = []
            for col_label, grp in [("left", left_w), ("right", right_w)]:
                sizes = [float(x.get("size", 10.0)) for x in grp if x.get("size")]
                res.append({
                    "x0": round(min(x["x0"] for x in grp), 2),
                    "top": round(min(x["top"] for x in grp), 2),
                    "x1": round(max(x["x1"] for x in grp), 2),
                    "bottom": round(max(x["bottom"] for x in grp), 2),
                    "text": " ".join(x["text"] for x in grp).strip(),
                    "font_size": round(statistics.median(sizes), 2) if sizes else 10.0,
                    "column": col_label,
                })
            return res

    # Single-side or full-width spanning line
    if line["x1"] <= gutter_x + 8:
        col = "left"
    elif line["x0"] >= gutter_x - 8:
        col = "right"
    else:
        col = "full_width"
    return [{
        "x0": line["x0"],
        "top": line["top"],
        "x1": line["x1"],
        "bottom": line["bottom"],
        "text": line["text"],
        "font_size": line["font_size"],
        "column": col,
    }]


def order_lines_band_aware(lines: List[Dict[str, Any]], gutter_x: Optional[float], page_width: float) -> List[Dict[str, Any]]:
    """Order lines cleanly using vertical bands separated by full-width spanning lines."""
    if gutter_x is None:
        for ln in lines:
            ln["column"] = "single"
        return sorted(lines, key=lambda l: (l["top"], l["x0"]))

    split_lines: List[Dict[str, Any]] = []
    for ln in lines:
        split_lines.extend(split_two_column_line(ln, gutter_x, page_width))

    split_lines.sort(key=lambda l: (l["top"], l["x0"]))

    # Partition into vertical bands whenever a full_width line appears
    ordered: List[Dict[str, Any]] = []
    band_left: List[Dict[str, Any]] = []
    band_right: List[Dict[str, Any]] = []

    def flush_band() -> None:
        nonlocal band_left, band_right
        if band_left:
            ordered.extend(sorted(band_left, key=lambda l: (l["top"], l["x0"])))
            band_left = []
        if band_right:
            ordered.extend(sorted(band_right, key=lambda l: (l["top"], l["x0"])))
            band_right = []

    for ln in split_lines:
        if ln["column"] == "full_width":
            flush_band()
            ordered.append(ln)
        elif ln["column"] == "left":
            band_left.append(ln)
        else:
            band_right.append(ln)
    flush_band()
    return ordered


CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def join_lines_dehyphenate(lines: List[Dict[str, Any]]) -> str:
    result = ""
    for ln in lines:
        t = ln["text"].strip()
        if not t:
            continue
        if not result:
            result = t
        elif result.endswith("-") and re.match(r"^[a-z]", t):
            result = result[:-1] + t
        elif CJK_CHAR_RE.search(result[-1]) and CJK_CHAR_RE.search(t[0]):
            result = result + t
        else:
            result = result + " " + t
    return result


def merge_lines_into_blocks(ordered_lines: List[Dict[str, Any]], body_font_size: float) -> List[Dict[str, Any]]:
    if not ordered_lines:
        return []
    blocks: List[List[Dict[str, Any]]] = [[ordered_lines[0]]]
    for ln in ordered_lines[1:]:
        prev = blocks[-1][-1]
        same_col = ln["column"] == prev["column"]
        v_gap = ln["top"] - prev["bottom"]
        line_h = max(8.0, prev["bottom"] - prev["top"])
        font_diff = abs(ln["font_size"] - prev["font_size"])
        is_new_special = bool(
            CAPTION_RE.match(ln["text"]) or
            SECTION_RE.match(ln["text"]) or
            SECTION_RE.match(prev["text"]) or
            EQ_NUM_RE.search(ln["text"]) or
            EQ_NUM_RE.search(prev["text"])
        )
        if same_col and 0 <= v_gap <= line_h * 0.95 and font_diff <= 1.2 and not is_new_special:
            blocks[-1].append(ln)
        else:
            blocks.append([ln])

    out: List[Dict[str, Any]] = []
    for grp in blocks:
        text = join_lines_dehyphenate(grp)
        if not text:
            continue
        fs = round(statistics.median(l["font_size"] for l in grp), 2)
        out.append({
            "column": grp[0]["column"],
            "bbox": [
                round(min(l["x0"] for l in grp), 2),
                round(min(l["top"] for l in grp), 2),
                round(max(l["x1"] for l in grp), 2),
                round(max(l["bottom"] for l in grp), 2),
            ],
            "font_size_median": fs,
            "line_count": len(grp),
            "text": text,
        })
    return out


def classify_block(blk: Dict[str, Any], body_font_size: float) -> str:
    t = blk["text"].strip()
    if CAPTION_RE.match(t):
        return "caption"
    if EQ_NUM_RE.search(t) and (MATH_SYMBOLS_RE.search(t) or "=" in t or len(t) < 120):
        return "equation"
    if len(t) <= 120 and (
        SECTION_RE.match(t) or (blk["font_size_median"] >= body_font_size + 1.5 and blk["line_count"] <= 2)
    ):
        return "heading"
    return "paragraph"


def parse_pdf_layout(pdf_path: Path, preflight: Dict[str, Any]) -> Dict[str, Any]:
    if pdfplumber is None:
        raise RuntimeError("pdfplumber is required for layout parsing.")

    rep_headers = set(preflight.get("repeating_headers", []))
    rep_footers = set(preflight.get("repeating_footers", []))
    pf_pages = {p["pdf_page"]: p for p in preflight.get("pages", [])}

    all_blocks: List[Dict[str, Any]] = []
    headers_footers: List[Dict[str, Any]] = []
    footnotes: List[Dict[str, Any]] = []
    captions: List[Dict[str, Any]] = []
    equations: List[Dict[str, Any]] = []
    sections: List[Dict[str, Any]] = []
    current_section: Optional[Dict[str, Any]] = None

    block_seq = 0

    with pdfplumber.open(str(pdf_path)) as pdf:
        # Estimate median body font size across digital pages
        sample_sizes: List[float] = []
        for p in pdf.pages[:5]:
            for w in (p.extract_words(extra_attrs=["size"]) or [])[:300]:
                if w.get("size"):
                    sample_sizes.append(float(w["size"]))
        body_fs = round(statistics.median(sample_sizes), 2) if sample_sizes else 10.0

        for idx, page in enumerate(pdf.pages, 1):
            pinfo = pf_pages.get(idx, {})
            if pinfo.get("page_type") in ("scanned_or_image", "empty"):
                continue

            w = float(page.width or 0)
            h = float(page.height or 0)
            gutter_x = pinfo.get("gutter_x") if pinfo.get("layout_type") == "two_column" else None
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False, extra_attrs=["size"]) or []
            raw_lines = group_words_into_lines(words)

            body_lines: List[Dict[str, Any]] = []
            for ln in raw_lines:
                norm_t = normalize_hf_text(ln["text"])
                in_top = ln["bottom"] <= h * 0.09
                in_bot = ln["top"] >= h * 0.91
                if (in_top and (norm_t in rep_headers or PAGE_NUM_RE.match(ln["text"]))) or (
                    in_bot and (norm_t in rep_footers or PAGE_NUM_RE.match(ln["text"]))
                ):
                    headers_footers.append({
                        "pdf_page": idx,
                        "position": "header" if in_top else "footer",
                        "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                        "text": ln["text"],
                    })
                    continue
                if ln["top"] >= h * 0.82 and ln["font_size"] <= body_fs - 1.0 and FOOTNOTE_RE.match(ln["text"]):
                    footnotes.append({
                        "pdf_page": idx,
                        "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                        "text": ln["text"],
                    })
                    continue
                body_lines.append(ln)

            ordered_lines = order_lines_band_aware(body_lines, gutter_x, w)
            merged_blocks = merge_lines_into_blocks(ordered_lines, body_fs)

            for mb in merged_blocks:
                block_seq += 1
                bid = f"B{block_seq:04d}"
                btype = classify_block(mb, body_fs)
                if idx == 1 and block_seq == 1 and mb["font_size_median"] >= body_fs + 2.0:
                    btype = "title"

                warnings: List[str] = []
                if "(cid:" in mb["text"] or "\ufffd" in mb["text"]:
                    warnings.append("garbled_glyph_detected")

                entry = {
                    "block_id": bid,
                    "pdf_page": idx,
                    "type": btype,
                    "column": mb["column"],
                    "bbox": mb["bbox"],
                    "font_size_median": mb["font_size_median"],
                    "extraction_method": "pdfplumber_column_band",
                    "warnings": warnings,
                    "text": mb["text"],
                }
                all_blocks.append(entry)

                if btype == "caption":
                    captions.append({"block_id": bid, "pdf_page": idx, "bbox": mb["bbox"], "text": mb["text"]})
                elif btype == "equation":
                    eq_m = EQ_NUM_RE.search(mb["text"])
                    equations.append({
                        "block_id": bid,
                        "pdf_page": idx,
                        "bbox": mb["bbox"],
                        "equation_number": eq_m.group(0).strip() if eq_m else None,
                        "text": mb["text"],
                        "has_math_symbols": bool(MATH_SYMBOLS_RE.search(mb["text"])),
                    })
                elif btype in ("title", "heading"):
                    current_section = {
                        "heading_block_id": bid,
                        "pdf_page": idx,
                        "title": mb["text"],
                        "block_ids": [bid],
                    }
                    sections.append(current_section)
                else:
                    if current_section is not None:
                        current_section["block_ids"].append(bid)

    # Link cross-column / cross-page paragraph continuations
    for i in range(len(all_blocks) - 1):
        b1, b2 = all_blocks[i], all_blocks[i + 1]
        if b1["type"] == "paragraph" and b2["type"] == "paragraph":
            crossed = (b1["column"] != b2["column"]) or (b1["pdf_page"] != b2["pdf_page"])
            if crossed and not re.search(r"[.!?。！？:：;；]\s*$", b1["text"]):
                if re.match(r"^[a-z\u4e00-\u9fff]", b2["text"]):
                    b1["continues_to"] = b2["block_id"]
                    b2["continued_from"] = b1["block_id"]

    # Extract structured bibliography entries when inside References / 参考文献 section
    references: List[Dict[str, Any]] = []
    in_refs = False
    for b in all_blocks:
        if b["type"] == "heading":
            in_refs = bool(re.match(r"^(?:\d+\.?\s*)?(?:references|bibliography|参考文献)\b", b["text"].strip(), re.IGNORECASE))
            continue
        if in_refs and b["type"] == "paragraph":
            if re.match(r"^(?:appendix|附录)\b", b["text"].strip(), re.IGNORECASE):
                in_refs = False
                continue
            ref_m = re.match(r"^(\[\d+\]|\d+\.)\s*(.+)", b["text"])
            references.append({
                "ref_label": ref_m.group(1) if ref_m else f"R{len(references)+1}",
                "block_id": b["block_id"],
                "pdf_page": b["pdf_page"],
                "bbox": b["bbox"],
                "text": b["text"],
            })

    return {
        "source_pdf": str(pdf_path),
        "body_font_size_median": body_fs,
        "block_count": len(all_blocks),
        "sections": sections,
        "blocks": all_blocks,
        "captions": captions,
        "equations": equations,
        "references": references,
        "headers_footers": headers_footers,
        "footnotes": footnotes,
    }


def render_reading_md(doc: Dict[str, Any]) -> str:
    lines = [f"# Parsed Document: {Path(doc['source_pdf']).name}", ""]
    for b in doc["blocks"]:
        tag = f"`[p.{b['pdf_page']} | {b['block_id']} | {b['column']}]`"
        if b["type"] == "title":
            lines.append(f"# {b['text']}  {tag}\n")
        elif b["type"] == "heading":
            lines.append(f"## {b['text']}  {tag}\n")
        elif b["type"] == "caption":
            lines.append(f"> **{b['text']}**  {tag}\n")
        elif b["type"] == "equation":
            lines.append(f"$$\n{b['text']}\n$$  {tag}\n")
        else:
            lines.append(f"{b['text']}  {tag}\n")
    if doc["footnotes"]:
        lines.append("## Extracted Footnotes\n")
        for fn in doc["footnotes"]:
            lines.append(f"- `[p.{fn['pdf_page']}]` {fn['text']}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Column-aware scientific PDF layout parser.")
    parser.add_argument("--pdf", required=True, help="Input PDF path.")
    parser.add_argument("--preflight", required=True, help="Path to preflight.json.")
    parser.add_argument("--out-dir", required=True, help="Output directory for layout files.")
    args = parser.parse_args()

    pf = json.loads(Path(args.preflight).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = parse_pdf_layout(Path(args.pdf), pf)
    (out_dir / "document_structured.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "reading_order.md").write_text(render_reading_md(doc), encoding="utf-8")

    print(
        f"LAYOUT OK: blocks={doc['block_count']}, sections={len(doc['sections'])}, "
        f"captions={len(doc['captions'])}, equations={len(doc['equations'])}, "
        f"hf_isolated={len(doc['headers_footers'])}, footnotes={len(doc['footnotes'])} -> {out_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
