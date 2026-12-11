# L3 语义映射层

把一份民间借贷卷宗的证据逐份映射到要件事实，产出三样东西：

1. 可校验的映射结果（`l3.json`）；
2. 三份核验用过程文件（待核清单、逐条溯源、覆盖与页码定位）；
3. 一份可直接阅读的举证情况说明（`10_L3_举证情况说明.md`）。

只读上游事实层，不重做归一、不改上游产物、不判输赢。

## 目录

```
evidence-mapping-l3/
├── SKILL.md                    执行手册：输入契约、三步、产物格式、校验、支撑下限
├── LIMITS.md                   适用范围、前置条件、程序查不出的几类错
├── README.md                   本文件
├── references/l3-nodes.md      三张闭集、两套规则、校验清单、程序与模型的分工
├── scripts/
│   ├── l3_nodes.py             闭集唯一来源（F／T／K、scope、第 90 条五项）
│   ├── check_l3.py             十二项校验 + 支撑下限 + 冲突检测 + 反向索引
│   ├── gen_l3_trace.py         三份过程文件
│   ├── gen_l3_report.py        举证情况说明
│   ├── negative_test_l3.py     十七类负例（校验器自检）
│   └── stamp.py                产物盖章（_meta + 哈希）
└── templates/l3-skeleton.json  填空骨架
```

## 跑一次

依赖 Python 3.8 以上，只用标准库。以下命令在本目录下执行；`06_facts.json` 指上游事实层产物，`l3.json` 是待校验的映射结果。

```bash
# 1. 校验（结构错误退出码 1，案情缺口退出码 0）
python scripts/check_l3.py --facts 06_facts.json --l3 l3.json --json 09_checks/l3.json

# 2. 三份过程文件
python scripts/gen_l3_trace.py --facts 06_facts.json --l3 l3.json --out-dir 09_checks

# 3. 举证情况说明
python scripts/gen_l3_report.py --facts 06_facts.json --l3 l3.json --out 10_L3_举证情况说明.md

# 4. 校验器自检（改过 check_l3.py 之后必须重跑）
python scripts/negative_test_l3.py --facts 06_facts.json --l3 l3.json
```

映射结果 `l3.json` 由模型按 `templates/l3-skeleton.json` 填写，字段定义见 `SKILL.md` 第 4、5 节。

## 输入

facts 里至少要有两块：

| 字段 | 用途 |
|---|---|
| `evidence_items` | 映射对象全集；应查清单由此生成 |
| `refs` | 要素出处的核对表 |
| `parties` | 判 F8、F16、F17 是否进分母 |
| `securities` | 判 F9–F12、F19–F21 是否进分母 |
| `claims` | 判原告主张了什么 |
| `defenses`（可选） | 判 F14／F15；缺省时退化为扫诉请与证明对象 |

## 输出

| 文件 | 内容 |
|---|---|
| `l3.json` | 五块：种类、能力、要素、映射、弃映射 |
| `09_checks/l3.json` | 校验结果，按结构错误／案情缺口分级 |
| `09_checks/l3_targets.json` | 待核清单：该核的有没有漏核 |
| `09_checks/l3_trace.json` | 逐条溯源：每条结论落在哪一页 |
| `09_checks/l3_coverage.json` | 覆盖与页码三处对照的待核项 |
| `10_L3_举证情况说明.md` | 给人读的那一份 |

过程文件与报告的数字同源：报告里每个计数都能在 `l3_coverage.json` 找到同一个值。
