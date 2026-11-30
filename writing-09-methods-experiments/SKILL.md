---
name: methods-experiments-writer
description: >
  科研论文“方法与实验”章节（Methods & Experiments）结构化撰写、改写、校对与可复现性审计 Skill。
  从散落的代码、配置文件（YAML/JSON/TOML/INI）、训练与评测日志、数据说明和事实底稿中自动抽取六大核心要素
  （方法步骤、实验设置、参数与来源、数据集与划分、对照实验、可复现性与限制条件），生成正文与参数表严格对齐、
  每项数值可回溯至具体文件与行号、冲突与缺口显式标注并附带作者确认清单的可交付学术稿件。
  适用于需要撰写、补全、改写、校对或结构化科研论文 Methods / Experimental Setup / Reproducibility 章节的任务。
---

# 方法与实验章节写作 Skill（Methods & Experiments Writer）

本 Skill 用于将散落在科研代码、配置文件、实验日志、数据说明与底稿中的实验事实，整理并撰写为**写得全、写得准、做得着、说得住**的论文方法与实验章节，同时保留完整的来源映射、修改记录与人工确认清单。

## 1. 四项核心原则（不可违背）

1. **写得全（Complete）**：系统覆盖六大要素——①方法步骤、②实验设置、③参数与来源、④数据集与划分、⑤对照实验、⑥可复现性与限制条件；不因行文流畅而省略关键条件。
2. **写得准（Zero-Hallucination & Grounded）**：正文、参数表、复现清单中的每一个数值、版本、划分比例、随机种子与评测指标，**必须**与原始代码、配置、日志或底稿逐值一致。**严禁**为段落顺畅而脑补、平滑或外推任何未在材料中出现的数值或版本。
3. **做得着（Reproducible）**：将训练、验证、测试流程分开描述，明确每一步的输入、操作、输出与判断条件；写清硬件、软件版本、运行环境、随机种子、重复次数与可执行命令，使读者可按章节独立复做。
4. **说得住（Verifiable & Honest）**：每条关键参数与事实必须可追溯到具体材料（`file:line` 或 `file::key_path`）；多源配置冲突必须显式披露而非静默择一；材料缺口与待确认项必须归集到《作者确认清单》；限制条件必须落到具体失效场景与适用边界，禁止空泛套话。

## 2. 适用范围与输入输出约定

- **运行时输入**：读取 `/input/case.json` 与 `/input/task.md`（若在本地调用，则读取用户指定的输入目录与任务说明），以实际文件内容为唯一事实依据，不根据文件名或标签臆断内容。
- **工作与输出目录**：中间分析与审计文件写入 `/app/work/`；最终可交付产物写入 `/app/output/`，必须包含符合 `output_contract` 且带 `case_id` 的 `/app/output/result.json`、可编辑稿件（Markdown / LaTeX / DOCX 等，按任务要求）、来源映射表、修改记录与作者确认清单。
- **预算与渐进交付**：在执行预算内（如 64 次模型请求 / 900 秒），优先用自动化脚本完成材料盘点与冲突初筛，尽早保存诚实的初版可交付产物，再通过一致性审计脚本多轮迭代完善。

## 3. 标准执行工作流（6 步闭环）

### 第 1 步：解析任务说明与输出合同
1. 读取 `/input/case.json` 与 `/input/task.md`，提取：
   - `case_id`、`output_contract` 必需字段、目标受众、语言（中文/英文/双语）、文体/期刊格式（IMRaD / NeurIPS / Nature / IEEE 等）与特殊约束。
   - 所有原始材料路径（代码、配置、日志、底稿、数据说明、图表等）。
2. 如任务指定了特定聚焦方向（如仅写参数与来源、仅改写实验设置、或双语对照），以任务要求为主轴，同时按六要素核查是否存在必要前置条件缺口。

### 第 2 步：自动化材料盘点与多源要素抽取
运行本 Skill 自带的盘点脚本（纯 Python 3 标准库，无外部依赖风险），对输入材料做全量扫描、参数抽取与跨文件冲突检测：

