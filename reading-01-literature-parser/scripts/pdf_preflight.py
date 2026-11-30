#!/usr/bin/env python3
"""
pdf_preflight.py - Inspect a scientific PDF before parsing:
  - Detect encryption / corruption safely
  - Probe available extraction / rendering / OCR backends
  - Classify each page: digital_text, scanned_or_image, hybrid, empty
  - Detect garbled CID / PUA / replacement-char font issues
  - Estimate single-column vs two-column layout and column gutter X coordinate
  - Detect repeating header/footer vertical bands across pages
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import pdfplumber  # type: ignore
except ImportError:
    pdfplumber = None  # type: ignore

try:
    import pypdf  # type: ignore
except ImportError:
    pypdf = None  # type: ignore

try:
    import fitz  # type: ignore
except ImportError:
    fitz = None  # type: ignore


CID_RE = re.compile(r"\(cid:\d+\)")


def probe_capabilities() -> Dict[str, bool]:
    return {
        "pdfplumber": pdfplumber is not None,
        "pypdf": pypdf is not None,
        "pymupdf_fitz": fitz is not None,
        "pdftotext": shutil.which("pdftotext") is not None,
        "pdftoppm": shutil.which("pdftoppm") is not None,
        "pdfinfo": shutil.which("pdfinfo") is not None,
        "tesseract": shutil.which("tesseract") is not None,
    }


def compute_garbled_ratio(text: str) -> float:
    if not text:
        return 0.0
    non_ws = [ch for ch in text if not ch.isspace()]
    if not non_ws:
        return 0.0
    cid_hits = len(CID_RE.findall(text)) * 5
    bad_chars = sum(
        1 for ch in non_ws
        if ch == "\ufffd" or (0xE000 <= ord(ch) <= 0xF8FF) or (ord(ch) < 32 and ch not in "\n\r\t")
    )
    return min(1.0, (bad_chars + cid_hits) / max(1, len(non_ws)))


def detect_columns_from_words(words: List[Dict[str, Any]], page_width: float) -> Dict[str, Any]:
    """Detect whether a page is single-column or two-column via line-level central gutter detection.
    Robust against full-width titles, abstracts, and wide figures on Page 1.
    """
    if not words or page_width <= 0:
        return {"layout_type": "unknown", "gutter_x": None, "two_column_score": 0.0}

    # Group words into approximate y-lines (3pt tolerance)
    sorted_w = sorted(words, key=lambda w: (round(w["top"] / 3.0), w["x0"]))
    y_lines: List[List[Dict[str, Any]]] = []
    for w in sorted_w:
        if not y_lines or abs(w["top"] - y_lines[-1][0]["top"]) > 3.5:
            y_lines.append([w])
        else:
            y_lines[-1].append(w)

    # Search for a consistent central gap [40%..60% of page_width] across y-lines
    center_min = page_width * 0.40
    center_max = page_width * 0.60
    gutter_midpoints: List[float] = []
    paired_lines = 0
    for ln in y_lines:
        ln.sort(key=lambda x: x["x0"])
        best_gap = 0.0
        best_mid = None
        for i in range(len(ln) - 1):
            g_start = ln[i]["x1"]
            g_end = ln[i + 1]["x0"]
            gap = g_end - g_start
            mid = (g_start + g_end) / 2.0
            if gap >= 12.0 and center_min <= mid <= center_max:
                if gap > best_gap:
                    best_gap = gap
                    best_mid = mid
        if best_mid is not None:
            paired_lines += 1
            gutter_midpoints.append(best_mid)

    if paired_lines >= 4:
        gutter_midpoints.sort()
        gutter_x = gutter_midpoints[len(gutter_midpoints) // 2]
        # Verify both sides have substantial words
        left_w = sum(1 for w in words if w["x1"] <= gutter_x + 4)
        right_w = sum(1 for w in words if w["x0"] >= gutter_x - 4)
        balance = min(left_w, right_w) / max(1, max(left_w, right_w))
        line_ratio = paired_lines / max(1, len(y_lines))
        if balance >= 0.18 and (paired_lines >= 5 or line_ratio >= 0.30):
            return {
                "layout_type": "two_column",
                "gutter_x": round(gutter_x, 2),
                "two_column_score": round(min(1.0, line_ratio * (0.5 + 0.5 * balance)), 3),
                "paired_two_col_lines": paired_lines,
                "total_lines": len(y_lines),
            }

    return {
        "layout_type": "single_column",
        "gutter_x": None,
        "two_column_score": 0.0,
        "paired_two_col_lines": paired_lines,
        "total_lines": len(y_lines),
    }


def normalize_hf_text(s: str) -> str:
    return re.sub(r"\d+", "<N>", re.sub(r"\s+", " ", s.strip())).lower()


def preflight_pdf(pdf_path: Path) -> Dict[str, Any]:
    caps = probe_capabilities()
    report: Dict[str, Any] = {
        "pdf_path": str(pdf_path),
        "file_size_bytes": pdf_path.stat().st_size if pdf_path.exists() else 0,
        "capabilities": caps,
        "status": "ok",
        "error": None,
        "page_count": 0,
        "pages": [],
        "repeating_headers": [],
        "repeating_footers": [],
        "recommended_pipeline": [],
    }

    if not pdf_path.exists():
        report["status"] = "missing_file"
        report["error"] = f"File not found: {pdf_path}"
        return report

    # Quick encryption check with pypdf first if available
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(str(pdf_path))
            if reader.is_encrypted:
                try:
                    dec = reader.decrypt("")
                    if not dec:
                        report["status"] = "encrypted"
                        report["error"] = "PDF is password-protected / encrypted."
                        return report
                except Exception:
                    report["status"] = "encrypted"
                    report["error"] = "PDF is password-protected / encrypted."
                    return report
        except Exception as e:
            report["status"] = "corrupted"
            report["error"] = f"pypdf failed to open PDF: {e}"
            return report

    if pdfplumber is None:
        report["status"] = "limited_backend"
        report["error"] = "pdfplumber not installed; falling back to pypdf/pdftotext."
        return report

    top_band_texts: Counter[str] = Counter()
    bot_band_texts: Counter[str] = Counter()

    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            report["page_count"] = len(pdf.pages)
            for idx, page in enumerate(pdf.pages, 1):
                w = float(page.width or 0)
                h = float(page.height or 0)
                text = page.extract_text() or ""
                words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
                images = page.images or []
                char_count = len(text.strip())
                garbled_ratio = round(compute_garbled_ratio(text), 4)
                garbled_flag = garbled_ratio > 0.03

                if char_count < 30 and len(images) > 0:
                    page_type = "scanned_or_image"
                elif char_count < 10 and len(images) == 0:
                    page_type = "empty"
                elif char_count < 120 and len(images) > 0:
                    page_type = "hybrid"
                else:
                    page_type = "digital_text"

                col_info = detect_columns_from_words(words, w) if page_type in ("digital_text", "hybrid") else {
                    "layout_type": "image_or_empty", "gutter_x": None, "two_column_score": 0.0
                }

                # Collect top 9% and bottom 9% text for repeating header/footer detection
                top_words = [wd["text"] for wd in words if wd["bottom"] <= h * 0.09]
                bot_words = [wd["text"] for wd in words if wd["top"] >= h * 0.91]
                if top_words:
                    top_band_texts[normalize_hf_text(" ".join(top_words))] += 1
                if bot_words:
                    bot_band_texts[normalize_hf_text(" ".join(bot_words))] += 1

                report["pages"].append({
                    "pdf_page": idx,
                    "width": round(w, 2),
                    "height": round(h, 2),
                    "char_count": char_count,
                    "word_count": len(words),
                    "image_count": len(images),
                    "page_type": page_type,
                    "garbled_ratio": garbled_ratio,
                    "garbled_font_suspected": garbled_flag,
                    "needs_ocr": page_type in ("scanned_or_image",) or garbled_flag,
                    **col_info,
                })
    except Exception as e:
        report["status"] = "corrupted"
        report["error"] = f"pdfplumber error: {e}"
        return report

    min_repeat = 2 if report["page_count"] >= 2 else 999
    report["repeating_headers"] = [t for t, c in top_band_texts.items() if c >= min_repeat and len(t) <= 120]
    report["repeating_footers"] = [t for t, c in bot_band_texts.items() if c >= min_repeat and len(t) <= 120]

    ocr_pages = [p["pdf_page"] for p in report["pages"] if p["needs_ocr"]]
    two_col_pages = [p["pdf_page"] for p in report["pages"] if p["layout_type"] == "two_column"]
    report["summary"] = {
        "total_pages": report["page_count"],
        "two_column_pages": two_col_pages,
        "ocr_needed_pages": ocr_pages,
        "garbled_pages": [p["pdf_page"] for p in report["pages"] if p["garbled_font_suspected"]],
    }
    report["recommended_pipeline"] = [
        "parse_layout.py (column-gutter reading order + section/equation/caption extraction)",
        "extract_tables_and_ocr.py (dual-strategy table extraction + cross-page merge"
        + (f" + OCR on pages {ocr_pages})" if ocr_pages else ")"),
    ]
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Preflight inspection for scientific PDFs.")
    parser.add_argument("--pdf", required=True, help="Path to input PDF file.")
    parser.add_argument("--out", required=True, help="Path to write preflight.json.")
    args = parser.parse_args()

    res = preflight_pdf(Path(args.pdf))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    s = res.get("summary", {})
    print(
        f"PREFLIGHT status={res['status']}, pages={res['page_count']}, "
        f"two_col={s.get('two_column_pages', [])}, ocr_needed={s.get('ocr_needed_pages', [])} -> {out_path}"
    )
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
