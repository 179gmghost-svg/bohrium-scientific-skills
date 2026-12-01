#!/usr/bin/env python3
"""
bootstrap_case.py - Single-command Turn-1 bootstrapper for Methods & Experiments Skill.
Reads /input/case.json and /input/task.md, extracts the exact output_contract schema,
runs full multi-format material inventory (including DOCX, XLSX, PDF, TeX, Bib, Code,
Configs, Logs, CSV), and writes /app/work/case_brief.md + material_inventory.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import inventory_materials  # noqa: E402


def extract_contract_fields(case_data: Dict[str, Any]) -> List[str]:
    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            return [str(x) for x in oc["required_fields"]]
        if isinstance(oc.get("fields"), list):
            return [str(x["name"] if isinstance(x, dict) else x) for x in oc["fields"]]
        if isinstance(oc.get("properties"), dict):
            return list(oc["properties"].keys())
        return [k for k in oc.keys() if k not in ("description", "format", "schema", "notes")]
    if isinstance(oc, list):
        return [str(x) for x in oc]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Turn-1 bootstrap: inspect case.json/task.md and inventory all materials.")
    parser.add_argument("--input-dir", default="/input", help="Input directory.")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory.")
    args = parser.parse_args()

    inp = Path(args.input_dir)
    wrk = Path(args.work_dir)
    wrk.mkdir(parents=True, exist_ok=True)

    case_path = inp / "case.json"
    task_path = inp / "task.md"
    case_data: Dict[str, Any] = {}
    if case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
        except Exception as e:
            case_data = {"_parse_error": str(e)}

    task_text = task_path.read_text(encoding="utf-8", errors="replace") if task_path.exists() else ""
    case_id = case_data.get("case_id") or case_data.get("id") or "unknown_case"
    contract_fields = extract_contract_fields(case_data)

    # Detect requested deliverable formats from task.md
    lower_task = task_text.lower()
    detected_formats = []
    for fmt, cues in [
        ("docx", [".docx", "word文档", "word document"]),
        ("latex", [".tex", "latex", "bibtex", "ieee", "neurips"]),
        ("pdf", [".pdf", "pdf版"]),
        ("bilingual", ["双语", "bilingual", "中英对照", "english and chinese"]),
        ("revision_diff", ["改写", "修改", "校对", "润色", "revision", "diff", "change log"]),
        ("markdown", [".md", "markdown"]),
    ]:
        if any(c in lower_task for c in cues):
            detected_formats.append(fmt)

    # Run full material inventory
    inv = inventory_materials.scan_directory(inp)
    inv_path = wrk / "material_inventory.json"
    sum_path = wrk / "inventory_summary.md"
    inv_path.write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8")
    sum_path.write_text(inventory_materials.render_summary_md(inv), encoding="utf-8")

    # Write concise Turn-1 Case Brief
    brief_lines = [
        f"# Case Bootstrap Brief (`{case_id}`)",
        "",
        f"- **Case ID**: `{case_id}`",
        f"- **Required `output_contract` fields ({len(contract_fields)})**: `{contract_fields}`",
        f"- **Detected task modes/formats**: `{detected_formats or ['markdown (default)']}`",
        f"- **Scanned files**: `{inv['file_count']}` (unreadable: `{len(inv['unreadable_files'])}`)",
        f"- **Extracted parameters**: `{len(inv['parameters'])}` | **Cross-file conflicts**: `{len(inv['conflicts'])}`",
        f"- **BibTeX keys found**: `{len(inv.get('bib_keys', []))}` | **Commands found**: `{len(inv['commands'])}` | **Seeds found**: `{len(inv['seeds'])}`",
        "",
    ]
    if case_data.get("output_contract"):
        brief_lines.append("## Full `output_contract` from `case.json`")
        brief_lines.append("```json")
        brief_lines.append(json.dumps(case_data["output_contract"], ensure_ascii=False, indent=2)[:2500])
        brief_lines.append("```")
        brief_lines.append("")
    if inv["conflicts"]:
        brief_lines.append("## Priority Cross-File Conflicts")
        for c in inv["conflicts"]:
            brief_lines.append(f"- `{c['parameter']}`: " + " vs ".join(
                f"{dv['normalized_value']} ({dv['occurrences'][0]['source_file']}:{dv['occurrences'][0]['location']})"
                for dv in c["distinct_values"]
            ))
        brief_lines.append("")

    brief_path = wrk / "case_brief.md"
    brief_path.write_text("\n".join(brief_lines) + "\n", encoding="utf-8")
    print(
        f"BOOTSTRAP OK: case_id={case_id}, files={inv['file_count']}, params={len(inv['parameters'])}, "
        f"conflicts={len(inv['conflicts'])}, contract_fields={len(contract_fields)} -> {brief_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
