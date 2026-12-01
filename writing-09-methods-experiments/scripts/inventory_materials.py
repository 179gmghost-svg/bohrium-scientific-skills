#!/usr/bin/env python3
"""
inventory_materials.py - Scan scientific project materials (code, configs, logs,
notes, drafts, CSVs, PDFs) and extract provenance-linked experimental facts,
parameters, environment specs, datasets, commands, seeds, and cross-file conflicts.

Zero mandatory external dependencies (Python 3.8+ stdlib only); gracefully uses
PyYAML / pypdf / pdftotext when available.
"""

from __future__ import annotations

import argparse
import ast
import configparser
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # type: ignore

try:
    import pypdf  # type: ignore
except ImportError:
    pypdf = None  # type: ignore


SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache",
    ".mypy_cache", ".ipynb_checkpoints", ".DS_Store"
}

TEXT_EXTENSIONS = {
    ".py", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".conf",
    ".sh", ".bash", ".zsh", ".log", ".txt", ".md", ".tex", ".bib",
    ".csv", ".tsv", ".r", ".R", ".jl", ".m", ".cpp", ".c", ".h", ".env"
}

# Canonical parameter alias map for cross-file conflict detection
PARAM_ALIASES: Dict[str, str] = {
    "lr": "learning_rate",
    "learning_rate": "learning_rate",
    "init_lr": "learning_rate",
    "base_lr": "learning_rate",
    "bs": "batch_size",
    "batch_size": "batch_size",
    "train_batch_size": "batch_size",
    "per_device_train_batch_size": "batch_size",
    "epochs": "epochs",
    "num_epochs": "epochs",
    "max_epochs": "epochs",
    "n_epochs": "epochs",
    "seed": "random_seed",
    "random_seed": "random_seed",
    "manual_seed": "random_seed",
    "random_state": "random_seed",
    "wd": "weight_decay",
    "weight_decay": "weight_decay",
    "dropout": "dropout",
    "dropout_rate": "dropout",
    "optimizer": "optimizer",
    "optim": "optimizer",
    "scheduler": "lr_scheduler",
    "lr_scheduler": "lr_scheduler",
    "warmup_steps": "warmup_steps",
    "warmup_ratio": "warmup_ratio",
    "max_seq_len": "max_seq_length",
    "max_seq_length": "max_seq_length",
    "max_length": "max_seq_length",
    "hidden_dim": "hidden_size",
    "hidden_size": "hidden_size",
    "num_layers": "num_layers",
    "n_layers": "num_layers",
    "num_heads": "num_heads",
    "n_heads": "num_heads",
    "temperature": "temperature",
    "top_p": "top_p",
    "grad_clip": "grad_clip",
    "max_grad_norm": "grad_clip",
    "gradient_accumulation_steps": "grad_accum_steps",
    "grad_accum_steps": "grad_accum_steps",
    "k_folds": "n_folds",
    "n_folds": "n_folds",
    "num_folds": "n_folds",
    "num_runs": "num_repeats",
    "n_repeats": "num_repeats",
    "repeats": "num_repeats",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def normalize_param_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw.strip().lower()).strip("_")
    leaf = cleaned.split("__")[-1]
    if leaf in PARAM_ALIASES:
        return PARAM_ALIASES[leaf]
    if cleaned in PARAM_ALIASES:
        return PARAM_ALIASES[cleaned]
    return cleaned


def normalize_value_for_compare(val: Any) -> str:
    if isinstance(val, bool):
        return str(val).lower()
    if isinstance(val, (int, float)):
        try:
            f = float(val)
            if f.is_integer() and abs(f) < 1e12:
                return str(int(f))
            return f"{f:.10g}"
        except Exception:
            return str(val)
    s = str(val).strip().strip("'\"")
    # Normalize scientific notation strings like 1e-4 vs 0.0001
    if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s):
        try:
            f = float(s)
            if f.is_integer() and abs(f) < 1e12:
                return str(int(f))
            return f"{f:.10g}"
        except Exception:
            pass
    return s.lower()


def flatten_dict(
    obj: Any, prefix: str = "", out: Optional[List[Tuple[str, Any]]] = None
) -> List[Tuple[str, Any]]:
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_path = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)):
                flatten_dict(v, key_path, out)
            else:
                out.append((key_path, v))
    elif isinstance(obj, list):
        if all(not isinstance(x, (dict, list)) for x in obj) and len(obj) <= 12:
            out.append((prefix, obj))
        else:
            for idx, item in enumerate(obj[:50]):
                flatten_dict(item, f"{prefix}[{idx}]", out)
    else:
        out.append((prefix, obj))
    return out


