# 最小调用示例（【示意示例 — 非正式测试案例】）

> 说明：本文件仅用于演示 Skill 的输入接口、脚本调用链与预期输出结构，**并非**评测平台的正式测试案例或预制答案。

## 1. 示意输入目录（`/tmp/demo_case/`）

假设输入目录包含以下 3 个文件：
- `config.yaml`：
  ```yaml
  dataset:
    name: MoleculeNet-BBBP
    split: scaffold_80_10_10
  training:
    lr: 1e-4
    batch_size: 32
    epochs: 50
    optimizer: AdamW
  ```
- `run_train.log`：
  ```text
  [INFO] Device: NVIDIA RTX 4090 (24GB), PyTorch 2.2.0, CUDA 12.1
  [INFO] Overriding cli args: lr=3e-4, batch_size=32, epochs=50
  [INFO] Best val AUROC: 0.912 at epoch 38 (early stopping patience=10)
  ```
- `notes.md`：
  ```markdown
  基线对比：GCN 与 GraphSAGE，使用相同 scaffold 划分。随机种子记录暂缺。
  ```

## 2. 调用步骤

```bash
# 1) 材料盘点与冲突检测
python3 scripts/inventory_materials.py \
  --input-dir /tmp/demo_case \
  --out /app/work/material_inventory.json \
  --summary /app/work/inventory_summary.md

# 2) Agent 基于盘点结果与原文撰写 /app/output/methods_and_experiments.md 与 /app/work/evidence_map.json

# 3) 三方一致性与零幻觉审计
python3 scripts/check_consistency.py \
  --manuscript /app/output/methods_and_experiments.md \
  --inventory /app/work/material_inventory.json \
  --evidence /app/work/evidence_map.json \
  --out /app/work/audit_report.json \
  --checklist-out /app/output/author_confirmation_checklist.md

# 4) 按输出合同生成 /app/output/result.json
python3 scripts/build_output_package.py \
  --case /tmp/demo_case/case.json \
  --work-dir /app/work \
  --output-dir /app/output \
  --manuscript /app/output/methods_and_experiments.md \
  --evidence /app/work/evidence_map.json \
  --audit /app/work/audit_report.json
```

## 3. 示意输出片段（【示意示例】）

- **参数与来源表片段**：
  | 参数名 | 取值 | 单位 | 作用对象 | 精确来源 | 核验状态 |
  |---|---|---|---|---|---|
  | `learning_rate` | `3e-4`（配置为 `1e-4`，存在冲突） | - | AdamW | `run_train.log:2` vs `config.yaml::training.lr` | 冲突待决（CONF-01） |
  | `batch_size` | `32` | samples | DataLoader | `config.yaml::training.batch_size`, `run_train.log:2` | 已核实 |
  | `random_seed` | `[待作者确认: GAP-01]` | - | 全局随机控制 | `notes.md:1`（记录暂缺） | 待作者确认 |
- **自动检出并披露的问题**：
  1. `CONF-01`：`learning_rate` 在 `config.yaml`（`1e-4`）与 `run_train.log`（`3e-4`）冲突；
  2. `GAP-01`：随机种子与独立重复次数未在材料中提供；
  3. `GAP-02`：数据集 `MoleculeNet-BBBP` 未提供具体版本号/获取日期及样本总数。
