# 三层字段清单

## 一、一个字段属于哪层，只看一个判据

| 这个值 | 属于 |
|---|---|
| 能在卷宗里找到原文 | **事实层** |
| 找不到原文，但记录的是"我们有多确定" | **审查层** |
| 找不到原文，是算出来的 | **派生层** |

举例：

- 卷里写着"被告吴海涛到庭"→ 事实层（有出处）
- "这个人我们没认出来"→ 审查层（卷宗不会这么写）
- "实际到手 73 万"→ 派生层（三笔加起来）

**容易分错的一条**：某个字段被规则使用，不代表它属于规则层。`appearance`（出庭状态）被 L1 拿来当判据（没出庭的人可能不用建 ID），但它记的是事实，归事实层。

---

## 二、事实层

从卷宗读出来的东西。**每格必须挂 `ref`。**

### `parties[]` 主体

| 字段 | 类型 | 说明 |
|---|---|---|
| `party_id` | string | 主键 |
| `procedural_roles[]` | array | 诉讼地位，可多个（本诉被告＋反诉原告） |
| `substantive_role` | enum | 实体角色：出借人／借款人／保证人／配偶／其他／未明。**与诉讼地位分开记**——同一人可以既是被告三又是保证人，压成一栏就分不出谁该承担什么责任 |
| `names[]` | array | **卷内出现过的所有称法**，每条带 `ref`。不叫"别名"，因为别名预设了"是同一个人"，那正是归一的结论 |
| `identity_tokens[]` | array | 身份证号、出生年、住址等身份要素 |
| `relation_stated[]` | array | 卷内明载的当事人间关系（`「系被告一之妻」「同村邻居」`），每条带 `to_party_id` 和 `ref`。夫妻共同债务与保证责任都要用它。**"卷内未载"本身是信息**，写 `null` 不等于没这一栏 |
| `occupation_stated` | string | 卷内明载的职业。夫妻共同债务要看是否共同经营；空白与"无业"不是一回事 |
| `appearance_stated` | enum | 到庭／未到庭／未列当事人（**有出处**） |
| `agent` | object | 代理人及授权范围 |

### `documents[]` 文书 ／ `carriers[]` 载体

**文书和载体必须分开。** 同一份借条的原件、复印件、手机照片，是"一份文书、多个载体"。争点常常就在载体上。

| `documents[]` | 说明 |
|---|---|
| `doc_id` | 文书 ID（内容同一性） |
| `doc_type` | 借条／收条／转账凭证／合同／笔录 |
| `supersedes` | 换条关系：新条指向旧条 |

| `carriers[]` | 说明 |
|---|---|
| `carrier_id` | 载体 ID |
| `doc_id` | 承载哪份文书 |
| `carrier_type` | 原件／复印件／照片／残片／电子件 |

### `loans[]` 借款笔次

`loan_id`、`agreed_at`、`agreed_amount`、`due_date`、`purpose_stated`、`writing_type`

### `deliveries[]` 交付 ／ `allocations[]` 归属

**交付必须独立成表，不能嵌在借款里。**

一笔借款可由多笔交付构成，一笔交付也可能对应多笔借款——这是多对多，嵌套装不下。

| `deliveries[]` | 说明 |
|---|---|
| `delivery_id`、`occurred_at` | 主键与发生时点 |
| `amount` | **这一笔钱本身的金额**。与 `allocations.amount` 不是一回事：后者是"这笔钱里有多少归某笔借款" |
| `method` | 现金／转账／微信／支付宝／票据／其他。**它决定举证难度**——大额现金是常见争点 |
| `status` | `有凭证` ／ `仅主张` ／ `有争议`。派生层靠它分口径：非"有凭证"的不得计入 `certified_sum` |
| `payer_relation` | 付款人与出借人的关系（第三方代付必填） |

| `allocations[]` | 说明 |
|---|---|
| `delivery_id` / `repayment_id` | 哪一笔钱 |
| `loan_id` | 归到哪笔借款 |
| `amount` | 这笔钱里有多少归它 |
| `basis` | `卷内明示` ／ `推定`。**标"推定"的必须能被复核**，否则复核的人不知道该改哪一步 |

### `repayments[]` 还款

`repayment_id`、`paid_at`、`amount`、`method`、`payer`

### `settlements[]` 结清类文书

**结清不是借款的属性，是文书行为。** 挂在 `loans[]` 上必然塞不下：

- 一笔借款可以被两份文书分别处理（先结利息，再结本金）→ 一对多
- 一份对账单可以一次了结多笔 → 多对一

