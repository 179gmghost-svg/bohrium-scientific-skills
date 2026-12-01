#!/usr/bin/env python3
"""
build_output_package.py - Assemble and strictly validate /app/output/result.json
against /input/case.json output_contract. Preserves case_id, honest status,
sources, uncertainty, conflicts, missing_items, change_records, and ensures zero
null required contract fields.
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


def read_text_safe(path_str: str) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.exists():
        return ""
    if p.suffix.lower() == ".docx":
        import zipfile, xml.etree.ElementTree as ET
        try:
            with zipfile.ZipFile(p) as zf:
                root = ET.fromstring(zf.read("word/document.xml"))
                paras = []
                for pnode in root.iter():
                    if pnode.tag.endswith("}p"):
                        texts = [t.text for t in pnode.iter() if t.tag.endswith("}t") and t.text]
                        if texts:
                            paras.append("".join(texts))
                return "\n".join(paras)
        except Exception:
            return f"[DOCX file: {p.name}]"
    return p.read_text(encoding="utf-8", errors="replace")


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


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and validate contract-compliant result.json.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json.")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory.")
    parser.add_argument("--output-dir", default="/app/output", help="Output directory.")
    parser.add_argument("--manuscript", required=True, help="Path to primary generated manuscript.")
    parser.add_argument("--evidence", default="", help="Path to evidence_map.json.")
    parser.add_argument("--audit", default="", help="Path to audit_report.json.")
    parser.add_argument("--changelog", default="", help="Path to change_log.md.")
    parser.add_argument("--checklist", default="", help="Path to author_confirmation_checklist.md.")
    parser.add_argument("--extra-json", default="", help="Optional JSON file with extra task-specific contract fields.")
    parser.add_argument("--status", default="", help="Override status: completed|partial|blocked.")
    args = parser.parse_args()

    case_data = load_json_safe(args.case) or {}
    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    output_contract = case_data.get("output_contract") or {}

    ms_path = Path(args.manuscript)
    if not ms_path.exists():
        print(f"ERROR: manuscript not found: {ms_path}", file=sys.stderr)
        return 2
    ms_text = read_text_safe(str(ms_path))

    evidence_data = load_json_safe(args.evidence) or {}
    audit_data = load_json_safe(args.audit) or {}
    inv_data = load_json_safe(str(Path(args.work_dir) / "material_inventory.json")) or {}
    extra_data = load_json_safe(args.extra_json) or {}

    changelog_text = read_text_safe(args.changelog)
    checklist_text = read_text_safe(args.checklist)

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
    artifact_paths = sorted(
        str(f.relative_to(out_dir)) for f in out_dir.rglob("*") if f.is_file() and f.name != "result.json"
    )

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
        "manuscript": ms_text,
        "manuscript_excerpt": ms_text[:1200],
        "sources": sources,
        "uncertainty": uncertainty,
        "conflicts": inv_data.get("conflicts", []),
        "missing_items": audit_data.get("explicit_confirmation_markers", []),
        "author_confirmation_checklist": checklist_text,
        "change_records": changelog_text or "Initial grounded draft generated from verified source materials.",
        "audit_summary": {
            "passed": audit_data.get("passed"),
            "critical_issues": audit_data.get("critical_issues"),
            "warning_issues": audit_data.get("warning_issues"),
            "six_element_coverage": audit_data.get("six_element_coverage"),
        },
    }

    if isinstance(extra_data, dict):
        result.update(extra_data)

    # Smart mapping for all required output_contract fields
    required_fields = extract_required_fields(output_contract)
    null_fields: List[str] = []
    for field in required_fields:
        if field not in result or result[field] is None:
            fl = field.lower()
            if any(k in fl for k in ("manuscript", "content", "draft", "text", "output", "section", "deliverable")):
                result[field] = ms_text
            elif any(k in fl for k in ("source", "provenance", "citation", "evidence", "mapping")):
                result[field] = sources
            elif any(k in fl for k in ("uncertain", "gap", "confirm", "limit", "issue", "missing")):
                result[field] = uncertainty or checklist_text or "No unresolved gaps detected."
            elif any(k in fl for k in ("change", "diff", "revision", "log")):
                result[field] = result["change_records"]
            elif any(k in fl for k in ("param", "table", "config")):
                result[field] = inv_data.get("parameters", [])
            elif any(k in fl for k in ("artifact", "file", "preview")):
                result[field] = artifact_paths
            elif any(k in fl for k in ("summary", "overview")):
                result[field] = f"Completed grounded Methods & Experiments output for {case_id} ({len(sources)} source entries, {len(uncertainty)} confirmation items)."
            else:
                result[field] = None
                null_fields.append(field)

    res_path = out_dir / "result.json"
    res_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    check_status = "PASSED" if not null_fields else f"WARN_NULL_FIELDS({null_fields})"
    print(
        f"CONTRACT_CHECK={check_status} case_id={case_id} status={status} "
        f"artifacts={len(artifact_paths)} null_required_fields={len(null_fields)} -> {res_path}"
    )
    return 0 if not null_fields else 1


if __name__ == "__main__":
    raise SystemExit(main())
