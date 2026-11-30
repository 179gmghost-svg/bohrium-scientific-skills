---
name: scientific-pdf-parser
description: >
  科研文献 PDF 深度文档解析与结构化提取 Skill。针对真实学术论文 PDF（无预提取文本层），
  提供多引擎自动预检与路由、基于栏间空白谷（Column Gutter）与通栏分带算法的双栏/多栏阅读顺序还原、
  页眉页脚与脚注剥离、多级章节层级重建、复杂表格与跨页续表提取（Markdown/HTML/JSON）、
  公式编号与希腊字母/数学符号保真校验、以及扫描版/乱码页 300 DPI 渲染与带置信度 OCR 降级流程。
  每个段落、表格、公式与题注均保留原文页码与边界框定位，读不出或低置信度区域如实标注，绝不猜测补齐。
---

# 文献文档解析 Skill（Scientific PDF Parser）

本 Skill 面向真实科研 PDF 的高保真结构化解析与带依据问答，严格遵循**提得全、排得对、拆得清、核得回**四项核心原则。

## 1. 四项核心原则（不可违背）

1. **提得全（Complete）**：逐字提取标题、作者与单位、摘要、正文、图表题注、公式、脚注与参考文献，不漏行、不丢段，同时将页眉页脚与正文干净分离。
2. **排得对（Correct Reading Order）**：先识别跨栏通栏元素（标题、摘要、通栏图表），再按垂直分带与栏间空白谷（Column Gutter）从左栏到右栏、从上到下排序，彻底杜绝双栏串栏与错行拼接。
3. **拆得清（Structured Fidelity）**：还原多级章节层级、复杂表格行列归属与跨页续表（同时输出 Markdown / HTML / JSON）、公式编号与上下标/希腊字母，保持可继续处理的机器可读结构。
4. **核得回（Verifiable & Honest）**：每段文字、每张表格、每个公式与每条结论必须携带原文 `page`、`block_id`、`bbox` 与 `extraction_method`。遇到加密 PDF、扫描模糊页、CID 乱码字体或低置信度 OCR，**必须如实标注**并输出渲染图供人工或视觉复核，严禁靠猜测补齐。

## 2. 运行时输入输出约定

- **输入**：读取 `/input/case.json` 与 `/input/task.md` 以及实际 PDF 原文件（PDF 解析任务直接面对原始 PDF，无预提取答案层；务必读取真实文件内容，不凭文件名或领域标签臆断）。
- **中间产物**：写入 `/app/work/`（预检报告、版面结构 JSON、表格与 OCR 产物、渲染 PNG 预览图、审计报告）。
- **最终交付**：写入 `/app/output/`，必须包含符合 `output_contract` 且携带 `case_id` 的 `/app/output/result.json`、结构化解析结果（`parsed_document.md` / `parsed_document.json` / `tables/`）及任务要求的问答/提取/翻译产物。
- **预算意识**：在 64 次请求 / 900 秒预算内，优先使用内置 Python 工具链一次性完成预检、版面还原、表格抽取与扫描页 OCR，尽早落盘诚实的初版产物，再针对告警页面精修。

## 3. 标准执行工作流（6 步闭环）

### 第 1 步：识别输入材料与任务边界
1. 读取 `/input/case.json` 与 `/input/task.md`，明确：
   - `case_id`、目标 PDF 路径列表、任务类型（全文结构化解析 / 表格提取 / 公式提取 / 文献问答 / 翻译 / 信息核验）以及 `output_contract` 必需字段。
   - 若存在多份 PDF，对每份 PDF 分别建子目录执行以下流程并保留各自 `source_file`。

### 第 2 步：PDF 预检与异常/版式自动路由
运行预检脚本检测加密状态、页数、文字层密度、乱码字体比例、单/双栏版式、重复页眉页脚带以及环境可用工具链：

```bash
python3 <skill_dir>/scripts/pdf_preflight.py \
  --pdf /input/<paper.pdf> \
  --out /app/work/preflight.json
```

检查 `/app/work/preflight.json`：
- 若 `status == "encrypted"` 或 `"corrupted"`：立即记录真实异常原因，不编造任何内容，输出诚实的 `blocked` / `unreadable` 状态（可尝试渲染检查或直接报告需密码）。
- 查看 `pages[].page_type`（`digital_text` / `scanned_or_image` / `hybrid` / `empty`）与 `garbled_font_suspected`、`layout_type`（`single_column` / `two_column`）。

### 第 3 步：多栏阅读顺序还原与章节/公式结构重建
运行版面解析脚本，基于通栏分带 + Column Gutter 排序还原阅读顺序，剥离页眉页脚与脚注，修复行尾连字符断词，重建章节层级、图表题注与公式索引：

```bash
python3 <skill_dir>/scripts/parse_layout.py \
  --pdf /input/<paper.pdf> \
  --preflight /app/work/preflight.json \
  --out-dir /app/work/layout
```

