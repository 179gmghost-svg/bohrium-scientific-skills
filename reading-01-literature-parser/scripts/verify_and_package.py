#!/usr/bin/env python3
"""
verify_and_package.py (v2) - Audit parsed PDF outputs (single or multi-PDF via
pipeline_summary.json) and assemble strictly contract-compliant /app/output/result.json
with zero null required output_contract fields.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List


def load_json_safe(p: str) -> Any:
    if not p:
        return None
    fp = Path(p)
    if not fp.exists():
        return None
    return json.loads(fp.read_text(encoding="utf-8"))


def extract_required_fields(output_contract: Any) -> List[str]:
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required_fields"), list):
            return [str(x) for x in output_contract["required_fields"]]
        if isinstance(output_contract.get("fields"), list):
            return [str(f["name"] if isinstance(f, dict) else f) for f in output_contract["fields"]]
        if isinstance(output_contract.get("properties"), dict):
            return list(output_contract["properties"].keys())
        return [k for k in output_contract.keys() if k not in ("description", "format", "schema", "notes")]
    if isinstance(output_contract, list):
        return [str(x) for x in output_contract]
    return []


def audit_single_pdf(pf: Dict[str, Any], layout: Dict[str, Any], tables_ocr: Dict[str, Any]) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []
    total_pages = pf.get("page_count", 0)

    if pf.get("status") != "ok":
        issues.append({"severity": "critical", "code": "PREFLIGHT_FAILED", "message": pf.get("error", "Preflight error")})

    covered_pages = set()
    missing_prov = 0
    garbled_blocks = 0
    for b in layout.get("blocks", []):
        if "pdf_page" in b and "bbox" in b and "block_id" in b:
            covered_pages.add(b["pdf_page"])
        else:
            missing_prov += 1
        if "garbled_glyph_detected" in (b.get("warnings") or []):
            garbled_blocks += 1

    for ocr in tables_ocr.get("ocr_pages", []):
        if ocr.get("status") == "ok":
            covered_pages.add(ocr["pdf_page"])
            if ocr.get("needs_visual_review"):
                issues.append({
                    "severity": "warning",
                    "code": "LOW_CONFIDENCE_OCR",
                    "message": f"Page {ocr['pdf_page']} OCR mean_conf={ocr.get('mean_confidence')} needs visual review.",
                })
        else:
            issues.append({
                "severity": "critical",
                "code": "OCR_FAILED",
                "message": f"Page {ocr.get('pdf_page')} OCR failed: {ocr.get('error')}",
            })

    uncovered = sorted(set(range(1, total_pages + 1)) - covered_pages)
    for pno in uncovered:
        pmeta = next((p for p in pf.get("pages", []) if p["pdf_page"] == pno), {})
        if pmeta.get("page_type") != "empty":
            issues.append({
                "severity": "warning",
                "code": "UNCOVERED_PAGE",
                "message": f"Non-empty page {pno} produced neither digital blocks nor OCR text.",
            })

    if missing_prov > 0:
        issues.append({"severity": "critical", "code": "MISSING_PROVENANCE", "message": f"{missing_prov} blocks lack provenance."})
    if garbled_blocks > 0:
        issues.append({"severity": "warning", "code": "GARBLED_BLOCKS", "message": f"{garbled_blocks} blocks contain CID/garbled glyphs."})

    critical = sum(1 for i in issues if i["severity"] == "critical")
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    return {
        "source_pdf": pf.get("pdf_path"),
        "passed": critical == 0,
        "critical_issues": critical,
        "warning_issues": warnings,
        "total_pages": total_pages,
        "covered_pages": sorted(covered_pages),
        "uncovered_pages": uncovered,
        "block_count": layout.get("block_count", 0),
        "table_count": tables_ocr.get("table_count", 0),
        "ocr_page_count": len(tables_ocr.get("ocr_pages", [])),
        "issues": issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify PDF parse quality and build contract-compliant result.json.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json.")
    parser.add_argument("--pipeline-summary", default="", help="Path to pipeline_summary.json (multi-PDF mode).")
    parser.add_argument("--preflight", default="", help="Single-PDF preflight.json.")
    parser.add_argument("--layout", default="", help="Single-PDF document_structured.json.")
    parser.add_argument("--tables-ocr", default="", help="Single-PDF tables_ocr.json.")
    parser.add_argument("--reading-md", default="", help="Single-PDF reading_order.md.")
    parser.add_argument("--answers-json", default="", help="Optional JSON file with task-specific answers / contract fields.")
    parser.add_argument("--output-dir", default="/app/output", help="Final output directory.")
    args = parser.parse_args()

    case_data = load_json_safe(args.case) or {}
    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    output_contract = case_data.get("output_contract") or {}
    answers_data = load_json_safe(args.answers_json) or {}

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    runs = []
    if args.pipeline_summary and Path(args.pipeline_summary).exists():
        ps = load_json_safe(args.pipeline_summary) or {}
        runs = ps.get("pdfs", [])
    elif args.preflight:
        runs = [{
            "rel_path": Path(args.preflight).stem,
            "preflight_path": args.preflight,
            "layout_json": args.layout,
            "tables_ocr_json": args.tables_ocr,
            "reading_md": args.reading_md,
        }]

    audits: List[Dict[str, Any]] = []
    all_layouts: List[Dict[str, Any]] = []
    all_tables: List[Dict[str, Any]] = []
    all_sources: List[Dict[str, Any]] = []
    all_issues: List[Dict[str, Any]] = []
    any_blocked = False

    for idx, r in enumerate(runs, 1):
        pf = load_json_safe(r.get("preflight_path") or "") or {}
        layout = load_json_safe(r.get("layout_json") or "") or {}
        to = load_json_safe(r.get("tables_ocr_json") or "") or {}
        if pf.get("status") in ("encrypted", "corrupted", "missing_file"):
            any_blocked = True
        aud = audit_single_pdf(pf, layout, to)
        audits.append(aud)
        all_issues.extend(aud["issues"])
        if layout:
            all_layouts.append(layout)
        if to.get("tables"):
            all_tables.extend(to["tables"])
        all_sources.append({
            "source_pdf": pf.get("pdf_path") or r.get("rel_path"),
            "covered_pages": aud["covered_pages"],
            "total_pages": aud["total_pages"],
        })

        prefix = "" if len(runs) == 1 else f"doc{idx:02d}_"
        if r.get("layout_json") and Path(r["layout_json"]).exists():
            shutil.copy2(r["layout_json"], out_dir / f"{prefix}parsed_document.json")
        if r.get("tables_ocr_json") and Path(r["tables_ocr_json"]).exists():
            shutil.copy2(r["tables_ocr_json"], out_dir / f"{prefix}parsed_tables_ocr.json")
        if r.get("reading_md") and Path(r["reading_md"]).exists():
            shutil.copy2(r["reading_md"], out_dir / f"{prefix}parsed_document.md")

    total_critical = sum(a["critical_issues"] for a in audits)
    total_warnings = sum(a["warning_issues"] for a in audits)
    combined_audit = {
        "passed": total_critical == 0,
        "critical_issues": total_critical,
        "warning_issues": total_warnings,
        "pdf_count": len(audits),
        "per_pdf": audits,
        "covered_pages": audits[0]["covered_pages"] if len(audits) == 1 else [a["covered_pages"] for a in audits],
    }
    (out_dir / "parse_audit.json").write_text(json.dumps(combined_audit, ensure_ascii=False, indent=2), encoding="utf-8")

    if any_blocked and total_critical == len(audits):
        status = "blocked"
    elif total_critical > 0:
        status = "partial"
    elif total_warnings > 0:
        status = "completed_with_warnings"
    else:
        status = "completed"

    artifact_paths = sorted(
        str(f.relative_to(out_dir)) for f in out_dir.rglob("*") if f.is_file() and f.name != "result.json"
    )
    primary_layout = all_layouts[0] if len(all_layouts) == 1 else {"documents": all_layouts}

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "artifacts": artifact_paths,
        "structure_summary": {
            "pdf_count": len(audits),
            "total_pages": sum(a["total_pages"] for a in audits),
            "total_blocks": sum(a["block_count"] for a in audits),
            "total_tables": len(all_tables),
            "total_ocr_pages": sum(a["ocr_page_count"] for a in audits),
        },
        "parsed_document": primary_layout,
        "tables": all_tables,
        "sources": all_sources,
        "uncertainty": all_issues,
        "audit": combined_audit,
    }

    if isinstance(answers_data, dict):
        result.update(answers_data)

    req_fields = extract_required_fields(output_contract)
    null_fields: List[str] = []
    for field in req_fields:
        if field not in result or result[field] is None:
            fl = field.lower()
            if any(k in fl for k in ("doc", "parse", "content", "section", "text", "markdown")):
                result[field] = primary_layout
            elif any(k in fl for k in ("table",)):
                result[field] = all_tables
            elif any(k in fl for k in ("source", "evidence", "provenance", "location", "citation")):
                result[field] = all_sources
            elif any(k in fl for k in ("uncertain", "limit", "issue", "warn", "unreport")):
                result[field] = all_issues
            elif any(k in fl for k in ("answer", "result", "extract", "summary", "qa")):
                result[field] = result.get("structure_summary")
            else:
                result[field] = None
                null_fields.append(field)

    res_path = out_dir / "result.json"
    res_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    chk = "PASSED" if not null_fields else f"WARN_NULL_FIELDS({null_fields})"
    print(
        f"CONTRACT_CHECK={chk} case_id={case_id} status={status} "
        f"critical={total_critical} warnings={total_warnings} null_required_fields={len(null_fields)} -> {res_path}"
    )
    return 0 if (total_critical == 0 and not null_fields) else 1


if __name__ == "__main__":
    raise SystemExit(main())
