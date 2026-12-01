---
name: methods-experiments-writer
description: >
  科研论文“方法与实验”章节（Methods & Experiments）高保真撰写、改写、校对、双语转化与可复现性审计 Skill。
  支持一键扫描代码/配置/日志/DOCX/XLSX/PDF/TeX/Bib 等全格式科研材料，自动抽取六大核心要素与跨文件冲突，
  生成正文与参数表严格对齐、每项数值与引用可回溯至具体文件行号、支持 Markdown/LaTeX/DOCX 多格式输出及
  PDF/PNG 预览渲染、并通过通用数值零幻觉审计与 output_contract 完整性校验的可交付成果。
---

# 方法与实验章节写作 Skill（Methods & Experiments Writer v2）

> **运行时路径约定**：本 Skill 在评测环境中安装于 `/skills/weekly-skill`（若在其他目录运行，可通过 `SKILL_DIR` 指定）。所有输入位于 `/input/`（含 `/input/case.json` 与 `/input/task.md`），工作区为 `/app/work/`，最终产物（含严格满足 `output_contract` 的 `/app/output/result.json`）写入 `/app/output/`。

## 1. 四项核心原则（不可违背）

1. **写得全（Complete）**：系统覆盖六大要素——①方法步骤（输入/操作/输出/判定条件）、②实验设置（训练/验证/测试分离、硬件、软件版本、随机种子、重复次数）、③参数与来源表（名称/取值/单位/作用对象/精确来源/核验状态）、④数据集与划分（名称/版本/规模/预处理/划分比例与防泄漏/子集用途）、⑤对照实验（基线及版本/同预算公平性/评价指标与统计检验）、⑥可复现性与限制条件（可执行复现清单 + 具体失效场景边界）。
2. **写得准（Zero-Hallucination）**：正文、表格、复现清单中的每一个数值、版本、样本量、划分比例与引用必须与原始材料逐值一致。**严禁**为行文顺畅而脑补、凑整或外推任何材料中不存在的数值。
3. **做得着（Reproducible & Contract-Exact）**：严格按 `/input/task.md` 指定的体裁、语言（中文/英文/双语）、文件格式（`.md` / `.tex` / `.docx` / `.csv` / `.json`）交付可直接使用的成稿；若交付 `.docx` 或 `.tex`，必须渲染真实 PDF/PNG 预览供视觉核验。
4. **说得住（Verifiable & Honest）**：每条关键参数与论断保留 `file:line` 或 `file::key_path` 溯源；多源配置冲突（如 `config.yaml` 与 `run.log` 不一致）必须以“实测日志 > 启动脚本 > 静态配置 > 代码默认 > 旧底稿”标注主值并**同时披露冲突双方**；材料缺口显式标注 `[待作者确认: GAP-xx]`（英文 `[AUTHOR CONFIRMATION NEEDED: GAP-xx]`）并汇总至确认清单。

## 2. 预算感知的 5 步闭环工作流（64 请求 / 900 秒内高效完成）

### 第 1 步（第 1 轮）：一键引导——解析合同 + 全格式材料盘点 + 冲突初筛
立即运行单命令引导脚本，一次性读取 `/input/case.json`、`task.md` 并扫描 `/input` 下全部材料（支持 `.py/.yaml/.yml/.json/.toml/.ini/.sh/.log/.txt/.md/.tex/.bib/.csv/.tsv/.docx/.xlsx/.pdf`）：

```bash
SKILL_DIR="/skills/weekly-skill"
[ -d "$SKILL_DIR" ] || SKILL_DIR="$(cd "$(dirname "$0")" && pwd)"
python3 "$SKILL_DIR/scripts/bootstrap_case.py" \
  --input-dir /input \
  --work-dir /app/work
```

立即阅读生成的 `/app/work/case_brief.md` 与 `/app/work/inventory_summary.md`，重点确认：
1. `case_id`、`output_contract` 的**全部必需字段**及要求的数据结构；
2. 目标产物格式（Markdown / LaTeX / DOCX / 双语 / 改稿对比）、受众与格式约束；
3. 自动检出的跨文件冲突（`conflicts`）、不可读文件（`unreadable_files`）与全部候选参数。

### 第 2 步：深读核心原始材料（禁止只看摘要）
直接完整阅读 `/input/task.md` 以及 `case_brief.md` 中列出的核心代码、主配置、实验日志、数据说明与旧版底稿，核实：
- 方法步骤的真实算法顺序与终止条件；
- 训练/验证/测试是否分离、有无数据泄漏风险；
- 基线是否同划分、同算力、同调参预算；
- 实验失败案例、边界条件与适用范围。