def fallback_parse_yaml(text: str) -> List[Tuple[str, str, int]]:
    """Simple line-based YAML key: value extractor with line numbers."""
    results: List[Tuple[str, str, int]] = []
    stack: List[Tuple[int, str]] = []
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", stripped)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        # strip inline comment
        if " #" in val:
            val = val.split(" #", 1)[0].strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if val == "" or val in ("|", ">", "|-", ">-"):
            stack.append((indent, key))
        else:
            full_key = ".".join([k for _, k in stack] + [key])
            results.append((full_key, val.strip("'\""), lineno))
    return results


def parse_python_file(rel_path: str, text: str) -> Dict[str, Any]:
    params: List[Dict[str, Any]] = []
    seeds: List[Dict[str, Any]] = []
    datasets: List[Dict[str, Any]] = []
    imports: List[str] = []

    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return {"params": params, "seeds": seeds, "datasets": datasets, "imports": imports, "parse_warning": f"SyntaxError: {e}"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module.split(".")[0])
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    name = target.id
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, (int, float, str, bool)):
                        if name.isupper() or normalize_param_name(name) in PARAM_ALIASES.values():
                            params.append({
                                "raw_name": name,
                                "canonical_name": normalize_param_name(name),
                                "value": node.value.value,
                                "source_file": rel_path,
                                "location": f"line {node.lineno}",
                                "source_type": "code_assign",
                            })
        elif isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            elif isinstance(node.func, ast.Name):
                func_name = node.func.id

            # argparse add_argument("--lr", default=1e-4)
            if func_name == "add_argument" and node.args:
                arg_names = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                default_val = None
                has_default = False
                for kw in node.keywords:
                    if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                        default_val = kw.value.value
                        has_default = True
                if arg_names and has_default:
                    raw = arg_names[-1].lstrip("-").replace("-", "_")
                    params.append({
                        "raw_name": raw,
                        "canonical_name": normalize_param_name(raw),
                        "value": default_val,
                        "source_file": rel_path,
                        "location": f"line {node.lineno}",
                        "source_type": "argparse_default",
                    })

            # Seed calls: manual_seed(42), seed(42), seed_everything(42)
            if "seed" in func_name.lower() and node.args:
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, int):
                    seeds.append({
                        "value": node.args[0].value,
                        "call": func_name,
                        "source_file": rel_path,
                        "location": f"line {node.lineno}",
                    })
                    params.append({
                        "raw_name": func_name,
                        "canonical_name": "random_seed",
                        "value": node.args[0].value,
                        "source_file": rel_path,
                        "location": f"line {node.lineno}",
                        "source_type": "code_seed_call",
                    })

            # Keyword args on optimizers / splits / models
            for kw in node.keywords:
                if kw.arg and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, (int, float, str, bool)):
                    canon = normalize_param_name(kw.arg)
                    if canon in PARAM_ALIASES.values() or kw.arg in ("test_size", "val_size", "train_size", "n_splits"):
                        params.append({
                            "raw_name": f"{func_name}.{kw.arg}" if func_name else kw.arg,
                            "canonical_name": canon,
                            "value": kw.value.value,
                            "source_file": rel_path,
                            "location": f"line {node.lineno}",
                            "source_type": "code_kwarg",
                        })

            if func_name in ("load_dataset", "read_csv", "read_parquet", "ImageFolder"):
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    datasets.append({
                        "name_or_path": node.args[0].value,
                        "loader": func_name,
                        "source_file": rel_path,
                        "location": f"line {node.lineno}",
                    })

    return {
        "params": params,
        "seeds": seeds,
        "datasets": datasets,
        "imports": sorted(set(imports)),
    }