所以独立成表。它记的不是"这笔债怎么样了"，而是"这张纸上写了什么"。

| 字段 | 说明 |
|---|---|
| `settlement_id`、`doc_id` | 主键；哪份文书（收条／结清单／结算借条／对账单） |
| `settle_kind` | `结清`／`部分清偿`／**`换条`**／`不明` |
| `settled_loan_ids[]` | 了结哪几笔，可多笔，也可为零 |
| `closed_amount` | 载明的了结金额，可为 `null` |
| `amount_stated` | **文书上到底写没写金额**（true／false） |
| `settled_scope` | `本息`／`本金`／`利息`／`不明` |
| `successor_loan_id` | 换条时新成立的是哪一笔，其余情形必须 `null` |

**`换条` 必须单列，不许并进"结清"。** 以本案为例：DOC09 是结算借条，把 L2 的 500 000（本金 320 000 ＋ 计入利息 80 000）换成 L2X 的 400 000。它是**债务更新**，不是清偿。记成"已结清 L2"，会同时造成两个错误：L2 的 500 000 在账上凭空消失，L2X 的 400 000 又像凭空出现的新交付。**两个数同时错，而账面看不出破绽。**

**`amount_stated` 比 `closed_amount` 更重要。** 本案 DOC16 收条只写「今收到吴海涛交来 2017 年 6 月 5 日借款之全部本息」，没有数字。这是最常见的一类：债确实了了，金额无从得知。缺这一栏，派生层只能报 `uncomputable`，等于告诉承办人"不知道结没结"——而卷里那份收条明明写着"全部本息"。

**`settled_scope` 不许合并。** 结利息不消灭本金。本案 DOC17 收条只结利息 60 000，若与本息一并结清的 DOC16 混成一栏，本金余额会多减一笔。

### `claims[]` 诉请

结论位要逐项对应，不能只有"原告请求 92 万"一句话。

| 字段 | 说明 |
|---|---|
| `claim_id`、`kind`、`item` | 主键；`本诉`／`反诉`；项目（借款本金／利息／违约金） |
| `amount` | 该项金额 |
| `calc` | 怎么算出来的（`本金 920000 × 月息 2% × 30 个月`）；写不出就留 `null` |
| `by` | **谁提的**（原告／被告／第三人） |
| `stated_in` | **写在哪**（`DOC03 起诉状`） |
| `ref` | 出处 |

**`by` 和 `stated_in` 必须分开。** 起诉状里转述被告的话，"谁说的"和"在哪写的"不是一回事——自认的效力取决于前者。

### 其他

`evidence_items[]`（编目条目）、`interest_agreements[]`（利率约定）、`securities[]`（担保）、`refs[]`（出处总表）

---

## 三、审查层

记录"核到哪一步、哪里没核清"。**每条必须带 `target` 指针，指回事实层的具体一格。**

### 归一痕迹 `identity_checks[]`

| 字段 | 说明 |
|---|---|
| `target` | 被核的那一格（`parties.P1.names[2]`） |
| `state` | `confirmed_same`／`confirmed_diff`／`unresolved` |
| `matched_tokens[]` / `conflict_tokens[]` / `missing_tokens[]` | 吻合的／冲突的／**想核但卷里没有的** |
| `reason` | `unresolved` 时必须写清缺什么 |
| `impact` | `none`／`principal`／`standing`／`guarantee`／**`unassessed`** |

**`impact` 用「未评估」而不是留空**：凡出现就建，影响是否及于结论由后续判断，不许在建立记录时先下结论。

### 日期疑点 `date_issues[]`

`target`、`type`（约指／两书记载不符／正文与诉请不符／历法不明）、`affects`（时效／利息起算／管辖／无影响）、`refs[]`（**至少两条**，不符必须两个出处都列）

### 同额查重 `duplicate_checks[]`

`same_amount`、`members[]`（由程序填）、`is_parallel`／`is_split`／`is_repay_as_new`（由模型填）、`verdict`、`reason`

**程序负责找出所有同额组，模型负责判这是不是同一笔。** 程序一找出来，模型就躲不开。金额完全相同的两笔，才可能是同一笔的两种记载；拆分与合并的疑点依凭证与时间在个案中判断，不靠穷举组合提示。

### 争点 `assertions[]` ／ `conflicts[]`

`assertions[]`：`target`、`value_stated`（**原样，不许换算**——写"月息三分"就记三分）、`asserted_by`、`stated_in`、`is_admission`

**`asserted_by` 和 `stated_in` 必须分开**：起诉状里转述被告的话，"谁说的"和"在哪写的"不是一回事。自认的效力取决于谁说的。

