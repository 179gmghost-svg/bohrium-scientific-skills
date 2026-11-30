# 文献文档解析 Skill（`scientific-pdf-parser`）

面向真实科研 PDF 的高保真版面解析与结构化提取 Agent Skill。围绕“**提得全、排得对、拆得清、核得回**”四项核心目标，构建了“**PDF 预检路由 → 通栏分带+多栏阅读顺序还原 → 复杂表格与跨页续表重建 → 扫描/乱码页 300 DPI OCR 降级 → 质量自检与合同打包**”的完整流水线。

## 1. 解决的核心痛点

直接使用基础文本提取（如裸 `pdftotext` 或默认 `pypdf`）解析科研论文常面临五大失效：
1. **双栏串栏**：把左栏第 1 行与右栏第 1 行拼成同一句，彻底破坏语义；
2. **页眉页脚混入正文**：跨页页眉、期刊名、页码穿插在正文句子中间；
3. **表格结构塌陷**：三线表、合并单元格或跨页续表变成一团无对齐空格文本；
4. **扫描页与乱码字体静默失败**：无文字层扫描件返回空字符串，或 `ToUnicode` 损坏的公式字体输出 `(cid:xx)` 却不告警；
5. **缺少原文定位**：后续问答或信息提取无法回溯到具体页码与边界框。

本 Skill 通过内置的 4 个端到端 Python 工具脚本，一次性解决上述痛点，并为每段文字、每张表格、每个公式与每个 OCR 区块保留可复核的 `pdf_page` + `bbox` 定位。

## 2. 目录结构与资源说明

```text
.
├── SKILL.md                             # Agent 核心执行规范（含 YAML frontmatter）
├── README.md                            # 本说明文档
├── GITHUB_URL.txt                       # 本题作品公开 GitHub 仓库链接
├── scripts/
│   ├── pdf_preflight.py                 # 加密/损坏检测、文字层密度、乱码率、分栏与页眉页脚预检
│   ├── parse_layout.py                  # 通栏分带+Column Gutter 排序、断词修复、章节树与公式/题注提取
│   ├── extract_tables_and_ocr.py        # 双策略表格抽取（Markdown/HTML/JSON）、跨页续表合并与置信度 OCR
│   └── verify_and_package.py            # 解析质量自检与 case.json output_contract 打包脚本
├── references/
│   ├── parsing_standards.md             # 9 类结构元素、阅读顺序与溯源定位规范
│   └── edge_cases_and_exceptions.md     # 加密 PDF、扫描件、乱码字体、三线表与图片表格处置手册
└── examples/
    └── minimal_example.md               # 最小完整调用示例（示意示例，非正式测试案例）
```

## 3. 环境依赖与降级机制

- **核心依赖**：Python 3.8+、`pdfplumber`（用于高精度词级坐标、字号与表格线条提取）、`pypdf`（快速加密检测）。
- **扫描件与视觉复核增强**（自动探测，缺省时优雅降级并如实报告）：
  - `pdftoppm`（Poppler 工具集）：300 DPI 页面 PNG 渲染；
  - `tesseract`：带词级置信度 TSV 输出的 OCR 引擎；
  - `Pillow (PIL)`：OCR 前灰度化与自动对比度预处理。

## 4. 快速调用方式

```bash
python3 scripts/pdf_preflight.py --pdf /input/paper.pdf --out /app/work/preflight.json
python3 scripts/parse_layout.py --pdf /input/paper.pdf --preflight /app/work/preflight.json --out-dir /app/work/layout
python3 scripts/extract_tables_and_ocr.py --pdf /input/paper.pdf --preflight /app/work/preflight.json --out-dir /app/work/tables_ocr
python3 scripts/verify_and_package.py --case /input/case.json --preflight /app/work/preflight.json --layout /app/work/layout/document_structured.json --tables-ocr /app/work/tables_ocr/tables_ocr.json --reading-md /app/work/layout/reading_order.md --output-dir /app/output
```

## 5. 适用边界与限制

- **适用场景**：单栏/双栏英文及中文科研论文、含三线表/网格表/跨页续表的实验报告、含数学编号公式的预印本、混合或纯扫描版文献 PDF。
- **需人工/视觉复核边界**：
  - 极低分辨率模糊扫描件（`mean_confidence < 75` 时自动标 `needs_visual_review` 并保留 PNG 预览）；
  - 复杂多行嵌套分式/矩阵公式（保留编号与原文坐标，必要时结合渲染 PNG 视觉复核）；
  - 密码加密 PDF（不尝试破解，诚实返回 `status: "blocked"`）。
