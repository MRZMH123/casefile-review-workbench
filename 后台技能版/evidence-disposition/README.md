# L4 处置层（执行层）

把证据审查流水线前三层产出的未决项转成程序动作，给出补证／补侦提纲、风险后果归属、送达与排期任务清单，并裁决整体能否进入送达／开庭。

只读上游产物，不重做审查、不判输赢、不生成有法律效力的文书。

## 目录

```
evidence-disposition/
├── SKILL.md                    执行手册：输入契约、分流、门槛、产物格式、校验
├── LIMITS.md                   适用范围、前置条件、程序查不出的几类错
├── README.md                   本文件
├── references/l4-nodes.md      动作闭集、分流表、阻断规则、校验清单、分工
├── scripts/
│   ├── l4_nodes.py             闭集唯一来源（动作类型、分流表、阻断规则、黑名单、红线）
│   ├── check_l4.py             六项校验 + 缺口全集 + 门槛裁决
│   ├── gen_l4_trace.py         三份过程文件
│   ├── gen_l4_report.py        处置建议 + 送达任务清单
│   ├── negative_test_l4.py     十类负例（校验器自检）
│   └── stamp.py                产物盖章（_meta + 哈希）
└── templates/l4-skeleton.json  填空骨架
```

## 跑一次

依赖 Python 3.8 以上，只用标准库。`07b_l2_props.json`、`09_checks/l3.json` 指上游产物，`07d_l4.json` 是待校验的处置结果。

```bash
# 1. 校验（结构错误退出码 1，偏离记 warning 退出码 0）
python scripts/check_l4.py --l2 07b_l2_props.json --l3 09_checks/l3.json \
    --disposition 07d_l4.json --json 09_checks/l4.json [--case-type civil]

# 2. 三份过程文件
python scripts/gen_l4_trace.py --l2 07b_l2_props.json --l3 09_checks/l3.json \
    --disposition 07d_l4.json --out-dir 09_checks [--case-type civil]

# 3. 处置建议 + 送达任务清单
python scripts/gen_l4_report.py --l2 07b_l2_props.json --l3 09_checks/l3.json \
    --disposition 07d_l4.json --out 10_L4_处置建议.md \
    --serve-out 11_L4_送达任务清单.md [--case-type civil]

# 4. 校验器自检（改过 check_l4.py 之后必须重跑）
python scripts/negative_test_l4.py
```

处置结果 `07d_l4.json` 由模型按 `templates/l4-skeleton.json` 填写，字段定义见 `SKILL.md` 第 4、6 节。

## 输入

| 字段 | 用途 |
|---|---|
| `l2.issues[]`（status=open） | 争点缺口，按 failure_mode × resolution_path 分流 |
| `l2.procedural_matters[]`（status=todo） | 程序事项缺口，按 type 分流 |
| `l3.floors`（支撑不足／不予采信） | 要件缺口，按 floor × kind 分流 |
| `facts.open_items`（可选） | 补充线索，不进分母 |

## 输出

| 文件 | 内容 |
|---|---|
| `07d_l4.json` | 三块：动作、风险记录、无需处理 |
| `09_checks/l4.json` | 校验结果：缺口计数、门槛、错误与偏离 |
| `09_checks/l4_targets.json` | 待核清单：每个缺口的期望去向与实际处置 |
| `09_checks/l4_trace.json` | 逐条溯源：每条动作从哪条缺口来 |
| `09_checks/l4_coverage.json` | 缺口分布、去向分布、门槛依据 |
| `10_L4_处置建议.md` | 补证提纲 + 风险记录 + 边界（AI 辅助生成，须承办人审核） |
| `11_L4_送达任务清单.md` | 模拟送达清单（演示环境，不产生送达效力） |

过程文件与报告的数字同源：报告里每个计数都能在 `09_checks/l4.json` 找到同一个值。