`conflicts[]`：`target`（程序填）、`assertion_ids[]`、`type`、`severity`、`handling`、`note`

### 映射 `mappings[]`

`evidence_id`、`target`（要件）、`grade`（直接／间接／仅相关）、`bridge`（**间接档必填**）

**桥的验收标准：写成一句能被对方反驳的话。**

```
❌ 银行流水 → 交付成立
✅ 银行流水 → 间接支撑交付。桥：原告主张该笔即本案借款，被告当庭认可；
   若桥倒，降为仅相关。
```

### 载体可采性 `carrier_review[]`

**逐份记，不许用一句"证据能力已核"盖住五份复印件。**

| 字段 | 说明 |
|---|---|
| `carrier_id`、`carrier_type` | 哪一份载体 |
| `state` | `已核`／`未核`／`原件在卷` —— **写"未核"也是有效记录**，它不是失败，是结论 |
| `reason` | 为什么没核成（原件在被告处／未核原始载体） |
| `impact` | `none`／`principal`／`unassessed` |

判据是"有没有这一条"，不是"有没有核成"。G1 只有一个总状态，管不到具体哪一份。

### 闸门 `gates[]`

八道：G1 证据能力 → G2 定性 → G3 合意 → G4 交付 → G5 本金 → G6 利息 → G7 阻却与抗辩 → **G8 虚假诉讼**（法院依职权，不受自认约束）

`status` 允许"被闸门拦下"。**一个跑不完的审查本身就是结论。**

### 运行元数据 `meta`

`run_id`、`rule_version`、`started_at`、`mode`

---

## 四、派生层（不可填，只能算）

| 派生值 | 算式 |
|---|---|
| `actual_received` | `Σ allocations.amount where loan_id = 本笔` |
| `balance` | `Σ交付 ≡ Σ约定 − 书面差额`，**不平必报，不许自动调平** |
| `is_within_cap` | 按合同成立时点分段（2020-08-20）算 LPR 四倍，**算不出报 `cap_uncomputable`，不许默认未超** |
| `claim_total` | Σ 诉请分项 |
| `allocation_result` | 按 561 条顺序（费用→利息→本金）抵充 |
| `closure_state` | `priced`（结清且载明金额）、`unpriced`（结清而金额未载）、`partial`（部分清偿或仅结利息）、`refinanced`（换条）、`unresolved`（性质待核）、`open`（无记录）。金额和范围逐份按正文保存，部分清偿不能把整笔债务改为结清。 |

**`unpriced` 不等于 `uncomputable`。** 前者是"债已了结、金额未载"，是案件事实；后者是"有算式、缺参数"。把前者报成后者，等于把一份写着"全部本息结清"的收条讲成"不知道结没结"。

**每个值必须带 `formula`。**

---

## 五、变量总表（表二的来源）

表二共 40 个字段，程序照下表逐字生成，不许增删。

| 落点 | 数量 | 是哪些 |
|---|---|---|
| **事实层** | 30 | `party_id`、`names`、`identity_tokens`、`procedural_roles`、`substantive_role`、`appearance_stated`、`relation_stated`、`occupation_stated`、`loan_id`、`delivery_id`、`delivery_amount`、`delivery_method`、`delivery_status`、`supersedes`、`doc_id`、`carrier`、`delta`、`delta_reason`、`calendar`、`dates`、`allocations`、`payer_role`、`claims`、`settlement_id`、`settle_kind`、`settled_loan_ids`、`closed_amount`、`amount_stated`、`settled_scope`、`successor_loan_id` |
| **审查层** | 7 | `identity_state`、`unresolved_alias`、`date_certainty`、`same_amount_check`、`revisions`、`assertion_attribution`、`carrier_review` |
| **派生层** | 3 | `actual_received`、`id_checks`／`balance`、`closure_state` |
| **合计** | **40** | |

### 不收录的字段

| 字段 | 不收的理由 |
|---|---|
| `evidence.prove_object_stated` | 证据清单"证明内容"栏，是映射层的输入，不是新增事实字段——表一 `catalog[]` 已承载；对位时应判 A 或 B/noise |
| `deliveries.funding_source` | 资金来路只在"套取信贷资金转贷"这类抗辩下才用，不是通用字段；按需写进 `open_items` |
| `party.other_cases` | 职业放贷要算"同一出借人一定期间案件数"，基数在别的案卷里，属跨案数据，本案 schema 不收 |

这三条写在 `04_table_rule.json` 的 `not_included` 里，运行时可查。
