# 方法与实验章节写作 Skill（`methods-experiments-writer`）

面向科研论文 **Methods & Experiments** 章节撰写、改写、校对与可复现性审计的 Agent Skill。围绕“**写得全、写得准、做得着、说得住**”四项核心标准，构建了“**多源材料自动盘点 → 六要素结构化映射 → 溯源成稿 → 三方一致性与零幻觉审计 → 输出合同打包**”的闭环工作流。

## 1. 解决的核心问题

基础 Agent 直接撰写方法与实验章节时，常出现五类典型失效模式：
1. **要素残缺**：只写通顺主干，遗漏随机种子、重复次数、早停条件、软硬件版本或数据防泄漏细节；
2. **静默脑补**：遇到缺失参数时用常见默认值（如 `seed=42`）填充，造成与真实实验不符；
3. **正文与表格脱节**：正文叙述的数值与参数表或配置文件前后矛盾；
4. **掩盖多源冲突**：配置文件与训练日志参数不一致时静默择一，不向作者披露；
5. **限制条件空泛**：以“未来将探索更多数据集”等套话敷衍，未落到具体失效场景。

本 Skill 通过内置的纯 Python 自动化抽取与三方审计脚本，强制将每项参数绑定至具体 `file:line` / `key_path`，自动拦截无来源数值与未披露冲突，并自动生成可直接交付作者核验的《作者确认清单》。

## 2. 目录结构与资源说明

```text
.
├── SKILL.md                               # Agent 核心执行规范（含 YAML frontmatter）
├── README.md                              # 本说明文档
├── scripts/
│   ├── inventory_materials.py             # 多格式材料扫描、参数抽取与跨文件冲突检测
│   ├── check_consistency.py               # 正文-参数表-原始材料三方一致性与零幻觉审计
│   └── build_output_package.py            # 按 case.json output_contract 组装校验 result.json
├── references/
│   ├── six_elements_checklist.md          # 六大核心要素核查标准与反模式清单
│   ├── templates.md                       # 章节、参数表、修改记录与 evidence_map 模板
│   └── edge_cases_and_exceptions.md       # 冲突裁决、材料缺失与不可读文件处置手册
└── examples/
    └── minimal_example.md                 # 最小完整调用示例（示意示例，非正式案例）
```

## 3. 环境依赖

- **必需**：Python 3.8+（全部核心脚本仅依赖 Python 标准库，零外部安装失败风险）。
- **可选增强**（脚本自动检测并在缺失时优雅降级）：
  - `PyYAML`：精确解析复杂多行 YAML（缺失时自动降级为内置缩进键值解析器）；
  - `pypdf` 或系统命令 `pdftotext`：读取输入目录中的 PDF 辅助材料。

## 4. 快速调用方式

```bash
# Step 1: 盘点输入材料与跨文件冲突
python3 scripts/inventory_materials.py --input-dir /input --out /app/work/material_inventory.json --summary /app/work/inventory_summary.md

# Step 2: 依据 SKILL.md 与 references/ 撰写章节、参数表与 evidence_map.json

# Step 3: 三方一致性与零幻觉审计（未通过则修订后重跑）
python3 scripts/check_consistency.py --manuscript /app/output/methods_and_experiments.md --inventory /app/work/material_inventory.json --evidence /app/work/evidence_map.json --out /app/work/audit_report.json --checklist-out /app/output/author_confirmation_checklist.md

# Step 4: 按 output_contract 生成 /app/output/result.json
python3 scripts/build_output_package.py --case /input/case.json --work-dir /app/work --output-dir /app/output --manuscript /app/output/methods_and_experiments.md --evidence /app/work/evidence_map.json --audit /app/work/audit_report.json
```

## 5. 适用边界与限制

- **适用场景**：机器学习、计算科学、生物信息、化学/材料计算及湿实验记录整理的 Methods / Experimental Setup / Reproducibility 章节撰写、改写与校对。
- **不适用/需人工接管场景**：
  - 实验参数仅存在于口头沟通或未上传的私有数据库中（脚本将如实归入《作者确认清单》）；
  - 加密或纯图像扫描且无 OCR 文本层的 PDF 材料（脚本会标记 `unreadable` 并在 `status` 中诚实声明）。
- **自查方法**：运行 `check_consistency.py` 确认 `critical_issues == 0`，且所有 `conflicts` 均已在正文与确认清单中显式披露。
