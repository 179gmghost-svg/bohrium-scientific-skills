# 方法与实验章节复用模板库

## 模板 A：方法与实验章节结构（IMRaD / 机器学习与计算科学通用）

```markdown
## 方法与实验（Methods and Experiments）

### 1. 方法流程（Method Pipeline）
按执行顺序分步描述：
- **步骤 1（<步骤名>）**：输入为 <输入及维度/格式>；执行 <具体操作与公式>；输出为 <输出>；判定/终止条件为 <条件> `[source: file:line]`。
- **步骤 2（<步骤名>）**：...

### 2. 数据集与划分（Datasets and Data Splits）
| 数据集名称 | 版本/来源 | 总规模 | 预处理与过滤规则 | 划分比例与方式 | 子集用途 | 来源定位 |
|---|---|---|---|---|---|---|
| ... | ... | ... | ... | ... | ... | `file:line` |

### 3. 实验设置（Experimental Setup）
- **训练阶段**：... `[source: file:line]`
- **验证与早停策略**：... `[source: file:line]`
- **测试与评测流程**：... `[source: file:line]`
- **软硬件环境与随机控制**：硬件 `<GPU/CPU>`、软件 `<Python/Framework版本>`、随机种子 `<seeds>`、独立重复 `<N>` 次 `[source: file:line]`。

### 4. 核心参数与来源对齐表（Parameters and Provenance）
| 参数名 | 取值 | 单位 | 作用对象 | 精确来源 | 核验状态 |
|---|---|---|---|---|---|
| `learning_rate` | `...` | - | Optimizer | `config.yaml::train.lr` | 已核实 / 冲突待决 |

### 5. 对照实验与统计评测（Baselines and Evaluation Protocol）
- **基线对象与版本**：...
- **公平性对照条件**：算力预算、调参范围、数据划分是否一致；差异说明。
- **评价指标与统计方法**：指标定义、重复统计口径（mean ± std）、显著性检验。

### 6. 可复现性清单与限制条件（Reproducibility and Limitations）
- **复现清单**：代码版本、环境配置命令、数据准备步骤、完整执行命令。
- **适用范围与具体失效场景**：逐条列出触发失效的条件、机理与缓解边界（禁止套话）。
```

## 模板 B：修改记录（Change Log，适用于改写/校对任务）

```markdown
# 修改与核验记录（Change Log）

| 编号 | 位置 | 原文表述 | 修改后表述 | 修改原因与依据来源 | 需人工确认 |
|---|---|---|---|---|---|
| CHG-01 | 第 3.2 节 | 学习率为 1e-4 | 学习率在 `config.yaml` 为 `1e-4`，实际日志 `train.log:42` 为 `3e-4` [待作者确认: CONF-01] | 消除配置与实测日志的静默矛盾 | 是 |
```

## 模板 C：来源映射（`evidence_map.json` 规范）

```json
{
  "entries": [
    {
      "claim_id": "EV-01",
      "section": "Parameters",
      "claim": "batch_size = 32",
      "source_file": "configs/train.yaml",
      "location": "yaml::training.batch_size",
      "status": "verified"
    }
  ]
}
```
