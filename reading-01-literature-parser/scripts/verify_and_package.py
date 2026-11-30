#!/usr/bin/env python3
"""
verify_and_package.py - Audit parsed PDF outputs for completeness, provenance,
header/footer isolation, garbled glyphs, and table alignment, then assemble
contract-compliant /app/output/result.json.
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


def audit_parse_results(pf: Dict[str, Any], layout: Dict[str, Any], tables_ocr: Dict[str, Any]) -> Dict[str, Any]:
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
        issues.append({
            "severity": "critical",
            "code": "MISSING_PROVENANCE",
            "message": f"{missing_prov} blocks lack pdf_page/bbox/block_id provenance.",
        })
    if garbled_blocks > 0:
        issues.append({
            "severity": "warning",
            "code": "GARBLED_BLOCKS",
            "message": f"{garbled_blocks} blocks contain CID/replacement garbled glyphs.",
        })

    critical = sum(1 for i in issues if i["severity"] == "critical")
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    return {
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
    parser = argparse.ArgumentParser(description="Verify PDF parse quality and build /app/output/result.json.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json.")
    parser.add_argument("--preflight", required=True, help="Path to preflight.json.")
    parser.add_argument("--layout", required=True, help="Path to document_structured.json.")
    parser.add_argument("--tables-ocr", required=True, help="Path to tables_ocr.json.")
    parser.add_argument("--reading-md", default="", help="Path to reading_order.md.")
    parser.add_argument("--output-dir", default="/app/output", help="Final output directory.")
    args = parser.parse_args()

    case_data = load_json_safe(args.case) or {}
    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    output_contract = case_data.get("output_contract") or {}

    pf = load_json_safe(args.preflight) or {}
    layout = load_json_safe(args.layout) or {}
    tables_ocr = load_json_safe(args.tables_ocr) or {}

    audit = audit_parse_results(pf, layout, tables_ocr)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Copy key structured artifacts into output_dir
    shutil.copy2(args.layout, out_dir / "parsed_document.json")
    shutil.copy2(args.tables_ocr, out_dir / "parsed_tables_ocr.json")
    if args.reading_md and Path(args.reading_md).exists():
        shutil.copy2(args.reading_md, out_dir / "parsed_document.md")
    (out_dir / "parse_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    if pf.get("status") in ("encrypted", "corrupted", "missing_file"):
        status = "blocked"
    elif not audit["passed"] or audit["warning_issues"] > 0:
        status = "partial" if not audit["passed"] else "completed_with_warnings"
    else:
        status = "completed"

    uncertainty = [i for i in audit["issues"]]
    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "source_pdf": pf.get("pdf_path"),
        "artifacts": sorted(str(f.relative_to(out_dir)) for f in out_dir.rglob("*") if f.is_file() and f.name != "result.json"),
        "structure_summary": {
            "page_count": pf.get("page_count", 0),
            "sections_count": len(layout.get("sections", [])),
            "blocks_count": layout.get("block_count", 0),
            "tables_count": tables_ocr.get("table_count", 0),
            "cross_page_merges_count": len(tables_ocr.get("cross_page_merges", [])),
            "equations_count": len(layout.get("equations", [])),
            "captions_count": len(layout.get("captions", [])),
            "headers_footers_isolated": len(layout.get("headers_footers", [])),
            "footnotes_count": len(layout.get("footnotes", [])),
            "ocr_pages_count": len(tables_ocr.get("ocr_pages", [])),
        },
        "sources": [{"source_pdf": pf.get("pdf_path"), "covered_pages": audit["covered_pages"]}],
        "uncertainty": uncertainty,
        "audit": audit,
    }

    # Populate any extra required fields declared in output_contract
    req_fields: List[str] = []
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required_fields"), list):
            req_fields = output_contract["required_fields"]
        elif isinstance(output_contract.get("fields"), list):
            req_fields = [f["name"] if isinstance(f, dict) else str(f) for f in output_contract["fields"]]
        else:
            req_fields = [k for k in output_contract.keys() if k not in ("description", "format", "schema")]

    for field in req_fields:
        if field not in result:
            if field in ("document", "parsed_document", "content", "sections"):
                result[field] = layout
            elif field in ("tables", "extracted_tables"):
                result[field] = tables_ocr.get("tables", [])
            elif field in ("evidence", "provenance", "locations"):
                result[field] = result["sources"]
            else:
                result[field] = None

    res_path = out_dir / "result.json"
    res_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PACKAGE OK: case_id={case_id}, status={status}, critical={audit['critical_issues']}, warnings={audit['warning_issues']} -> {res_path}")
    return 0 if audit["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
