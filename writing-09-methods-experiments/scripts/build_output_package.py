#!/usr/bin/env python3
"""
build_output_package.py - Assemble and validate /app/output/result.json conforming
to /input/case.json output_contract, preserving case_id, honest status, sources,
uncertainty, conflicts, and change records.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List


def load_json_safe(path_str: str) -> Any:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build contract-compliant result.json for Methods & Experiments Skill.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json.")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory.")
    parser.add_argument("--output-dir", default="/app/output", help="Output directory.")
    parser.add_argument("--manuscript", required=True, help="Path to primary generated manuscript.")
    parser.add_argument("--evidence", default="", help="Path to evidence_map.json.")
    parser.add_argument("--audit", default="", help="Path to audit_report.json.")
    parser.add_argument("--changelog", default="", help="Path to change_log.md.")
    parser.add_argument("--status", default="", help="Override status: completed|partial|blocked.")
    args = parser.parse_args()

    case_data = load_json_safe(args.case) or {}
    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    output_contract = case_data.get("output_contract") or {}

    ms_path = Path(args.manuscript)
    if not ms_path.exists():
        print(f"ERROR: manuscript not found: {ms_path}", file=sys.stderr)
        return 2
    ms_text = ms_path.read_text(encoding="utf-8")

    evidence_data = load_json_safe(args.evidence) or {}
    audit_data = load_json_safe(args.audit) or {}
    inv_data = load_json_safe(str(Path(args.work_dir) / "material_inventory.json")) or {}

    changelog_text = ""
    if args.changelog and Path(args.changelog).exists():
        changelog_text = Path(args.changelog).read_text(encoding="utf-8")

    # Determine honest status
    if args.status:
        status = args.status
    elif audit_data and not audit_data.get("passed", True):
        status = "partial"
    elif inv_data.get("unreadable_files") or inv_data.get("conflicts") or audit_data.get("explicit_confirmation_markers"):
        status = "completed_with_confirmations"
    else:
        status = "completed"

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    artifact_paths: List[str] = []
    for f in sorted(out_dir.rglob("*")):
        if f.is_file() and f.name != "result.json":
            artifact_paths.append(str(f.relative_to(out_dir)))

    sources = evidence_data.get("entries", []) if isinstance(evidence_data, dict) else evidence_data
    if not sources and inv_data.get("files"):
        sources = [{"source_file": f["path"], "sha256_16": f.get("sha256_16", "")} for f in inv_data["files"]]

    uncertainty: List[Dict[str, Any]] = []
    for c in inv_data.get("conflicts", []):
        uncertainty.append({"type": "config_conflict", "parameter": c["parameter"], "detail": c["distinct_values"]})
    for u in inv_data.get("unreadable_files", []):
        uncertainty.append({"type": "unreadable_file", "path": u["path"], "reason": u["reason"]})
    for m in audit_data.get("explicit_confirmation_markers", []):
        uncertainty.append({"type": "author_confirmation_needed", "marker": m})

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "primary_artifact": str(ms_path.relative_to(out_dir)) if ms_path.is_relative_to(out_dir) else str(ms_path),
        "artifacts": artifact_paths,
        "manuscript_excerpt": ms_text[:1000],
        "sources": sources,
        "uncertainty": uncertainty,
        "conflicts": inv_data.get("conflicts", []),
        "missing_items": audit_data.get("explicit_confirmation_markers", []),
        "change_records": changelog_text or "Initial grounded draft generated from source materials.",
        "audit_summary": {
            "passed": audit_data.get("passed"),
            "critical_issues": audit_data.get("critical_issues"),
            "warning_issues": audit_data.get("warning_issues"),
            "six_element_coverage": audit_data.get("six_element_coverage"),
        },
    }

    # Ensure every required field declared in case.json output_contract is present
    required_fields: List[str] = []
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required_fields"), list):
            required_fields = output_contract["required_fields"]
        elif isinstance(output_contract.get("fields"), list):
            required_fields = [f["name"] if isinstance(f, dict) else str(f) for f in output_contract["fields"]]
        else:
            required_fields = [k for k in output_contract.keys() if k not in ("description", "format", "schema")]

    for field in required_fields:
        if field not in result:
            # Map common contract aliases cleanly
            if field in ("manuscript", "content", "draft", "text", "output"):
                result[field] = ms_text
            elif field in ("provenance", "citations", "evidence", "source_mapping"):
                result[field] = sources
            elif field in ("limitations", "gaps", "author_confirmations"):
                result[field] = uncertainty
            elif field in ("changes", "diff", "revision_log"):
                result[field] = result["change_records"]
            else:
                result[field] = None

    result_path = out_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: wrote {result_path} (case_id={case_id}, status={status}, artifacts={len(artifact_paths)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