def extract_text_signals(rel_path: str, text: str, source_type: str) -> Dict[str, Any]:
    """Extract parameters, hardware/software versions, datasets, commands, metrics from logs/md/tex/sh."""
    params: List[Dict[str, Any]] = []
    env_specs: List[Dict[str, Any]] = []
    commands: List[Dict[str, Any]] = []
    datasets: List[Dict[str, Any]] = []

    kv_pattern = re.compile(
        r"\b(learning_rate|lr|batch_size|bs|epochs|num_epochs|max_epochs|seed|random_seed|"
        r"weight_decay|dropout|optimizer|scheduler|lr_scheduler|warmup_steps|warmup_ratio|"
        r"max_seq_len|max_seq_length|hidden_size|hidden_dim|num_layers|num_heads|"
        r"temperature|top_p|grad_clip|max_grad_norm|n_folds|k_folds|num_runs|repeats)\b"
        r"\s*[:=]\s*([A-Za-z0-9_.+-]+)",
        re.IGNORECASE,
    )
    hw_pattern = re.compile(
        r"(NVIDIA\s+[A-Za-z0-9\s-]+(?:A100|H100|V100|RTX\s*\d{3,4}(?:\s*Ti)?|T4|L40S?|A6000|A10G?)|"
        r"PyTorch\s*v?[\d.]+|torch\s*==?\s*[\d.]+|Python\s*[\d.]+|CUDA\s*[\d.]+|"
        r"TensorFlow\s*[\d.]+|transformers\s*==?\s*[\d.]+|scikit-learn\s*[\d.]+|"
        r"Ubuntu\s*[\d.]+|AMD\s+EPYC[^\n,;]+|Intel\s+Xeon[^\n,;]+)",
        re.IGNORECASE,
    )
    split_pattern = re.compile(
        r"(\b\d{1,2}\s*[%/:]\s*\d{1,2}(?:\s*[%/:]\s*\d{1,2})?\b|\b\d+-fold\b|\btrain/val/test\b)",
        re.IGNORECASE,
    )

    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        for m in kv_pattern.finditer(s):
            raw_k, raw_v = m.group(1), m.group(2).rstrip(".,;)")
            params.append({
                "raw_name": raw_k,
                "canonical_name": normalize_param_name(raw_k),
                "value": raw_v,
                "source_file": rel_path,
                "location": f"line {lineno}",
                "source_type": source_type,
                "raw_snippet": s[:160],
            })
        for m in hw_pattern.finditer(s):
            env_specs.append({
                "spec": m.group(1).strip(),
                "source_file": rel_path,
                "location": f"line {lineno}",
            })
        if split_pattern.search(s) and any(w in s.lower() for w in ("split", "dataset", "train", "val", "test", "fold", "划分", "数据")):
            datasets.append({
                "snippet": s[:200],
                "source_file": rel_path,
                "location": f"line {lineno}",
            })
        if source_type == "shell_script" and not s.startswith("#"):
            if any(tok in s for tok in ("python", "torchrun", "accelerate", "bash ", "pytest", "make ", "Rscript", "julia")):
                commands.append({
                    "command": s[:300],
                    "source_file": rel_path,
                    "location": f"line {lineno}",
                })

    return {
        "params": params,
        "env_specs": env_specs,
        "commands": commands,
        "datasets": datasets,
    }


def extract_pdf_text_safe(path: Path) -> Tuple[Optional[str], Optional[str]]:
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(str(path))
            if reader.is_encrypted:
                return None, "encrypted_pdf"
            pages = [(p.extract_text() or "") for p in reader.pages[:40]]
            return "\n".join(pages), None
        except Exception as e:
            return None, f"pypdf_error: {e}"
    if shutil.which("pdftotext"):
        try:
            res = subprocess.run(
                ["pdftotext", str(path), "-"],
                capture_output=True, text=True, timeout=30, check=False
            )
            if res.returncode == 0:
                return res.stdout, None
            return None, f"pdftotext_rc_{res.returncode}"
        except Exception as e:
            return None, f"pdftotext_error: {e}"
    return None, "no_pdf_extractor_available"



def extract_docx_text_stdlib(path: Path) -> Tuple[Optional[str], Optional[str]]:
    import zipfile, xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(path) as zf:
            if "word/document.xml" not in zf.namelist():
                return None, "missing_word_document_xml"
            root = ET.fromstring(zf.read("word/document.xml"))
            paras = []
            for pnode in root.iter():
                if pnode.tag.endswith("}p"):
                    texts = [t.text for t in pnode.iter() if t.tag.endswith("}t") and t.text]
                    if texts:
                        paras.append("".join(texts))
            return "\n".join(paras), None
    except Exception as e:
        return None, f"docx_error: {e}"


