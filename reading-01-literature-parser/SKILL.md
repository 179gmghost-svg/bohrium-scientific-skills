---
name: scientific-pdf-parser
description: >
  科研文献 PDF 高保真文档解析、版面还原与带依据问答 Skill（v2）。针对真实科研 PDF（无预提取文本层），
  提供 Turn-1 单命令多 PDF 全链路编排：加密/损坏/乱码/中英文自动预检、通栏分带 + Column Gutter 多栏阅读顺序还原、
  CJK/英文智能拼接与断词修复、页眉页脚与脚注隔离、跨栏/跨页续段链接、多级章节与参考文献切分、
  三档策略复杂表格与跨页续表合并（Markdown/HTML/JSON）、公式编号与上下标/希腊字母保真、
  扫描/乱码页 300 DPI PNG 渲染与自动语言置信度 OCR，以及严格满足 output_contract 的质量审计打包。
---

# 文献文档解析 Skill（Scientific PDF Parser v2）

> **运行时路径约定**：本 Skill 在评测环境中安装于 `/skills/weekly-skill`（若在其他目录运行，可通过 `SKILL_DIR` 指定）。输入位于 `/input/`（含 `/input/case.json`、`/input/task.md` 与实际 PDF 原文件），工作区为 `/app/work/`，最终交付产物（含严格满足 `output_contract` 的 `/app/output/result.json`）写入 `/app/output/`。

## 1. 四项核心原则（不可违背）

1. **提得全（Complete）**：逐字提取标题、作者与单位、摘要、多级章节正文、图表题注、编号公式、脚注与参考文献条目，不漏行、不丢段，同时将重复页眉页脚干净剥离出正文。
2. **排得对（Correct Multi-Column Order）**：识别通栏元素（标题、摘要、宽图宽表）形成垂直区带，在区带内严格按“左栏→右栏、自上而下”排序；修复行尾连字符断词，智能处理中英文空格，记录跨栏/跨页段落续接关系。
3. **拆得清（Structured Fidelity）**：输出结构化章节树、带 `Markdown + HTML + JSON` 的复杂表格及跨页续表合并视图、带编号和上下标/希腊字母保真的公式清单，以及按条目切分的参考文献列表。
4. **核得回（Verifiable & Zero-Guessing）**：每段文字、每张表格、每个公式、每条文献与每条问答结论必须携带原文 `pdf_page`、`block_id`、`bbox` 与 `extraction_method`。遇到加密 PDF、无文字层扫描页、CID 乱码字体或低置信度 OCR，**必须如实标注**并保留 300 DPI PNG 供视觉复核，严禁靠猜测补齐。

## 2. 预算感知的 4 步闭环工作流（64 请求 / 900 秒内高效完成）

### 第 1 步（第 1 轮）：单命令全链路预检 + 版面还原 + 表格与 OCR 抽取
立即运行一键编排脚本，一次性读取 `/input/case.json`、`task.md`、自动发现 `/input` 下**全部 PDF**并完成预检、多栏版面还原、复杂表格抽取与扫描/乱码页 OCR：

```bash
SKILL_DIR="/skills/weekly-skill"
[ -d "$SKILL_DIR" ] || SKILL_DIR="$(cd "$(dirname "$0")" && pwd)"
python3 "$SKILL_DIR/scripts/run_pipeline.py" \
  --input-dir /input \
  --work-dir /app/work
```

立即阅读 `/app/work/pipeline_brief.md` 与 `/input/task.md`，重点确认：
1. `case_id`、`output_contract` 的**全部必需字段**及具体任务要求（全文解析 / 表格提取 / 公式提取 / 文献问答 / 翻译 / 信息核验）；
2. 每份 PDF 的预检状态（是否加密/损坏、哪些页为双栏、哪些页触发了 300 DPI OCR、乱码率与平均 OCR 置信度）；
3. 已提取的 `sections`、`tables`、`cross_page_merges`、`equations`、`captions`、`references`、`headers_footers`、`footnotes` 统计。

### 第 2 步：针对复杂/告警区域核验与精修
1. 查看各 PDF 目录下的 `layout/reading_order.md`、`layout/document_structured.json` 与 `tables_ocr/tables.md`。
2. 对以下情形进行重点复核：
   - `garbled_font_suspected` 或 `needs_visual_review == true` 的页面：结合 `tables_ocr/page_renders/page_XXX.png` 核对；仍无法辨认的符号必须标为 `[UNREADABLE: p.X bbox=...]`，不得臆测；
   - 复杂合并单元格表头、跨页续表、多行复杂数学公式：核对行列归属与符号保真度；
   - 若某页有图片型表格（无可选文字但含表格题注），显式标注 `image_table_requires_visual_review` 并保留渲染 PNG 路径。

### 第 3 步：生成任务定制产物与带原文定位的答案
按 `/input/task.md` 要求，在 `/app/output/` 写入完整可读产物（如 `parsed_document.md`、`parsed_document.json`、`tables.md` 及任务指定的问答/翻译/抽取报告）：
- **带依据问答/抽取规范**：每一条答案或抽取字段必须附带 `(p.<pdf_page>, <block_id>, bbox=[...])` 与原文依据片段；
- **未报告/冲突显式声明**：凡原文未报告、信息不足或图表与正文存在数值冲突之处，必须明确写为“原文未报告（Not reported in source）”或“材料存在冲突（分别见 p.X 与 p.Y）”，绝不编造。
- 将任务定制的结构化结果与 `output_contract` 专属字段写入 `/app/work/task_answers.json`。

### 第 4 步：自动化解析质量审计与 `output_contract` 强校验打包
运行打包与审计脚本，生成 `/app/output/result.json` 与 `/app/output/parse_audit.json`：

```bash
python3 "$SKILL_DIR/scripts/verify_and_package.py" \
  --case /input/case.json \
  --pipeline-summary /app/work/pipeline_summary.json \
  --answers-json /app/work/task_answers.json \
  --output-dir /app/output
```

确认输出 `CONTRACT_CHECK=PASSED` 且 `null_required_fields=0`。若存在未映射的合同字段，补充到 `/app/work/task_answers.json` 后重跑验证。

## 3. 异常处理速查（详见 `references/edge_cases_and_exceptions.md`）

- **加密或损坏 PDF**：诚实返回 `status: "blocked"` 及具体错误原因，不编造任何正文。
- **无文字层扫描件 / 乱码字体页**：自动 300 DPI 渲染 PNG + 自动语言选择（`chi_sim+eng` 优先，缺失降级 `eng`）+ 词级置信度 TSV OCR，低置信区（`conf < 65`）显式标注。
- **无线框三线表与跨页续表**：依次执行 `lines` → `hybrid_three_line` → `text_grid` 三档策略并检测跨页续表合并，保留原始分表页码定位。
- **物理页码与印刷页码不一致**：统一使用 1-based `pdf_page` 主键，印刷页码单独记录于 `headers_footers`。
