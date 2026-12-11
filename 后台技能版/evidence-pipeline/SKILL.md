---
name: evidence-pipeline
description: 证据审查总入口（编排器）。接一份原始案卷，按固定顺序驱动 L1 归一 → L2-a 命题配对 → L3 要件映射 → L2-b 争点成文 → L4 执行层 → 最终报告；每段只读上一段产物、自动校验、盖章留痕，哪一段断了就停在哪并报卡点。只固化顺序与产物衔接，不写任何审查逻辑。触发词：接新案卷、跑一遍卷宗、完整审查、全流程审查、pipeline、按顺序审查、证据审查总入口、从卷宗到报告。
---

# 证据审查总入口

## 0. 这个 skill 解决什么

四层能力已经各自成熟：L1 归一、L2 争点、L3 映射、L4 处置。但它们之间的**顺序**只写在各自的「边界」章节里一句话带过，落地时靠人记。

人一记就出两种错：**跑串顺序**（把 L2 整段跑完再跑 L3，L3 拿不到命题的 disputed/admitted）、**漏跑或拿旧版**（直接拿 `06_facts.json` 上 L3，跳过 L2-a）。

本 skill 只做一件事：**把顺序固化成机器检查点**。不判断案情，不抽取、不映射、不分流——那些仍由四层各自的 skill 完成。

## 1. 它不是什么

| 不做 | 谁做 |
|---|---|
| 归一、对位、判同义 | `evidence-audit-pipeline`（L1） |
| 抽命题、配对、裁定、成文 | `evidence-issue-map`（L2） |
| 证据→要件映射、支撑下限 | `evidence-mapping-l3`（L3） |
| 缺口分流、门槛裁决 | `evidence-disposition`（L4） |

**编排器里出现任何案情判断，都是越界。** 它只回答三件事：下一步是谁、上一步交齐没有、这一段过没过。

## 2. 案由路由

入口先认案由，再决定走哪条 stage 序列。

| 案由 key | 名称 | 状态 |
|---|---|---|
| `civil_lending` | 民间借贷（民事证据卷） | ✅ 已实现，唯一可用 |
| `criminal` | 刑事案卷 | ⏳ 只留挂载位，未实现 |
| `civil_other` | 其他民事案由 | ⏳ 只留挂载位，未实现 |

认不出、或认出未实现的案由：**停，报「案由未实现」，不硬套民间借贷的 F 表。** 换案由要重做要件表、谓词表、分流表，硬套的结论字对意错。

新增案由 = 在 `scripts/orchestrate.py` 的 `CASE_TYPES` 里加一条 stage 序列，不动本文件的通用规则。

## 3. 顺序（唯一权威）

```
原始案卷
  → S0 摄入
  → S1 L1 归一              → 06_facts.json
  → S2 L2-a 命题化＋配对     → 07b_l2_props.json（propositions）
  → S3 L3 要件映射           → 07c_l3.json ＋ 09_checks/l3.json
  → S4 L2-b 争点成文         → 07b_l2_props.json（issues）＋ 09_checks/l2*.json
  → S5 L4 执行层             → 07d_l4.json
  → S6 最终报告              → 最终审查报告.md
```

**S2/S3/S4 是交错的，不许压成 L2→L3。** 理由：L3 要读 L2-a 送出的 `disputed/admitted` 才收得窄分母；L2-b 要读 L3 的 `support/against` 才反推得出定性争点。整段跑完再补，两层各自 `error: 0`、合起来是错的。

## 4. 每段契约

| 段 | 读什么 | 模型做什么 | 程序做什么 | 交什么 | 算过 |
|---|---|---|---|---|---|
| S0 | 原始卷宗 | 转带页码全文；补框架主张/时间线 | 编目名单 `doc_index.py` | `01_raw/fulltext_pdf.md`、`01b_index.json`、`02_frame.md` | 全文有页码，框架有主张与时间线 |
| S1 | `02_frame.md` | 表一、对位、事实层、审查层 | 表二、审计清单、派生、四类校验、负例 | `03`–`08` ＋ `09_checks/*` | `check_refs`/`check_coverage`/`negative_test` 全过，`init_run --verify` 血缘完整 |
| S2 | `06_facts.json` | 抽命题（一条一值） | — | `07b_l2_props.json` 的 `propositions[]` | 每条命题有 ref、主语合法 |
| S3 | `06_facts.json` ＋ S2 命题 status | 分类、能力、要素、映射 | 校验、过程文件、举证说明、负例 | `07c_l3.json`、`09_checks/l3.json` | `check_l3` 结构错误为 0 |
| S4 | `09_checks/l3.json` ＋ S2 命题 | 裁定、成文、三性 | 校验、过程文件、争点图谱、负例 | `07b_l2_props.json` 的 `issues[]`、`09_checks/l2*.json` | `check_l2` 结构错误为 0 |
| S5 | L2 `issues`/`procedural_matters` ＋ L3 `floors` | 把选中格写成材料名与验收判据 | 校验、过程文件、处置建议、负例 | `07d_l4.json`、`09_checks/l4*.json` | `check_l4` 结构错误为 0 |
| S6 | 全部产物 | 按 6 节模板写成法官可读报告 | 去编号、单源计数 | `最终审查报告.md` | 六节齐全、无内部编号、边界四条例齐 |