### 第 3 步：尽早落盘诚实成稿与伴随结构化产物
按 `task.md` 要求与 `references/templates.md` 撰写并写入 `/app/output/`（先保底落盘，再审计精修）：
1. **主稿件**（按 `task.md` 指定文件名与格式，如 `/app/output/methods_and_experiments.md`、`.tex` 或 `.docx`）：
   - 覆盖六大要素（或任务指定的专项模块，同时标出前置条件缺口）；
   - 包含与正文逐值一致的**参数与来源表**、**数据集划分表**、**对照条件表**与**可执行复现清单**；
   - 若为改写/校对任务，同步生成 `/app/output/change_log.md` 逐条记录修改前后对比与依据；
   - 若为双语任务，确保中英文数值、单位、术语与来源定位 100% 对齐。
2. **结构化来源映射**（`/app/work/evidence_map.json` 与 `/app/output/provenance_map.md`）：
   - 每条关键事实、数字、参数、引用对应真实存在的 `source_file` 与 `location`。
3. **视觉预览（仅当产出 `.docx` 或 `.tex` 时必做）**：
   ```bash
   python3 "$SKILL_DIR/scripts/render_preview.py" \
     --file /app/output/<deliverable.docx_or_tex> \
     --out-dir /app/output/previews
   ```

### 第 4 步：自动化三方一致性、通用数值零幻觉与引用审计（迭代至 0 Critical）
运行升级版审计脚本（支持 `.md` / `.tex` / `.docx`）：

```bash
python3 "$SKILL_DIR/scripts/check_consistency.py" \
  --manuscript /app/output/<primary_manuscript> \
  --inventory /app/work/material_inventory.json \
  --evidence /app/work/evidence_map.json \
  --out /app/work/audit_report.json \
  --checklist-out /app/output/author_confirmation_checklist.md
```

逐项清零 `/app/work/audit_report.json` 中的全部告警：
- `PROSE_TABLE_MISMATCH`（正文与参数表数值矛盾）→ 立即统一至最高可信来源值；
- `UNGROUNDED_VALUE`（参数或关键实验数值在全部原始材料中均不存在）→ 核对原文，确属缺失则删除臆造数字并改为 `[待作者确认: GAP-xx]`；
- `UNDISCLOSED_CONFLICT`（跨文件冲突未同时披露双方取值）→ 补齐冲突说明与 `CONF-xx`；
- `INVALID_SOURCE_REF` / `INVALID_CITATION`（引用了不存在的文件或 BibTeX key）→ 修正为真实来源；
- `MISSING_ELEMENT` / `GENERIC_LIMITATION` → 补全缺失要素或将空泛套话改写为具体失效场景。
修订后**重新运行** `check_consistency.py` 直至 `critical_issues == 0`。

### 第 5 步：严格按 `output_contract` 组装并校验 `/app/output/result.json`
若有额外任务定制字段，先写入 `/app/work/extra_fields.json`，再运行打包校验脚本：

```bash
python3 "$SKILL_DIR/scripts/build_output_package.py" \
  --case /input/case.json \
  --work-dir /app/work \
  --output-dir /app/output \
  --manuscript /app/output/<primary_manuscript> \
  --evidence /app/work/evidence_map.json \
  --audit /app/work/audit_report.json \
  --changelog /app/output/change_log.md \
  --checklist /app/output/author_confirmation_checklist.md
```

确认脚本输出 `CONTRACT_CHECK=PASSED` 且 `null_required_fields=0`。若任务合同包含特殊字段未被自动映射，务必通过 `--extra-json /app/work/extra_fields.json` 填充真实内容后重跑验证。

## 3. 异常处理速查（详见 `references/edge_cases_and_exceptions.md`）

- **材料缺失**：绝不填行业默认数；正文标 `[待作者确认: GAP-xx]`，列入 `missing_items` 与确认清单。
- **多源冲突**：按 `实测日志 > 启动脚本 > 静态配置 > 代码默认 > 旧底稿` 标注主值并同时披露冲突值与各自 `file:line`。
- **旧稿无来源数字**：标为 `draft_only (unverified)` 并在 `change_log.md` 提醒核实。
- **不可读/加密/受限文件**：记录到 `uncertainty` 与 `status: "partial"`，基于其余可读材料交付完整可用结果。
