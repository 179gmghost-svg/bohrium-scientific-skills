#!/usr/bin/env python3
"""
extract_tables_and_ocr.py - Dual-strategy complex table extraction (with
Markdown, HTML, and JSON outputs + cross-page continuation merging) and
300-DPI PNG rendering + confidence-aware Tesseract OCR for scanned/garbled pages.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import pdfplumber  # type: ignore
except ImportError:
    pdfplumber = None  # type: ignore

try:
    from PIL import Image, ImageOps  # type: ignore
except ImportError:
    Image = None  # type: ignore


def clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def table_to_markdown(rows: List[List[str]]) -> str:
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    norm = [r + [""] * (ncols - len(r)) for r in rows]
    header = "| " + " | ".join(c.replace("|", "\\|") for c in norm[0]) + " |"
    sep = "| " + " | ".join(["---"] * ncols) + " |"
    body = ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in norm[1:]]
    return "\n".join([header, sep] + body)


def table_to_html(rows: List[List[str]]) -> str:
    if not rows:
        return "<table></table>"
    out = ["<table>", "  <thead>", "    <tr>"]
    for c in rows[0]:
        out.append(f"      <th>{html.escape(c)}</th>")
    out.extend(["    </tr>", "  </thead>", "  <tbody>"])
    for r in rows[1:]:
        out.append("    <tr>")
        for c in r:
            out.append(f"      <td>{html.escape(c)}</td>")
        out.append("    </tr>")
    out.extend(["  </tbody>", "</table>"])
    return "\n".join(out)


def extract_tables_from_pdf(pdf_path: Path) -> List[Dict[str, Any]]:
    if pdfplumber is None:
        return []
    tables_out: List[Dict[str, Any]] = []
    t_seq = 0
    with pdfplumber.open(str(pdf_path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            found = page.find_tables(table_settings={
                "vertical_strategy": "lines",
                "horizontal_strategy": "lines",
                "snap_tolerance": 3,
                "join_tolerance": 3,
            }) or []
            strategy = "lines"
            if not found:
                # Fallback for borderless / three-line academic tables
                found = page.find_tables(table_settings={
                    "vertical_strategy": "text",
                    "horizontal_strategy": "lines",
                    "snap_tolerance": 4,
                    "min_words_vertical": 2,
                }) or []
                strategy = "hybrid_three_line"

            for tbl in found:
                raw_rows = tbl.extract() or []
                cleaned = [[clean_cell(c) for c in row] for row in raw_rows if any(clean_cell(c) for c in row)]
                if len(cleaned) < 2 or max(len(r) for r in cleaned) < 2:
                    continue
                t_seq += 1
                bbox = [round(float(x), 2) for x in tbl.bbox]
                tables_out.append({
                    "table_id": f"T{t_seq:03d}",
                    "pdf_page": pno,
                    "page_height": round(float(page.height or 0), 2),
                    "bbox": bbox,
                    "strategy": strategy,
                    "num_rows": len(cleaned),
                    "num_cols": max(len(r) for r in cleaned),
                    "rows": cleaned,
                    "markdown": table_to_markdown(cleaned),
                    "html": table_to_html(cleaned),
                })
    return tables_out


def detect_cross_page_merges(tables: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Detect consecutive-page continuation tables with matching column counts near page boundaries."""
    merges: List[Dict[str, Any]] = []
    for i in range(len(tables) - 1):
        t1, t2 = tables[i], tables[i + 1]
        if t2["pdf_page"] != t1["pdf_page"] + 1:
            continue
        if t1["num_cols"] != t2["num_cols"]:
            continue
        t1_near_bottom = t1["bbox"][3] >= t1["page_height"] * 0.65
        t2_near_top = t2["bbox"][1] <= t2["page_height"] * 0.30
        if t1_near_bottom and t2_near_top:
            # Drop repeated header row if identical
            rows2 = t2["rows"][1:] if t2["rows"] and t2["rows"][0] == t1["rows"][0] else t2["rows"]
            merged_rows = t1["rows"] + rows2
            merges.append({
                "merged_table_id": f"M_{t1['table_id']}_{t2['table_id']}",
                "source_tables": [t1["table_id"], t2["table_id"]],
                "pages": [t1["pdf_page"], t2["pdf_page"]],
                "num_rows": len(merged_rows),
                "num_cols": t1["num_cols"],
                "markdown": table_to_markdown(merged_rows),
                "html": table_to_html(merged_rows),
            })
    return merges


def render_page_png(pdf_path: Path, page_num: int, out_png: Path, dpi: int = 300) -> Optional[str]:
    if shutil.which("pdftoppm"):
        prefix = str(out_png.with_suffix(""))
        res = subprocess.run(
            ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page_num), "-l", str(page_num), "-singlefile", str(pdf_path), prefix],
            capture_output=True, text=True, timeout=60, check=False
        )
        if res.returncode == 0 and out_png.exists():
            return None
        return f"pdftoppm_failed: {res.stderr.strip()}"
    return "pdftoppm_not_available"