```bash
python3 <skill_dir>/scripts/inventory_materials.py \
  --input-dir /input \
  --out /app/work/material_inventory.json \
  --summary /app/work/inventory_summary.md
```

读取 `/app/work/inventory_summary.md` 与 `material_inventory.json`，重点检查：
- `files`：所有可读文件、不可读/损坏/加密文件（如实记录到异常处理）。
- `parameters`：从 YAML/JSON/TOML/INI/Python/Shell/Log 中抽取的键值对，每条均带 `source_file`、`location`（行号或键路径）与 `raw_snippet`。
- `conflicts`：同一归一化参数在不同文件中取值不一致的冲突列表（例如 `config.yaml` 与 `train.log` 学习率不同）。
- `environment` / `datasets` / `commands` / `seeds`：自动识别的硬件、软件版本、数据集路径与划分、随机种子及运行命令。

**必须深入阅读关键原始文件**：脚本盘点后，务必直接阅读核心代码、主配置文件、实验日志与事实底稿全文，确保对方法逻辑、数据预处理、对照实验细节与限制条件的理解完整无遗漏。

### 第 3 步：六要素覆盖度映射与缺口/冲突界定
对照 `references/six_elements_checklist.md` 将已核实的事实映射到六大要素：
1. **方法步骤**：拆解为有序步骤序列，明确每步的输入、操作、输出与判定/终止条件。
2. **实验设置**：严格区分训练（Training）、验证（Validation）与测试（Testing）阶段；列明硬件（GPU/CPU/内存）、软件与库版本、环境配置、随机种子与重复次数。
3. **参数与来源**：建立统一参数表（参数名、取值、单位、作用对象、精确来源、核验状态）。
4. **数据集与划分**：写明名称、版本/获取日期、样本规模、预处理/过滤规则、划分比例与随机方式、各子集用途及防数据泄漏措施。
5. **对照实验**：写明基线方法及其代码/论文版本、是否同算力/同数据/同调参预算、评价指标公式/定义与统计检验/多次重复汇报方式（均值±标准差等）。
6. **可复现性与限制条件**：给出可执行复现清单（代码版本/commit、环境依赖、数据获取方式、精确运行命令）；限制条件必须对应具体失效场景、假设前提与适用范围边界。

对于**缺失项**或**多源冲突项**：
- 绝不自行补数；在正文相应位置使用明确标记 `[待作者确认: <编号>]`（英文稿用 `[AUTHOR CONFIRMATION NEEDED: <ID>]`）。
- 若存在配置与日志冲突（例如 `config.yaml` 写 `lr=1e-4` 但 `run.log` 实际运行 `lr=3e-4`），优先以实际执行日志为“实测值”并**同时披露**配置值差异，将其列入冲突清单交作者确认。

### 第 4 步：撰写章节成稿与结构化伴随产物
参考 `references/templates.md` 撰写并保存至 `/app/output/`（若为改写/校对任务，同时保留结构化修改差异记录 `change_log.md`）：
1. **目标稿件**（如 `/app/output/methods_and_experiments.md` 或任务指定格式如 `.tex` / `.docx`）：
   - 语言流畅、学术规范，符合目标受众与文体；
   - 包含与正文严格一致的**参数与来源表**、**数据集划分表**、**对照条件表**与**复现清单**；
   - 如任务要求生成可编辑 Office/LaTeX 文件，须同时渲染 PDF/PNG 预览以便视觉核验。
2. **事实与来源映射**（`/app/work/evidence_map.json` 及 `/app/output/provenance_map.md`）：
   - 逐条记录关键数字、参数、数据集规格、版本、引用与论断的精确来源（`file:line` 或 `file::key_path`）。
3. **版本与边界文件**（`/app/output/author_confirmation_checklist.md` 与 `/app/output/change_log.md`）：
   - 列出所有材料缺口、冲突项、无来源旧稿数值及具体追问问题。

### 第 5 步：自动化三方一致性与零幻觉审计（多轮迭代）
运行一致性校验脚本，自动交叉核对**正文、参数表、原始材料盘点结果与来源映射**：