def extract_xlsx_text_stdlib(path: Path) -> Tuple[Optional[str], Optional[str]]:
    import zipfile, xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(path) as zf:
            shared = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si"):
                        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
            lines = []
            for name in sorted(zf.namelist()):
                if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
                    root = ET.fromstring(zf.read(name))
                    for row in root.iter():
                        if row.tag.endswith("}row"):
                            vals = []
                            for c in row:
                                if not c.tag.endswith("}c"):
                                    continue
                                ctype = c.attrib.get("t", "")
                                vnode = next((ch for ch in c if ch.tag.endswith("}v")), None)
                                if vnode is not None and vnode.text is not None:
                                    if ctype == "s" and vnode.text.isdigit() and int(vnode.text) < len(shared):
                                        vals.append(shared[int(vnode.text)])
                                    else:
                                        vals.append(vnode.text)
                            if vals:
                                lines.append(", ".join(vals))
            return "\n".join(lines), None
    except Exception as e:
        return None, f"xlsx_error: {e}"


def extract_bib_keys(text: str) -> List[str]:
    return sorted(set(re.findall(r"@[A-Za-z]+\s*\{\s*([^,\s]+)\s*,", text)))


def collect_numeric_tokens(text: str) -> set:
    return {
        normalize_value_for_compare(tok)
        for tok in re.findall(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", text)
    }


def detect_conflicts(all_params: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_canon: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in all_params:
        canon = p.get("canonical_name", "")
        if canon in PARAM_ALIASES.values():
            by_canon[canon].append(p)

    conflicts: List[Dict[str, Any]] = []
    for canon, items in sorted(by_canon.items()):
        val_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for it in items:
            norm_v = normalize_value_for_compare(it["value"])
            if norm_v in ("", "none", "null", "auto"):
                continue
            val_groups[norm_v].append(it)
        if len(val_groups) > 1:
            conflicts.append({
                "parameter": canon,
                "distinct_values": [
                    {
                        "normalized_value": nv,
                        "occurrences": [
                            {
                                "raw_value": o["value"],
                                "source_file": o["source_file"],
                                "location": o["location"],
                                "source_type": o.get("source_type", "unknown"),
                            }
                            for o in occs
                        ],
                    }
                    for nv, occs in val_groups.items()
                ],
                "resolution_guidance": (
                    "Prefer actual execution log over static config over prose draft; "
                    "disclose both values explicitly and ask author to confirm."
                ),
            })
    return conflicts


def scan_directory(input_dir: Path) -> Dict[str, Any]:
    files_meta: List[Dict[str, Any]] = []
    unreadable_files: List[Dict[str, Any]] = []
    all_params: List[Dict[str, Any]] = []
    all_env: List[Dict[str, Any]] = []
    all_datasets: List[Dict[str, Any]] = []
    all_commands: List[Dict[str, Any]] = []
    all_seeds: List[Dict[str, Any]] = []
    all_imports: set[str] = set()
    all_bib_keys: set[str] = set()
    all_source_numbers: set[str] = set()

    for root, dirs, filenames in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = Path(root) / fname
            rel_path = str(fpath.relative_to(input_dir))
            ext = fpath.suffix.lower()
            size = fpath.stat().st_size

            meta: Dict[str, Any] = {
                "path": rel_path,
                "ext": ext,
                "size_bytes": size,
                "sha256_16": sha256_file(fpath),
                "status": "indexed",
            }

            if ext == ".pdf":
                pdf_text, err = extract_pdf_text_safe(fpath)
                if err:
                    meta["status"] = "unreadable"
                    meta["error"] = err
                    unreadable_files.append({"path": rel_path, "reason": err})
                else:
                    sig = extract_text_signals(rel_path, pdf_text or "", "pdf_text")
                    all_params.extend(sig["params"])
                    all_env.extend(sig["env_specs"])
                    all_datasets.extend(sig["datasets"])
                    meta["char_count"] = len(pdf_text or "")
                    all_source_numbers.update(collect_numeric_tokens(pdf_text or ""))
                files_meta.append(meta)
                continue
            if ext in (".docx", ".xlsx"):
                doc_text, err = extract_docx_text_stdlib(fpath) if ext == ".docx" else extract_xlsx_text_stdlib(fpath)
                if err:
                    meta["status"] = "unreadable"
                    meta["error"] = err
                    unreadable_files.append({"path": rel_path, "reason": err})
                else:
                    sig = extract_text_signals(rel_path, doc_text or "", ext.lstrip(".") + "_text")
                    all_params.extend(sig["params"])
                    all_env.extend(sig["env_specs"])
                    all_datasets.extend(sig["datasets"])
                    all_source_numbers.update(collect_numeric_tokens(doc_text or ""))
                    meta["char_count"] = len(doc_text or "")
                files_meta.append(meta)
                continue

            if ext not in TEXT_EXTENSIONS and size > 2_000_000:
                meta["status"] = "skipped_large_binary"
                files_meta.append(meta)
                continue

            try:
                text = fpath.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                try:
                    text = fpath.read_text(encoding="latin-1")
                    meta["encoding_warning"] = "fallback_latin1"
                except Exception as e:
                    meta["status"] = "unreadable"
                    meta["error"] = str(e)
                    unreadable_files.append({"path": rel_path, "reason": str(e)})
                    files_meta.append(meta)
                    continue
            except Exception as e:
                meta["status"] = "unreadable"
                meta["error"] = str(e)
                unreadable_files.append({"path": rel_path, "reason": str(e)})
                files_meta.append(meta)
                continue

            meta["line_count"] = len(text.splitlines())
            all_source_numbers.update(collect_numeric_tokens(text))
            if ext == ".bib":
                all_bib_keys.update(extract_bib_keys(text))

            if ext == ".json":
                try:
                    data = json.loads(text)
                    for kpath, val in flatten_dict(data):
                        if isinstance(val, (int, float, str, bool)) and len(str(val)) <= 120:
                            all_params.append({
                                "raw_name": kpath,
                                "canonical_name": normalize_param_name(kpath.split(".")[-1]),
                                "value": val,
                                "source_file": rel_path,
                                "location": f"json::{kpath}",
                                "source_type": "json_config",
                            })
                except Exception as e:
                    meta["parse_warning"] = f"json_error: {e}"
            elif ext in (".yaml", ".yml"):
                if yaml is not None:
                    try:
                        data = yaml.safe_load(text)
                        if isinstance(data, (dict, list)):
                            for kpath, val in flatten_dict(data):
                                if isinstance(val, (int, float, str, bool)) and len(str(val)) <= 120:
                                    all_params.append({
                                        "raw_name": kpath,
                                        "canonical_name": normalize_param_name(kpath.split(".")[-1]),
                                        "value": val,
                                        "source_file": rel_path,
                                        "location": f"yaml::{kpath}",
                                        "source_type": "yaml_config",
                                    })
                    except Exception:
                        for kpath, val, ln in fallback_parse_yaml(text):
                            all_params.append({
                                "raw_name": kpath,
                                "canonical_name": normalize_param_name(kpath.split(".")[-1]),
                                "value": val,
                                "source_file": rel_path,
                                "location": f"line {ln}",
                                "source_type": "yaml_fallback",
                            })
                else:
                    for kpath, val, ln in fallback_parse_yaml(text):
                        all_params.append({
                            "raw_name": kpath,
                            "canonical_name": normalize_param_name(kpath.split(".")[-1]),
                            "value": val,
                            "source_file": rel_path,
                            "location": f"line {ln}",
                            "source_type": "yaml_fallback",
                        })
            elif ext == ".toml" and tomllib is not None:
                try:
                    data = tomllib.loads(text)
                    for kpath, val in flatten_dict(data):
                        if isinstance(val, (int, float, str, bool)) and len(str(val)) <= 120:
                            all_params.append({
                                "raw_name": kpath,
                                "canonical_name": normalize_param_name(kpath.split(".")[-1]),
                                "value": val,
                                "source_file": rel_path,
                                "location": f"toml::{kpath}",
                                "source_type": "toml_config",
                            })
                except Exception as e:
                    meta["parse_warning"] = f"toml_error: {e}"
            elif ext in (".ini", ".cfg", ".conf"):
                cp = configparser.ConfigParser()
                try:
                    cp.read_string(text)
                    for sec in cp.sections():
                        for k, v in cp.items(sec):
                            all_params.append({
                                "raw_name": f"{sec}.{k}",
                                "canonical_name": normalize_param_name(k),
                                "value": v,
                                "source_file": rel_path,
                                "location": f"ini::{sec}.{k}",
                                "source_type": "ini_config",
                            })
                except Exception as e:
                    meta["parse_warning"] = f"ini_error: {e}"
            elif ext == ".py":
                py_res = parse_python_file(rel_path, text)
                all_params.extend(py_res["params"])
                all_seeds.extend(py_res["seeds"])
                all_datasets.extend(py_res["datasets"])
                all_imports.update(py_res["imports"])
                if "parse_warning" in py_res:
                    meta["parse_warning"] = py_res["parse_warning"]
            elif ext in (".csv", ".tsv"):
                delim = "\t" if ext == ".tsv" else ","
                try:
                    rows = list(csv.reader(text.splitlines(), delimiter=delim))
                    if rows:
                        meta["csv_columns"] = rows[0][:30]
                        meta["csv_row_count"] = max(0, len(rows) - 1)
                        all_datasets.append({
                            "name_or_path": rel_path,
                            "columns": rows[0][:20],
                            "row_count": max(0, len(rows) - 1),
                            "source_file": rel_path,
                            "location": "line 1",
                        })
                except Exception as e:
                    meta["parse_warning"] = f"csv_error: {e}"
            elif ext in (".sh", ".bash", ".zsh"):
                sig = extract_text_signals(rel_path, text, "shell_script")
                all_params.extend(sig["params"])
                all_env.extend(sig["env_specs"])
                all_commands.extend(sig["commands"])
                all_datasets.extend(sig["datasets"])
            else:
                stype = "log" if ext == ".log" else "text_or_draft"
                sig = extract_text_signals(rel_path, text, stype)
                all_params.extend(sig["params"])
                all_env.extend(sig["env_specs"])
                all_datasets.extend(sig["datasets"])

            files_meta.append(meta)

    conflicts = detect_conflicts(all_params)

    return {
        "input_dir": str(input_dir),
        "file_count": len(files_meta),
        "files": files_meta,
        "unreadable_files": unreadable_files,
        "parameters": all_params,
        "conflicts": conflicts,
        "environment_signals": all_env,
        "datasets_signals": all_datasets,
        "commands": all_commands,
        "seeds": all_seeds,
        "python_imports": sorted(all_imports),
        "bib_keys": sorted(all_bib_keys),
        "source_numbers_sample_count": len(all_source_numbers),
        "source_numbers": sorted(all_source_numbers)[:2000],
    }


def render_summary_md(inv: Dict[str, Any]) -> str:
    lines = [
        "# Material Inventory Summary",
        "",
        f"- Scanned directory: `{inv['input_dir']}`",
        f"- Total files discovered: **{inv['file_count']}** (unreadable: **{len(inv['unreadable_files'])}**)",
        f"- Extracted parameter entries: **{len(inv['parameters'])}**",
        f"- Cross-file parameter conflicts detected: **{len(inv['conflicts'])}**",
        f"- Environment signals: **{len(inv['environment_signals'])}** | Dataset signals: **{len(inv['datasets_signals'])}** | Commands: **{len(inv['commands'])}**",
        "",
    ]
    if inv["conflicts"]:
        lines.append("## Detected Cross-File Conflicts (ACTION REQUIRED)")
        for c in inv["conflicts"]:
            lines.append(f"- **{c['parameter']}**:")
            for dv in c["distinct_values"]:
                srcs = ", ".join(f"`{o['source_file']} ({o['location']})`" for o in dv["occurrences"][:5])
                lines.append(f"  - `{dv['normalized_value']}` <- {srcs}")
        lines.append("")
    if inv["unreadable_files"]:
        lines.append("## Unreadable / Encrypted Files")
        for u in inv["unreadable_files"]:
            lines.append(f"- `{u['path']}`: {u['reason']}")
        lines.append("")
    lines.append("## Indexed Files")
    for f in inv["files"][:50]:
        lines.append(f"- `{f['path']}` ({f['ext'] or 'no-ext'}, {f['size_bytes']} B, status={f['status']})")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Inventory scientific materials and detect parameter conflicts.")
    parser.add_argument("--input-dir", required=True, help="Directory containing case input materials.")
    parser.add_argument("--out", required=True, help="Path to write material_inventory.json.")
    parser.add_argument("--summary", default="", help="Optional path to write markdown summary.")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    if not input_dir.exists():
        print(f"ERROR: input directory not found: {input_dir}", file=sys.stderr)
        return 2

    inv = scan_directory(input_dir)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.summary:
        sum_path = Path(args.summary)
        sum_path.parent.mkdir(parents=True, exist_ok=True)
        sum_path.write_text(render_summary_md(inv), encoding="utf-8")

    print(
        f"OK: scanned {inv['file_count']} files, {len(inv['parameters'])} params, "
        f"{len(inv['conflicts'])} conflicts, {len(inv['unreadable_files'])} unreadable -> {out_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