def resolve_ocr_lang(requested: str) -> str:
    if requested != "auto":
        return requested
    if not shutil.which("tesseract"):
        return "eng"
    try:
        res = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10, check=False)
        langs = {ln.strip() for ln in (res.stdout + "\n" + res.stderr).splitlines() if ln.strip()}
        if "chi_sim" in langs and "eng" in langs:
            return "chi_sim+eng"
    except Exception:
        pass
    return "eng"


def run_tesseract_tsv(png_path: Path, lang: str = "eng") -> Dict[str, Any]:
    if not shutil.which("tesseract"):
        return {"status": "unavailable", "error": "tesseract not installed"}

    img_for_ocr = png_path
    preproc_path = png_path.with_name(png_path.stem + "_preproc.png")
    if Image is not None:
        try:
            im = Image.open(png_path).convert("L")
            im = ImageOps.autocontrast(im)
            im.save(preproc_path)
            img_for_ocr = preproc_path
        except Exception:
            img_for_ocr = png_path

    res = subprocess.run(
        ["tesseract", str(img_for_ocr), "stdout", "-l", lang, "--psm", "3", "tsv"],
        capture_output=True, text=True, timeout=90, check=False
    )
    if preproc_path.exists():
        preproc_path.unlink(missing_ok=True)
    if res.returncode != 0:
        return {"status": "error", "error": res.stderr.strip()}

    reader = csv.DictReader(io.StringIO(res.stdout), delimiter="\t")
    words = []
    low_conf_words = []
    confs = []
    for row in reader:
        txt = (row.get("text") or "").strip()
        if not txt:
            continue
        try:
            conf = float(row.get("conf", -1))
        except ValueError:
            conf = -1.0
        if conf >= 0:
            confs.append(conf)
        wobj = {
            "text": txt,
            "conf": conf,
            "bbox": [int(row.get("left", 0)), int(row.get("top", 0)),
                     int(row.get("left", 0)) + int(row.get("width", 0)),
                     int(row.get("top", 0)) + int(row.get("height", 0))],
        }
        words.append(wobj)
        if 0 <= conf < 65:
            low_conf_words.append(wobj)

    mean_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
    full_text = " ".join(w["text"] for w in words)
    return {
        "status": "ok",
        "mean_confidence": mean_conf,
        "word_count": len(words),
        "low_confidence_count": len(low_conf_words),
        "low_confidence_samples": low_conf_words[:20],
        "needs_visual_review": mean_conf < 75.0 or len(low_conf_words) > max(5, len(words) * 0.15),
        "text": full_text,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract tables and run OCR on scanned/garbled PDF pages.")
    parser.add_argument("--pdf", required=True, help="Input PDF path.")
    parser.add_argument("--preflight", required=True, help="Path to preflight.json.")
    parser.add_argument("--out-dir", required=True, help="Output directory.")
    parser.add_argument("--ocr-lang", default="auto", help="Tesseract language code (auto, eng, chi_sim+eng).")
    parser.add_argument("--force-ocr-pages", default="", help="Comma-separated 1-based page numbers to force OCR.")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    pf = json.loads(Path(args.preflight).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    renders_dir = out_dir / "page_renders"
    out_dir.mkdir(parents=True, exist_ok=True)
    renders_dir.mkdir(parents=True, exist_ok=True)

    tables = extract_tables_from_pdf(pdf_path)
    merges = detect_cross_page_merges(tables)

    ocr_pages = {p["pdf_page"] for p in pf.get("pages", []) if p.get("needs_ocr")}
    if args.force_ocr_pages:
        for tok in args.force_ocr_pages.split(","):
            if tok.strip().isdigit():
                ocr_pages.add(int(tok.strip()))

    ocr_results: List[Dict[str, Any]] = []
    for pno in sorted(ocr_pages):
        png_path = renders_dir / f"page_{pno:03d}.png"
        r_err = render_page_png(pdf_path, pno, png_path, dpi=300)
        if r_err:
            ocr_results.append({"pdf_page": pno, "status": "render_failed", "error": r_err})
            continue
        ocr = run_tesseract_tsv(png_path, lang=resolve_ocr_lang(args.ocr_lang))
        ocr["pdf_page"] = pno
        ocr["render_png"] = str(png_path)
        ocr_results.append(ocr)

    payload = {
        "source_pdf": str(pdf_path),
        "table_count": len(tables),
        "tables": tables,
        "cross_page_merges": merges,
        "ocr_pages": ocr_results,
    }
    out_json = out_dir / "tables_ocr.json"
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Also write human-readable tables Markdown
    md_lines = ["# Extracted Tables", ""]
    for t in tables:
        md_lines.append(f"## {t['table_id']} (p.{t['pdf_page']}, strategy={t['strategy']}, bbox={t['bbox']})\n")
        md_lines.append(t["markdown"] + "\n")
    if merges:
        md_lines.append("# Cross-Page Merged Tables\n")
        for m in merges:
            md_lines.append(f"## {m['merged_table_id']} (pages {m['pages']})\n")
            md_lines.append(m["markdown"] + "\n")
    (out_dir / "tables.md").write_text("\n".join(md_lines), encoding="utf-8")

    print(
        f"TABLES_OCR OK: tables={len(tables)}, merges={len(merges)}, ocr_pages={len(ocr_results)} -> {out_json}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
