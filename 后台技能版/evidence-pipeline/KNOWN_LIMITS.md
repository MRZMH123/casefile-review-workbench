# 已知盲区 / 什么案子不该用

## 这个编排器保证什么

- **只保证顺序**：不跑串（L2 整段跑完再 L3）、不漏段、不拿旧版当输入。
- **不保证结论**：每段格式合法但判断做错，编排器看不出来。它只查产物在不在、校验过不过。

## 已知盲区

1. **L2-a → L3 的 status 接口未在 L3 侧完整落地。**
   L2 的设计允许把命题标 `disputed/admitted` 送给 L3 收窄分母，但 L3 的 `check_l3.py` 目前主要读 facts 的 `claims/defenses`。所以现阶段 L2-a / L3 的分段**保证的是顺序正确**，不等于 L3 真的消费了 status。报告里 L3 的分母可能偏宽，需人工看 `activation_trace`。

2. **L2 是一个文件、两段写。**
   `07b_l2_props.json` 在 S2 先写 `propositions`，S4 补 `issues`。如果 S2 写完直接跑 `check_l2`，会因为没有 issues 报缺口——这是正常的，S2 不做 L2 校验。

3. **S0 的 doc_index 命令参数未在编排器里写死。**
   `doc_index.py` 的 CLI 随卷宗格式变，S0 只查产物存在，不自动跑。agent 按 `doc_index.py --help` 执行。

4. **校验命令的脚本名以各层实际为准。**
   `check_quotes.py`、`gen_field_guide.py` 是可选步骤，未放进默认 checks；需要时手工跑。

## 什么案子不该用

- **非民间借贷案由**：刑事、行政、破产、其他民事，目前只有挂载位。硬套会重做错的 F/T/K 表。
- **无真实卷宗的模拟题**：这套流程锚定真实证据卷（页码、编号、签名）。纯事实描述的模拟场景没有 ref 可落，L1 会大面积 `null`。
- **要求给结论的场合**：编排器链路的终点是「卷内有什么、缺什么」，不给胜负、不给应还金额。

## 改了上游怎么办

- **不许事后改已完成的 run。** 要改就新开一次，两次都在，对比即证据。
- 新开一次 = `--new 案例X v2 --source 同一卷宗`，`progress.json` 重新记。

## 加案由怎么加

1. 在 `scripts/orchestrate.py` 的 `STAGES` 里加该案由独有的段（或复用 S0/S1 的摄入归一）。
2. 在 `CASE_TYPES` 里把 `stages` 填成序列，删掉 `implemented: False`。
3. 同步改 `references/stages.md`，写清该案由的模型任务与校验命令。
4. 在 SKILL.md 第 2 节的表里把状态改成 ✅。
