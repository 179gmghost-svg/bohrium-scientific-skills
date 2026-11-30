# 最小调用示例（【示意示例 — 非正式测试案例】）

> 说明：本文件仅用于演示 Skill 的命令接口与输出结构，**并非**评测平台的正式测试案例或预制答案。

## 1. 示意输入

- `/tmp/demo_reading/paper.pdf`：一份 3 页合成科研 PDF，包含：
  - 第 1 页：通栏标题与摘要 + 双栏正文（含行尾断词与编号公式 `(1)`）+ 重复页眉页脚；
  - 第 2 页：双栏正文 + 三线表/网格实验结果表 + 图表题注；
  - 第 3 页：纯图像扫描页（无文字层，测试自动 OCR 降级）。

## 2. 标准调用命令

```bash
# 1) 预检版式、分栏、乱码率与扫描页
python3 scripts/pdf_preflight.py \
  --pdf /tmp/demo_reading/paper.pdf \
  --out /app/work/preflight.json

# 2) 通栏分带 + 多栏阅读顺序还原 + 章节/公式/题注抽取
python3 scripts/parse_layout.py \
  --pdf /tmp/demo_reading/paper.pdf \
  --preflight /app/work/preflight.json \
  --out-dir /app/work/layout

# 3) 复杂表格抽取（Markdown/HTML/JSON + 跨页合并）与扫描页 300 DPI OCR
python3 scripts/extract_tables_and_ocr.py \
  --pdf /tmp/demo_reading/paper.pdf \
  --preflight /app/work/preflight.json \
  --out-dir /app/work/tables_ocr

# 4) 解析质量自检与 output_contract 打包
python3 scripts/verify_and_package.py \
  --case /tmp/demo_reading/case.json \
  --preflight /app/work/preflight.json \
  --layout /app/work/layout/document_structured.json \
  --tables-ocr /app/work/tables_ocr/tables_ocr.json \
  --reading-md /app/work/layout/reading_order.md \
  --output-dir /app/output
```

## 3. 示意输出摘要（【示意示例】）

- `preflight.json` 准确识别第 1–2 页为 `two_column`（给出 `gutter_x`），第 3 页为 `scanned_or_image`（`needs_ocr: true`），并识别出重复页眉页脚。
- `reading_order.md` 按“通栏标题 → 摘要 → 左栏全部段落 → 右栏全部段落”顺序输出，每块附带 `[p.1 | B0003 | left]` 定位，页眉页脚已隔离至 `headers_footers`。
- `tables_ocr.json` 输出表格的 Markdown/HTML/JSON（带 `bbox`），并对第 3 页生成 300 DPI PNG 渲染图与带词级置信度的 OCR 文本。
- `result.json` 汇总 `case_id`、`status`、`structure_summary`、`sources`、`uncertainty` 与 `audit`。