## 5. 产物命名（硬约定）

命名不统一，下游就接不上。**编排器强制以下文件名，不许自定：**

```
run/
  00_manifest.json
  01_raw/fulltext_pdf.md
  01b_index.json
  02_frame.md
  03_table_external.json   04_table_rule.json   05_alignment.json
  06_facts.json            07a_audit_targets.json 07_audit.json   08_derived.json
  07b_l2_props.json        07c_l3.json            07d_l4.json
  09_checks/l3.json        ← 唯一 L3 校验结果，L2-b 与 L4 都读它
  09_checks/l2.json        09_checks/l4.json
  09_checks/{refs,coverage,negative_test}.json
  10_L1_归一报告.md         10_L2_争议焦点图谱.md   10_L3_举证情况说明.md   10_L4_处置建议.md
  最终审查报告.md
```

> **L1 报告的文件名**：默认 `10_report.md`；与 L2–L4 三份并列时建议写成 `10_L1_归一报告.md`，否则四份报告放在一起看不出哪一份属于 L1。

**`07c_l3.json` 是 L3 唯一映射产物，`09_checks/l3.json` 是 L3 唯一校验结果。** 过去出现过 `l3.json`、`l3_from_v6.json` 各写各的，L4 的 `--l3` 写死 `09_checks/l3.json` 就对不上。

## 6. 失败即停

任何一段不满足「算过」，就地停，不许带病往下走：

```
× 前置产物不存在        → 停，报缺哪个文件
× 校验退出码非 0        → 停，打印失败项，不进入下一段
× 血缘 --verify 报过期  → 停，回退修上游，不许改下游凑
× 案由未实现            → 停，不套模板
```

停下来的处理原则：**改上游、重跑该段，不改已完成的产物。** 要改就新开一次 run，两次都在，对比即证据。

## 7. 命令

```bash
S=<本 skill>/scripts

# 建 run（同时写 progress.json）
python $S/orchestrate.py --new 案例四 --source 卷宗.docx --base ../../runs

# 看整条链的计划（打印 stage 顺序 + 每段要交什么）
python $S/orchestrate.py --plan

# 看进度（哪段 done、哪段卡住）
python $S/orchestrate.py --status --run <run目录>

# 问下一步做什么（模型任务 + 程序命令）
python $S/orchestrate.py --next --run <run目录>

# 校验当前段并自动推进（过则 done，不过则 failed 并打印）
python $S/orchestrate.py --check --run <run目录>

# 模型手工标记（模型段做完但无程序校验时用）
python $S/orchestrate.py --mark S0 done --run <run目录>
```

每段内部的模型任务与程序命令细则见 `references/stages.md`；各层自己的 SKILL 仍是该层唯一权威。

## 8. 不能声称

- **不能声称编排器审了案。** 它只排队、传文件、盯检查点；判断全在四层里。
- **不能声称顺序通过了就结论对。** 顺序只防「跑串」，防不了「每层都做错但格式合法」。
- **不能声称跨案由通用。** 目前只有 `civil_lending` 真正可用；刑事与其他民事是挂载位。
- **不能声称全自动。** 模型段（抽取、映射、成文）仍由 agent 完成，编排器负责不让它漏步、跑串、拿旧版。
- **不能声称产物可跨案比较。** 要件表、谓词表、分流表都锚定民间借贷。

## 9. 文件

| 文件 | 内容 |
|---|---|
| `scripts/orchestrate.py` | 案由路由、stage 序列、前置检查、进度记录、校验驱动 |
| `references/stages.md` | 每段的输入输出、模型任务、程序命令、失败条件 |
| `KNOWN_LIMITS.md` | 已知盲区与不该用的场合 |
