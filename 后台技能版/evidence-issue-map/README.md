# L2 争议焦点层

把一份民间借贷卷宗里双方的陈述抽成可比较的命题，由程序全量配对，模型裁定差异性质，最后整理成争议焦点图谱。产出三样东西：

1. 可校验的命题与争点结果（`07b_l2_props.json`）；
2. 三份核验用过程文件（待核清单、争点溯源、覆盖与定位）；
3. 一份可直接阅读的争议焦点说明（`10_L2_争议焦点图谱.md`）。

只读上游事实层，不重做归一、不改上游产物、不判输赢、不评证明力。

## 目录

```
evidence-issue-map/
├── SKILL.md                    执行手册：输入契约、五步、产物格式、校验
├── LIMITS.md                   适用范围、前置条件、程序查不出的错
├── README.md                   本文件
├── references/p-nodes.md       28 个谓词全表、七类争点、四条路径、比较规则、举证责任、三性闭集
├── scripts/
│   ├── l2_nodes.py             闭集唯一来源（P 表、裁定、争点类型、路径、举证责任、三性状态）
│   ├── check_l2.py             十九项校验 + 全量配对 + 跨层对账 + 三性审查 + 图谱
│   ├── gen_l2_trace.py         三份过程文件
│   ├── gen_l2_report.py        争议焦点说明
│   ├── negative_test_l2.py     26 类负例（校验器自检）
│   └── stamp.py                产物盖章（_meta + 哈希）
└── templates/l2-skeleton.json  填空骨架
```

## 跑一次

依赖 Python 3.8 以上，只用标准库。以下命令在本目录下执行；`06_facts.json` 指上游事实层产物，`07b_l2_props.json` 是待校验的命题结果，`09_checks/l3.json` 是证据层的校验结果（可选，用于 C08 对账）。

```bash
# 1. 校验（结构错误退出码 1，缺口退出码 0）
python scripts/check_l2.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --json 09_checks/l2.json

# 2. 三份过程文件
python scripts/gen_l2_trace.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --out-dir 09_checks

# 3. 争议焦点说明
python scripts/gen_l2_report.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --out 10_L2_争议焦点图谱.md

# 4. 校验器自检（改过 check_l2.py 之后必须重跑）
python scripts/negative_test_l2.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --json 09_checks/negative_l2.json
```

命题结果由模型按 `templates/l2-skeleton.json` 填写，字段定义见 `SKILL.md` 第 4、7、8 节。

## 输入

| 字段 | 用途 |
|---|---|
| `loans` | 借款类谓词的主语 |
| `parties` | 主体类谓词的主语；C11 判定原告方与被告方 |
| `documents` | 文书类谓词的主语 |
| `refs` | 命题出处的核对表 |
| `repayments`（可选） | 还款类谓词的主语 |
| `evidence_items` | 三性审查的对象；缺了则三性审查空跑 |

## 输出

| 文件 | 内容 |
|---|---|
| `07b_l2_props.json` | 七块：命题、裁定、争点、印证、程序事项、三性审查、元信息 |
| `09_checks/l2.json` | 校验结果，按结构错误与缺口分级 |
| `09_checks/l2_targets.json` | 待核清单：该核的有没有漏核 |
| `09_checks/l2_trace.json` | 逐条溯源：每条结论落在哪一页 |
| `09_checks/l2_coverage.json` | 分母与覆盖：配对总数、零命题的谓词、每页命题数 |
| `10_L2_争议焦点图谱.md` | 给人读的那一份 |

过程文件与报告的数字同源：报告里每个计数都能在 `l2_coverage.json` 找到同一个值。