产物位于 `/app/work/layout/`：
- `document_structured.json`：含 `metadata`、`sections`、`blocks`（每块含 `block_id`, `page`, `column`, `bbox`, `text`）、`captions`、`equations`、`headers_footers`、`footnotes`、`references`。
- `reading_order.md`：按正确阅读顺序拼接并附带 `[p.X | Bxxxx]` 定位标记的清晰 Markdown 全文。

### 第 4 步：复杂表格结构重建 + 扫描/乱码页 OCR 降级
运行表格与 OCR 脚本：

```bash
python3 <skill_dir>/scripts/extract_tables_and_ocr.py \
  --pdf /input/<paper.pdf> \
  --preflight /app/work/preflight.json \
  --out-dir /app/work/tables_ocr
```

脚本自动完成：
- 对所有页面尝试有线框（`lines`）与三线表/无线框（`text`）双策略表格抽取，输出每张表的 **Markdown + HTML + 结构化 JSON**，保留 `page` 与 `bbox`；
- 自动检测**跨页续表**（标题含 `continued` / `续表` 或跨页列数一致的顶部续表）并生成合并视图（同时保留原始分表定位）；
- 对预检标记为 `scanned_or_image` 或 `garbled_font_suspected` 的页面，自动以 300 DPI 渲染 PNG（`/app/work/tables_ocr/page_renders/`），执行灰度预处理与 `tesseract` TSV OCR，对低置信度词/行（confidence < 65）显式标出 `low_confidence_ocr`。

### 第 5 步：针对复杂区域复核与任务产物生成
1. 检查 `document_structured.json` 与 `tables_ocr.json` 中的告警项（如 `garbled_font`、`low_confidence_ocr`、复杂合并单元格表格、多行复杂数学公式）。
2. 如存在视觉模糊或复杂公式/图片型表格，结合 `/app/work/tables_ocr/page_renders/` 中的高分辨率 PNG 预览进行核对；仍无法辨认的字符必须标注 `[UNREADABLE: p.X bbox=...]`，绝不靠上下文臆测补齐。
3. 将最终阅读/解析结果与按任务要求的问答/提取/翻译产物写入 `/app/output/`，每条关键结论均附带 `(p.<page>, <block_id>)` 原文证据定位。

### 第 6 步：自动化解析质量自检与合同打包
运行自检与打包脚本，验证页码覆盖、页眉页脚零泄漏、表格列一致性、乱码率与溯源完整性，生成 `/app/output/result.json`：

```bash
python3 <skill_dir>/scripts/verify_and_package.py \
  --case /input/case.json \
  --preflight /app/work/preflight.json \
  --layout /app/work/layout/document_structured.json \
  --tables-ocr /app/work/tables_ocr/tables_ocr.json \
  --reading-md /app/work/layout/reading_order.md \
  --output-dir /app/output
```

## 4. 异常处理与边界策略

详细规程见 `references/edge_cases_and_exceptions.md`，核心规则如下：

| 异常情形 | 识别方式 | 处置动作 |
|---|---|---|
| **加密或损坏 PDF** | `pdf_preflight.py` 返回 `encrypted` / `corrupted` | 诚实报告 `status: "blocked"` 及原因，不臆造文本 |
| **无文字层扫描件** | `char_count < 30` 且含图像对象 | 自动路由至 300 DPI PNG 渲染 + Tesseract OCR（带词级置信度），低置信区显式标 `low_confidence_ocr` |
| **乱码/CID 缺失映射字体** | `(cid:...)`、`\ufffd` 或 PUA 字符比例 > 3% | 标记 `garbled_font_suspected`，保留原文坐标并自动渲染 PNG 走 OCR 交叉核对 |
| **图片型表格** | 页面表格区域无可选文本但有图像 | 渲染该页 PNG 并记录 `image_table_requires_ocr_or_visual_review`，不虚构单元格数值 |
| **跨页续表与错乱页码** | 物理页码与印刷页码不一致或跨页续表 | 同时记录 `pdf_page`（1-based 物理页码）与 `printed_page`（若识别到），续表保留拆分页定位 |

## 5. 配套资源索引

- `scripts/pdf_preflight.py`：PDF 预检、版式/分栏检测、乱码率评估与工具链探测脚本。
- `scripts/parse_layout.py`：通栏分带 + Column Gutter 多栏排序、页眉页脚/脚注分离、章节树与公式/题注提取脚本。
- `scripts/extract_tables_and_ocr.py`：复杂表格（Markdown/HTML/JSON）抽取、跨页续表检测与 300 DPI 扫描页 OCR 脚本。
- `scripts/verify_and_package.py`：解析质量审计与 `output_contract` 打包校验脚本。
- `references/parsing_standards.md`：版面、表格、公式、参考文献与溯源定位规范。
- `references/edge_cases_and_exceptions.md`：加密 PDF、扫描件、乱码字体、三线表与图片表格处置手册。
- `examples/minimal_example.md`：最小完整调用示例（示意示例，非正式测试案例）。
