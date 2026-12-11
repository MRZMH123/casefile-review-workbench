# 每段细则

> 本文件是编排器的执行提示。各层自己的 SKILL.md 仍是该层唯一权威，冲突时以各层为准。

## 通用规则

- 所有命令都在 **run 目录内**执行，路径一律相对 run。
- 模型段（抽取、映射、成文）由 agent 完成；程序段（生成、校验）由脚本完成。
- 每段产出必须带 `_meta`（step / producer / inputs.sha256），用各层 `stamp.py` 盖。
- 上游改一个字，下游的 `_meta.inputs` 就对不上；`init_run.py --verify` 会报过期。

## S0 摄入

| 项 | 内容 |
|---|---|
| 读 | 原始卷宗（docx / pdf） |
| 模型 | 转带页码全文 → `01_raw/fulltext_pdf.md`；补框架 → `02_frame.md` |
| 程序 | `doc_index.py` 生成 `01b_index.json` |
| 交 | `01_raw/fulltext_pdf.md`、`01b_index.json`、`02_frame.md` |
| 失败 | 全文无页码 / 框架无主张或时间线 |

## S1 L1 归一

区分原句定位、字段核实与事实判断。金额、时间、角色及附言逐项绑定，只能在同一回单的唯一连续交易区块内合并。独立清点格式可辨的流水、署名和结清原话，单列存疑字段。

| 项 | 内容 |
|---|---|
| 读 | `02_frame.md` |
| 模型 | 03 表一（每字段 page + why）→ 05 对位（每条 reason）→ 06 事实层 → 07 审查层 |
| 程序 | `gen_rule_table.py`（04）、`audit_targets.py`（07a）、`derive.py`（08） |
| 校验 | `check_refs`、`check_coverage`、`negative_test`、`init_run --verify` |
| 交 | 03–08 全套 |
| 失败 | 引用编造 / 漏检 / 负例未全抓 / 血缘过期 |

**禁止**：第 3、7、8 步（表二、派生、校验）不许模型介入。

## S2 L2-a 命题化＋配对

| 项 | 内容 |
|---|---|
| 读 | `06_facts.json` |
| 模型 | 抽 `propositions[]`：subject / predicate / value / asserted_by / ref / posture |
| 交 | `07b_l2_props.json`（本段 issues 可为空） |
| 失败 | 一条装两个值 / 无 ref / 主语不在 facts |

## S3 L3 要件映射

| 项 | 内容 |
|---|---|
| 读 | `06_facts.json` ＋ S2 命题的 `disputed/admitted` |
| 模型 | 分类（T）→ 能力（可采/不能单独/不可采）→ 要素（K）→ 映射（F，含 bridge） |
| 程序 | `check_l3` → `09_checks/l3.json`；`gen_l3_trace`；`gen_l3_report` |
| 校验 | `negative_test_l3` |
| 交 | `07c_l3.json`、`09_checks/l3.json` |
| 失败 | 越出闭集 / 间接档无桥 / 弃映射理由不足 |

## S4 L2-b 争点成文

| 项 | 内容 |
|---|---|
| 读 | `09_checks/l3.json` ＋ S2 命题 |
| 模型 | 裁定 `verdicts[]` → 成文 `issues[]` → 三性 `admissibility_review[]` |
| 程序 | `check_l2`（带 `--l3` 对账）→ `gen_l2_trace` → `gen_l2_report` |
| 校验 | `negative_test_l2` |
| 交 | `07b_l2_props.json`（补齐 issues）、`09_checks/l2.json` |
| 失败 | 争点只有一方 / 裁定理由 <15 字 / 三性漏审 |

## S5 L4 执行层

| 项 | 内容 |
|---|---|
| 读 | L2 的 `issues`/`procedural_matters` ＋ L3 的 `floors` |
| 模型 | 把查表选中的格子写成动作：材料名 + 责任人 + 验收判据 |
| 程序 | `check_l4` → `09_checks/l4.json`；`gen_l4_trace`；`gen_l4_report` |
| 校验 | `negative_test_l4` |
| 交 | `07d_l4.json`、`09_checks/l4.json` |
| 失败 | 缺口漏处置 / 分流方向错 / acceptance 写空话 |

## S6 最终报告

原段命中仅说明文字可以回查。展示字段缺口与出处，保留备位、转述和见闻限定，历史结清与本笔还款分别列示。逐段引用“退一步讲”时须同时写出适用前提。

| 项 | 内容 |
|---|---|
| 读 | 全部产物 |
| 模型 | 按 6 节模板写，正文去内部编号，数字单源 |
| 交 | `最终审查报告.md` |
| 失败 | 缺节 / 出现机器码 / 缺边界四条 / 给结论金额 |

六节：一 编目｜二 案件事实与当事人｜三 三性审查｜四 要件映射｜五 争点图谱｜六 后续处置。

## 报告的定位和条件试算

银行回单采用原件内的付款、收款、金额、附言与交易日期字段逐行定位，授权说明单独引用。模型撰写的正文只引用文书名，段号从原文索引生成。区分历史实际抵充与条件试算。跨利率规则生效日按段说明保护标准，逐次冲息、冲本并更新余额，列出费用、逾期及争议本金假设。试算不得写回已查明账目。