```bash
python3 <skill_dir>/scripts/check_consistency.py \
  --manuscript /app/output/methods_and_experiments.md \
  --inventory /app/work/material_inventory.json \
  --evidence /app/work/evidence_map.json \
  --out /app/work/audit_report.json \
  --checklist-out /app/output/author_confirmation_checklist.md
```

检查 `/app/work/audit_report.json` 中的全部告警：
- `MISMATCH`（正文与参数表数值不一致）→ 立即修正至与原始材料一致。
- `UNGROUNDED_VALUE`（正文或表格中出现原始材料未记载的数值）→ 核查是否为真实材料遗漏；若材料确实未提供，立即删除臆造数值并改为 `[待作者确认]`。
- `UNREPORTED_CONFLICT`（多源配置冲突未在正文或确认清单中披露）→ 补齐冲突说明。
- `MISSING_ELEMENT` 或 `GENERIC_LIMITATION`（六要素缺失或限制条件流于套话）→ 补写具体细节或标明材料缺口。
- 修复后**重新运行** `check_consistency.py`，直至 `critical_issues == 0`（或所有剩余项均有诚实的缺口/不确定性说明）。

### 第 6 步：按输出合同打包并自检
运行打包脚本生成符合 `/input/case.json` 要求的 `/app/output/result.json`：

```bash
python3 <skill_dir>/scripts/build_output_package.py \
  --case /input/case.json \
  --work-dir /app/work \
  --output-dir /app/output \
  --manuscript /app/output/methods_and_experiments.md \
  --evidence /app/work/evidence_map.json \
  --audit /app/work/audit_report.json \
  --changelog /app/output/change_log.md
```

确认 `/app/output/result.json` 为合法 UTF-8 JSON，包含 `case_id`、`status`、所有 `output_contract` 字段、`sources`、`uncertainty`、`missing_items`、`conflicts` 与 `change_records`。

## 4. 异常处理与边界策略

详细处置规程见 `references/edge_cases_and_exceptions.md`，核心规则如下：

| 异常情形 | 识别方式 | 处置动作 |
|---|---|---|
| **材料缺失** | 六要素某项在全部输入文件中无记录 | 绝不脑补；正文标注 `[待作者确认]`，写入 `missing_items` 与《作者确认清单》并给出具体追问 |
| **多源配置冲突** | `inventory_materials.py` 检出同参数不同值 | 保留双方数值与各自 `file:line`，说明优先级判断（实测日志 > 生效配置 > 旧草稿），交作者裁决 |
| **旧稿存在无来源数值** | 底稿数字在代码/配置/日志中均找不到 | 保留为“底稿声称（待核实）”，在修改记录与确认清单中标明 `unverified_from_draft` |
| **数据集版本/划分不明** | 仅写数据集名，无版本、规模或随机划分方式 | 如实标注版本未知与潜在复现风险，追问具体版本哈希/下载日期/划分脚本 |
| **文件不可读或权限不足** | 二进制损坏、加密 PDF、编码错误或路径缺失 | 在 `status` 与 `uncertainty` 中明确记录失败文件路径与原因，基于其余可读材料交付诚实的 `partial` 结果 |

## 5. 配套资源索引

- `scripts/inventory_materials.py`：多格式科研材料扫描、要素抽取与跨文件冲突检测脚本。
- `scripts/check_consistency.py`：正文-参数表-原始材料三方一致性、零幻觉与六要素覆盖审计脚本。
- `scripts/build_output_package.py`：读取 `case.json` 合同并组装校验 `/app/output/result.json` 的打包脚本。
- `references/six_elements_checklist.md`：六大要素详细核查标准与常见错误对照。
- `references/templates.md`：方法与实验章节、参数表、复现清单、修改记录与确认清单复用模板。
- `references/edge_cases_and_exceptions.md`：边界条件、冲突裁决与异常处理手册。
- `examples/`：最小完整调用示例（含示意输入与示意输出，仅作接口演示，非正式测试案例）。
