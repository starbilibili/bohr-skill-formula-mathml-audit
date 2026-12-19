"_example_notice": "ILLUSTRATIVE_SYNTHETIC_EXAMPLE_ONLY"

以下节选来自 `run_minimal_demo.py` 的合成两案，仅示意格式，不是官方输出。

## Branch A · complete（synthetic-energy）

### 2 公式结构与原文坐标（两列公式卡）

| 公式 ID & 原文坐标 | $$LaTeX$$ & MathML 结构指纹 |
|---|---|
| EQ_01 (D001:paper:p1) | $$q=\frac{E}{n}$$ ; frac_count=1; max_nesting_depth=3 |
| EQ_02 (D001:paper:p2) | $$E=n\times q$$ ; frac_count=0; max_nesting_depth=2 |

### 3 变量定义与三层溯源表

| 公式 ID | 符号 | 定义层级 | 定义 | 单位 | 范围 | 依据坐标 |
|---|---|---|---|---|---|---|
| EQ_01 | E | explicit_in_paper | total molar energy | kJ/mol | unreported_range | D001:paper:p1 |
| EQ_01 | n | explicit_in_paper | positive count | unreported_unit | positive | D001:paper:p1 |
| EQ_02 | q | inferred_from_context | same share | unreported_unit | unreported_range | D001:paper:p2 |

### 5 数值代入复算与单位量级告警

| 代入 | 表达式 | 计算值 | 报告值 | 单位 | 诊断 | 依据坐标 |
|---|---|---|---|---|---|---|
| run1 | E/n | 2000 | 2000 | J/mol | verified_within_tolerance | D004:D004:P004 |
| run2 | E/n | 2000 | 2 | J/mol | unit_scale_error | D004:D004:P005 |

> **⚠️ 1000× 单位量级告警 (kJ/J)**

> run2: computed_value=2000 J/mol vs reported_value=2；scale_ratio=1000；diagnosis=unit_scale_error。请核查记录单位（如 kJ 与 J）后再下结论。

## Branch B · partial（synthetic-summary）

### 6 证据与条件（仅核对报告值）

The snapshot reports accuracy 87.5% on 80 held-out items. [D002:D002:P001]

Condition: one fixed split, temperature 0.2. No individual predictions, formula representation or raw observations are available. [D002:D002:P002]

### 7 未决项（insufficient_evidence 拒算 + 双锁）

derivation · insufficient_evidence · formula, individual_predictions, raw_inputs

recalculation · insufficient_evidence · formula, individual_predictions, raw_inputs

anti_zero_fill_lock=true，anti_backderivation_lock=true：
缺失预测不填零，也不从汇总准确率反推单条预测。
