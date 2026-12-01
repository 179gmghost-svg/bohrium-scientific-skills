#!/usr/bin/env python3
"""
check_consistency.py - Three-way consistency, zero-hallucination, and six-element
coverage auditor for Methods & Experiments manuscripts.

Compares:
  1. Generated manuscript (prose + Markdown/LaTeX parameter tables)
  2. Source material inventory (material_inventory.json)
  3. Optional evidence map (evidence_map.json)

Detects:
  - PROSE_TABLE_MISMATCH: parameter value in prose disagrees with parameter table
  - UNGROUNDED_VALUE: key parameter value in manuscript not found in source inventory
  - UNDISCLOSED_CONFLICT: cross-file source conflict omitted from manuscript
  - MISSING_ELEMENT: one of the six required Methods & Experiments dimensions missing
  - GENERIC_LIMITATION: boilerplate limitation phrases without concrete failure scenarios
  - INVALID_SOURCE_REF: cited file path does not exist in scanned inventory
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

PARAM_ALIASES = {
    "lr": "learning_rate",
    "learning rate": "learning_rate",
    "learning_rate": "learning_rate",
    "学习率": "learning_rate",
    "batch size": "batch_size",
    "batch_size": "batch_size",
    "批大小": "batch_size",
    "批次大小": "batch_size",
    "epochs": "epochs",
    "epoch": "epochs",
    "num_epochs": "epochs",
    "训练轮数": "epochs",
    "轮次": "epochs",
    "seed": "random_seed",
    "random seed": "random_seed",
    "random_seed": "random_seed",
    "随机种子": "random_seed",
    "weight decay": "weight_decay",
    "weight_decay": "weight_decay",
    "权重衰减": "weight_decay",
    "dropout": "dropout",
    "optimizer": "optimizer",
    "优化器": "optimizer",
    "lr_scheduler": "lr_scheduler",
    "scheduler": "lr_scheduler",
    "warmup_steps": "warmup_steps",
    "warmup steps": "warmup_steps",
    "max_seq_length": "max_seq_length",
    "max_length": "max_seq_length",
    "temperature": "temperature",
}

SIX_ELEMENTS_SIGNALS: Dict[str, List[str]] = {
    "method_steps": [
        "方法步骤", "流程", "算法", "步骤", "method", "procedure", "pipeline", "workflow", "algorithm", "step 1"
    ],
    "experimental_setup": [
        "实验设置", "硬件", "环境", "随机种子", "重复次数", "experimental setup", "implementation", "hardware", "environment", "seed", "gpu"
    ],
    "parameters_and_sources": [
        "参数表", "参数", "超参数", "来源", "取值", "parameter", "hyperparameter", "provenance", "source"
    ],
    "datasets_and_splits": [
        "数据集", "划分", "训练集", "验证集", "测试集", "预处理", "dataset", "split", "train", "validation", "test", "preprocessing"
    ],
    "baselines_and_comparisons": [
        "对照", "基线", "评价指标", "统计", "baseline", "comparison", "metric", "ablation", "budget"
    ],
    "reproducibility_and_limitations": [
        "复现", "限制", "局限", "失效", "适用范围", "reproducib", "limitation", "failure", "scope", "boundary"
    ],
}

GENERIC_LIMITATION_PATTERNS = [
    r"future work will explore more datasets",
    r"we leave .* for future work",
    r"未来将探索更多数据集",
    r"有待进一步研究",
    r"存在一定局限性",
]


def normalize_num(val: str) -> str:
    s = val.strip().strip("`*'\"(),;")
    if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s):
        try:
            f = float(s)
            if f.is_integer() and abs(f) < 1e12:
                return str(int(f))
            return f"{f:.10g}"
        except Exception:
            pass
    return s.lower()


def extract_markdown_table_params(text: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    lines = text.splitlines()
    for idx, line in enumerate(lines, 1):
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if all(re.fullmatch(r"[-:\s]+", c) for c in cells):
            continue
        first_l = cells[0].lower().strip("`* ")
        if first_l in ("参数", "参数名", "parameter", "name", "metric", "要素", "项目"):
            continue
        canon = PARAM_ALIASES.get(first_l)
        if not canon:
            for k, v in PARAM_ALIASES.items():
                if k in first_l:
                    canon = v
                    break
        if canon:
            rows.append({
                "canonical_name": canon,
                "raw_name": cells[0],
                "raw_value": cells[1],
                "normalized_value": normalize_num(cells[1]),
                "source_cell": cells[-1] if len(cells) >= 3 else "",
                "line": idx,
            })
    return rows


def extract_prose_params(text: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    patterns = [
        (r"(?:learning\s*rate|lr|学习率)\s*(?:of|is|=|:|为|设为)?\s*`?([0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?)`?", "learning_rate"),
        (r"(?:batch\s*size|批大小|批次大小)\s*(?:of|is|=|:|为|设为)?\s*`?(\d+)`?", "batch_size"),
        (r"(?:num_epochs|max_epochs|epochs|训练轮数)\s*(?:of|is|=|:|为|设为)?\s*`?(\d+)`?", "epochs"),
        (r"(?:random\s*seed|seed|随机种子)\s*(?:of|is|=|:|为|设为)?\s*`?(\d+)`?", "random_seed"),
        (r"(?:weight\s*decay|权重衰减)\s*(?:of|is|=|:|为|设为)?\s*`?([0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?)`?", "weight_decay"),
        (r"(?:dropout(?:\s*rate)?)\s*(?:of|is|=|:|为|设为)?\s*`?([0-9]*\.[0-9]+)`?", "dropout"),
    ]
    for lineno, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("|"):
            continue
        for pat, canon in patterns:
            for m in re.finditer(pat, line, re.IGNORECASE):
                val = m.group(1)
                found.append({
                    "canonical_name": canon,
                    "raw_value": val,
                    "normalized_value": normalize_num(val),
                    "line": lineno,
                    "snippet": line.strip()[:140],
                })
    return found



def read_manuscript_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        import zipfile, xml.etree.ElementTree as ET
        with zipfile.ZipFile(path) as zf:
            root = ET.fromstring(zf.read("word/document.xml"))
            paras = []
            for pnode in root.iter():
                if pnode.tag.endswith("}p"):
                    texts = [t.text for t in pnode.iter() if t.tag.endswith("}t") and t.text]
                    if texts:
                        paras.append("".join(texts))
            return "\n".join(paras)
    return path.read_text(encoding="utf-8")


def run_audit(
    manuscript_text: str,
    inventory: Dict[str, Any],
    evidence: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []

    # Build source value index from inventory
    inv_values: Dict[str, Set[str]] = defaultdict(set)
    for p in inventory.get("parameters", []):
        canon = p.get("canonical_name", "")
        if canon:
            inv_values[canon].add(normalize_num(str(p.get("value", ""))))
    known_files: Set[str] = {f["path"] for f in inventory.get("files", [])}
    known_basenames: Set[str] = {Path(p).name for p in known_files}

    table_params = extract_markdown_table_params(manuscript_text)
    prose_params = extract_prose_params(manuscript_text)

    # 1. Prose vs Table alignment
    table_by_canon: Dict[str, Set[str]] = defaultdict(set)
    for tp in table_params:
        if tp["normalized_value"] and not any(tok in tp["raw_value"] for tok in ("待确认", "CONFIRM", "N/A", "未知", "冲突")):
            table_by_canon[tp["canonical_name"]].add(tp["normalized_value"])

    for pp in prose_params:
        canon = pp["canonical_name"]
        if canon in table_by_canon and pp["normalized_value"] not in table_by_canon[canon]:
            issues.append({
                "severity": "critical",
                "code": "PROSE_TABLE_MISMATCH",
                "parameter": canon,
                "message": (
                    f"Prose line {pp['line']} states {canon}={pp['raw_value']} "
                    f"but parameter table lists {sorted(table_by_canon[canon])}."
                ),
            })

    # 2. Zero-hallucination check against inventory
    for src_kind, plist in [("table", table_params), ("prose", prose_params)]:
        for item in plist:
            canon = item["canonical_name"]
            nv = item["normalized_value"]
            if not nv or any(tok in item["raw_value"] for tok in ("待确认", "CONFIRM", "未知", "缺失", "N/A")):
                continue
            if canon in inv_values and nv not in inv_values[canon]:
                # Allow multi-value cells like "1e-4 / 3e-4 (conflict)" if all numbers are in inv_values
                nums = re.findall(r"[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?", item["raw_value"], re.IGNORECASE)
                if nums and all(normalize_num(n) in inv_values[canon] for n in nums):
                    continue
                issues.append({
                    "severity": "critical",
                    "code": "UNGROUNDED_VALUE",
                    "parameter": canon,
                    "message": (
                        f"{src_kind} line {item['line']} gives {canon}={item['raw_value']}, "
                        f"which is not present in source inventory values {sorted(inv_values[canon])}."
                    ),
                })

    # 3. Cross-file conflict disclosure check
    lower_ms = manuscript_text.lower()
    ms_normalized_nums = {
        normalize_num(tok)
        for tok in re.findall(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", manuscript_text)
    }
    for conflict in inventory.get("conflicts", []):
        param = conflict["parameter"]
        vals = [dv["normalized_value"] for dv in conflict["distinct_values"]]
        disclosed = any(w in lower_ms for w in ("冲突", "conflict", "不一致", "discrepancy", "待作者确认", "confirmation"))
        vals_present = sum(1 for v in vals if (v in lower_ms or v in ms_normalized_nums))
        if not (disclosed and vals_present >= 2):
            issues.append({
                "severity": "critical",
                "code": "UNDISCLOSED_CONFLICT",
                "parameter": param,
                "message": (
                    f"Source conflict on '{param}' (values: {vals}) is not explicitly disclosed "
                    f"with both values in the manuscript."
                ),
            })

    # 4. Six-element coverage check
    element_coverage: Dict[str, bool] = {}
    for elem, keywords in SIX_ELEMENTS_SIGNALS.items():
        hits = sum(1 for kw in keywords if kw.lower() in lower_ms)
        covered = (hits >= 2) or (elem == "parameters_and_sources" and len(table_params) >= 1)
        element_coverage[elem] = covered
        if not covered:
            issues.append({
                "severity": "warning",
                "code": "MISSING_ELEMENT",
                "parameter": elem,
                "message": f"Six-element check: '{elem}' appears under-covered (keyword hits={hits}).",
            })

    # 5. Generic limitation boilerplate check
    for pat in GENERIC_LIMITATION_PATTERNS:
        if re.search(pat, manuscript_text, re.IGNORECASE):
            issues.append({
                "severity": "warning",
                "code": "GENERIC_LIMITATION",
                "parameter": "limitations",
                "message": f"Detected generic limitation phrase matching /{pat}/; replace with specific failure scenario.",
            })

    # 6. Evidence map file reference check
    if evidence:
        entries = evidence.get("entries", evidence if isinstance(evidence, list) else [])
        if isinstance(entries, list):
            for idx, ent in enumerate(entries):
                sf = ent.get("source_file", "") if isinstance(ent, dict) else ""
                if sf and sf not in known_files and Path(sf).name not in known_basenames:
                    issues.append({
                        "severity": "critical",
                        "code": "INVALID_SOURCE_REF",
                        "parameter": f"evidence[{idx}]",
                        "message": f"Evidence entry references '{sf}', which was not found in scanned input files.",
                    })


    # 7. LaTeX citation verification against discovered .bib keys (when .bib files exist)
    known_bib = set(inventory.get("bib_keys", []))
    if known_bib:
        cited_keys = []
        for grp in re.findall(r"\\cite[a-zA-Z*]*\{([^}]+)\}", manuscript_text):
            for k in grp.split(","):
                if k.strip():
                    cited_keys.append(k.strip())
        for ck in sorted(set(cited_keys)):
            if ck not in known_bib:
                issues.append({
                    "severity": "critical",
                    "code": "INVALID_CITATION",
                    "parameter": ck,
                    "message": f"Citation key '{ck}' not found in any scanned .bib file.",
                })

    confirm_markers = re.findall(r"\[(?:待作者确认|AUTHOR CONFIRMATION NEEDED|MISSING|NEEDS_CONFIRMATION)[^\]]*\]", manuscript_text)

    critical_count = sum(1 for i in issues if i["severity"] == "critical")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")

    return {
        "passed": critical_count == 0,
        "critical_issues": critical_count,
        "warning_issues": warning_count,
        "six_element_coverage": element_coverage,
        "table_param_count": len(table_params),
        "prose_param_count": len(prose_params),
        "explicit_confirmation_markers": confirm_markers,
        "issues": issues,
    }


def render_checklist_md(audit: Dict[str, Any], inventory: Dict[str, Any]) -> str:
    lines = [
        "# 作者确认与缺口核查清单（Author Confirmation Checklist）",
        "",
        "以下条目由自动化一致性审计生成，请作者在定稿前逐项确认（未确认前不擅自补数）：",
        "",
    ]
    if inventory.get("conflicts"):
        lines.append("## 1. 多源配置冲突（需裁决最终生效值）")
        for idx, c in enumerate(inventory["conflicts"], 1):
            vals_desc = "; ".join(
                f"`{dv['normalized_value']}` (见 {', '.join(o['source_file'] + ':' + o['location'] for o in dv['occurrences'][:3])})"
                for dv in c["distinct_values"]
            )
            lines.append(f"- [ ] **CONF-{idx:02d}｜{c['parameter']}**：多份材料取值不一致——{vals_desc}。请确认论文最终报告值及原因。")
        lines.append("")

    if audit.get("explicit_confirmation_markers"):
        lines.append("## 2. 正文显式标注的待确认项")
        for idx, m in enumerate(audit["explicit_confirmation_markers"], 1):
            lines.append(f"- [ ] **GAP-{idx:02d}**：{m}")
        lines.append("")

    if inventory.get("unreadable_files"):
        lines.append("## 3. 不可读或受限文件")
        for u in inventory["unreadable_files"]:
            lines.append(f"- [ ] `{u['path']}` 无法读取（原因：`{u['reason']}`），请确认是否包含关键实验参数。")
        lines.append("")

    if audit.get("issues"):
        lines.append("## 4. 审计脚本检出项")
        for iss in audit["issues"]:
            lines.append(f"- [{iss['severity'].upper()}] `{iss['code']}` ({iss['parameter']}): {iss['message']}")
        lines.append("")

    if not any([inventory.get("conflicts"), audit.get("explicit_confirmation_markers"), inventory.get("unreadable_files"), audit.get("issues")]):
        lines.append("- 当前无未决冲突或待确认缺口。")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Methods & Experiments manuscript consistency.")
    parser.add_argument("--manuscript", required=True, help="Path to generated manuscript (.md or .tex).")
    parser.add_argument("--inventory", required=True, help="Path to material_inventory.json.")
    parser.add_argument("--evidence", default="", help="Optional path to evidence_map.json.")
    parser.add_argument("--out", required=True, help="Path to write audit_report.json.")
    parser.add_argument("--checklist-out", default="", help="Optional path to write author_confirmation_checklist.md.")
    args = parser.parse_args()

    ms_text = read_manuscript_text(Path(args.manuscript))
    inv = json.loads(Path(args.inventory).read_text(encoding="utf-8"))
    ev = json.loads(Path(args.evidence).read_text(encoding="utf-8")) if args.evidence and Path(args.evidence).exists() else None

    audit = run_audit(ms_text, inv, ev)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.checklist_out:
        ck_path = Path(args.checklist_out)
        ck_path.parent.mkdir(parents=True, exist_ok=True)
        ck_path.write_text(render_checklist_md(audit, inv), encoding="utf-8")

    print(
        f"AUDIT {'PASSED' if audit['passed'] else 'FAILED'}: "
        f"critical={audit['critical_issues']}, warnings={audit['warning_issues']}, "
        f"confirm_markers={len(audit['explicit_confirmation_markers'])} -> {out_path}"
    )
    return 0 if audit["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
