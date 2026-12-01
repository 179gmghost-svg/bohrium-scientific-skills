#!/usr/bin/env python3
"""
render_preview.py - Render editable Office (.docx/.pptx/.xlsx) or LaTeX (.tex)
deliverables into real PDF and PNG previews for visual inspection.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Render DOCX/LaTeX deliverables to PDF and PNG previews.")
    parser.add_argument("--file", required=True, help="Path to .docx, .tex, or .pdf file.")
    parser.add_argument("--out-dir", required=True, help="Output directory for previews.")
    parser.add_argument("--dpi", type=int, default=150, help="PNG render DPI (default: 150).")
    args = parser.parse_args()

    src = Path(args.file).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if not src.exists():
        print(json.dumps({"status": "error", "error": f"file not found: {src}"}))
        return 2

    ext = src.suffix.lower()
    pdf_path = None
    steps = []

    if ext == ".pdf":
        pdf_path = src
    elif ext in (".docx", ".doc", ".pptx", ".xlsx"):
        lo = shutil.which("libreoffice") or shutil.which("soffice")
        if not lo:
            print(json.dumps({"status": "unavailable", "error": "libreoffice not installed"}))
            return 1
        res = subprocess.run(
            [lo, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(src)],
            capture_output=True, text=True, timeout=120, check=False
        )
        steps.append({"tool": "libreoffice", "rc": res.returncode, "stderr": res.stderr[:300]})
        cand = out_dir / (src.stem + ".pdf")
        if res.returncode == 0 and cand.exists():
            pdf_path = cand
    elif ext == ".tex":
        compiler = shutil.which("xelatex") or shutil.which("pdflatex")
        if not compiler:
            print(json.dumps({"status": "unavailable", "error": "no xelatex/pdflatex installed"}))
            return 1
        res = subprocess.run(
            [compiler, "-interaction=nonstopmode", "-output-directory", str(out_dir), str(src)],
            capture_output=True, text=True, timeout=120, check=False
        )
        steps.append({"tool": Path(compiler).name, "rc": res.returncode, "stdout_tail": res.stdout[-400:]})
        cand = out_dir / (src.stem + ".pdf")
        if cand.exists():
            pdf_path = cand
    else:
        print(json.dumps({"status": "skipped", "reason": f"extension {ext} does not require PDF/PNG rendering"}))
        return 0

    pngs = []
    if pdf_path and pdf_path.exists() and shutil.which("pdftoppm"):
        prefix = str(out_dir / f"{src.stem}_page")
        r2 = subprocess.run(
            ["pdftoppm", "-png", "-r", str(args.dpi), str(pdf_path), prefix],
            capture_output=True, text=True, timeout=120, check=False
        )
        steps.append({"tool": "pdftoppm", "rc": r2.returncode, "stderr": r2.stderr[:300]})
        pngs = sorted(str(p) for p in out_dir.glob(f"{src.stem}_page*.png"))

    report = {
        "status": "ok" if (pdf_path and pngs) else ("pdf_only" if pdf_path else "failed"),
        "source_file": str(src),
        "pdf_preview": str(pdf_path) if pdf_path else None,
        "png_previews": pngs,
        "steps": steps,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if pdf_path else 1


if __name__ == "__main__":
    raise SystemExit(main())
