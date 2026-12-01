#!/usr/bin/env python3
"""
run_pipeline.py - Single-command Turn-1 orchestrator for Scientific PDF Parser v2.
Reads /input/case.json & /input/task.md, discovers all PDFs under /input, runs
preflight -> layout -> tables & OCR for each PDF, and writes /app/work/pipeline_brief.md
and /app/work/pipeline_summary.json.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent


def extract_contract_fields(case_data: Dict[str, Any]) -> List[str]:
    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            return [str(x) for x in oc["required_fields"]]
        if isinstance(oc.get("fields"), list):
            return [str(f["name"] if isinstance(f, dict) else f) for f in oc["fields"]]
        if isinstance(oc.get("properties"), dict):
            return list(oc["properties"].keys())
        return [k for k in oc.keys() if k not in ("description", "format", "schema", "notes")]
    if isinstance(oc, list):
        return [str(x) for x in oc]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Turn-1 full PDF parsing pipeline across all PDFs in /input.")
    parser.add_argument("--input-dir", default="/input", help="Input directory containing case.json, task.md, PDFs.")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory.")
    args = parser.parse_args()

    inp = Path(args.input_dir)
    wrk = Path(args.work_dir)
    wrk.mkdir(parents=True, exist_ok=True)

    case_path = inp / "case.json"
    case_data: Dict[str, Any] = {}
    if case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
        except Exception as e:
            case_data = {"_parse_error": str(e)}

    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    contract_fields = extract_contract_fields(case_data)

    pdfs = sorted(p for p in inp.rglob("*.pdf") if p.is_file())
    pdf_runs: List[Dict[str, Any]] = []

    for idx, pdf_path in enumerate(pdfs, 1):
        slug = f"pdf_{idx:02d}_{pdf_path.stem[:40]}"
        pdir = wrk / slug
        pdir.mkdir(parents=True, exist_ok=True)

        pf_json = pdir / "preflight.json"
        r1 = subprocess.run(
            ["python3", str(SCRIPT_DIR / "pdf_preflight.py"), "--pdf", str(pdf_path), "--out", str(pf_json)],
            capture_output=True, text=True, check=False
        )
        pf_data = json.loads(pf_json.read_text(encoding="utf-8")) if pf_json.exists() else {"status": "error"}

        run_entry: Dict[str, Any] = {
            "pdf_path": str(pdf_path),
            "rel_path": str(pdf_path.relative_to(inp)),
            "work_subdir": str(pdir),
            "preflight_path": str(pf_json),
            "preflight_status": pf_data.get("status"),
            "page_count": pf_data.get("page_count", 0),
            "layout_json": None,
            "reading_md": None,
            "tables_ocr_json": None,
            "tables_md": None,
            "summary": pf_data.get("summary", {}),
            "errors": [],
        }

        if pf_data.get("status") == "ok":
            layout_dir = pdir / "layout"
            r2 = subprocess.run(
                ["python3", str(SCRIPT_DIR / "parse_layout.py"),
                 "--pdf", str(pdf_path), "--preflight", str(pf_json), "--out-dir", str(layout_dir)],
                capture_output=True, text=True, check=False
            )
            if r2.returncode == 0 and (layout_dir / "document_structured.json").exists():
                run_entry["layout_json"] = str(layout_dir / "document_structured.json")
                run_entry["reading_md"] = str(layout_dir / "reading_order.md")
            else:
                run_entry["errors"].append(f"parse_layout rc={r2.returncode}: {r2.stderr[:200]}")

            to_dir = pdir / "tables_ocr"
            r3 = subprocess.run(
                ["python3", str(SCRIPT_DIR / "extract_tables_and_ocr.py"),
                 "--pdf", str(pdf_path), "--preflight", str(pf_json), "--out-dir", str(to_dir)],
                capture_output=True, text=True, check=False
            )
            if r3.returncode == 0 and (to_dir / "tables_ocr.json").exists():
                run_entry["tables_ocr_json"] = str(to_dir / "tables_ocr.json")
                run_entry["tables_md"] = str(to_dir / "tables.md")
            else:
                run_entry["errors"].append(f"extract_tables_and_ocr rc={r3.returncode}: {r3.stderr[:200]}")
        else:
            run_entry["errors"].append(pf_data.get("error") or f"preflight status={pf_data.get('status')}")

        pdf_runs.append(run_entry)

    summary_payload = {
        "case_id": case_id,
        "input_dir": str(inp),
        "contract_fields": contract_fields,
        "pdf_count": len(pdfs),
        "pdfs": pdf_runs,
    }
    sum_path = wrk / "pipeline_summary.json"
    sum_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Render concise pipeline_brief.md
    lines = [
        f"# PDF Parsing Pipeline Brief (`{case_id}`)",
        "",
        f"- **Case ID**: `{case_id}`",
        f"- **Required `output_contract` fields ({len(contract_fields)})**: `{contract_fields}`",
        f"- **PDF files discovered**: `{len(pdfs)}`",
        "",
    ]
    for r in pdf_runs:
        lines.append(f"## `{r['rel_path']}` (status={r['preflight_status']}, pages={r['page_count']})")
        lines.append(f"- Preflight summary: `{json.dumps(r['summary'], ensure_ascii=False)}`")
        if r["reading_md"]:
            lines.append(f"- Reading-order Markdown: `{r['reading_md']}`")
        if r["tables_md"]:
            lines.append(f"- Extracted Tables Markdown: `{r['tables_md']}`")
        if r["errors"]:
            lines.append(f"- Errors/Warnings: `{r['errors']}`")
        lines.append("")

    brief_path = wrk / "pipeline_brief.md"
    brief_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"PIPELINE OK: case_id={case_id}, pdfs={len(pdfs)}, contract_fields={len(contract_fields)} -> {brief_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
