# 字段与卷宗的对照

> ‹案件标识› · ‹案号› · 卷宗 ‹总页数› 页
> 配套：`06_facts.json`（事实层）、`07_audit.json`（审查层）、`08_derived.json`（派生层）

## 读之前

三句话：

- 凡从卷宗摘出的内容，必附原文 `quote` 和页码 `page`，可逐字比对。
- 凡算出的数字，必附算式 `formula`，可拿计算器复核。
- 没查成的事记在 `open_items`，不混进结论。

本案标识：`run_id` = ‹›，`rule_version` = ‹›，`mode` = ‹›。

› 若 `run_id` 与目录名不一致，在此写明原因与以何为准；一致则整句删去。

---

## 一、文书、载体、出处

三样东西是同一件事的三层，先分清。

| 字段 | 卷宗里对应 | 本案 |
|---|---|---|
| `doc_id` | 一份独立文书 | ‹› |
| `carrier_id` | 这份文书在卷里以什么形态存在 | ‹› |
| `ref_id` | 卷宗某页上的某一句原文 | ‹› |

`refs[]` 是全部出处的总表，本案 ‹n› 条。别处写 `ref: "R28"`，即此表第 28 条。此表只被引用，不反向记录谁用了它。

一条出处三个子栏：

| 子栏 | 含义 | 例 |
|---|---|---|
| `page` | **卷宗页码**（‹总页数› 页中的第几页），不是文书自标页码 | ‹› |
| `quote` | 原文照抄，一字不动 | ‹› |
| `doc_id` | 这句出自哪份文书 | ‹› |

`carriers[]` 是全卷 ‹n› 份载体清单。`carrier_type` 取原件／复印件／打印件／电子件；`note` 记特殊情况，如"原件在被告处（卷内无原件）"。

`documents[].doc_type` 记文书种类（借条、收条、起诉状…），`supersedes` 记"这份取代了哪一份"。

---

## 二、案件登记、诉请、当事人

### 案件登记 `case`

| 字段 | 含义 | 本案 |
|---|---|---|
| `docket_no` | 案号 | ‹› |
| `cause` | 案由 | ‹› |
| `court` | 法院 | ‹› |
| `filed_at` | 立案日 | ‹› |
| `page_total` | 卷宗总页数 | ‹› |

所有 `page` 应在 `page_total` 之内，超出即为编造。

### 诉讼请求 `claims[]`

| 字段 | 含义 | 例 |
|---|---|---|
| `claim_id` / `by` / `kind` | 编号／谁提／本诉或反诉 | ‹› |
| `item` / `amount` | 请求事项／金额 | ‹› |
| `calc` | 金额的算法（起诉状写了才有） | ‹› |
| `stated_in` / `ref` | 写在哪份文书／出处 | ‹› |

本诉与反诉分开记，抵销是裁判的事。

### 当事人 `parties[]`

| 字段 | 含义 | 例 |
|---|---|---|
| `party_id` | 编号 | ‹› |
| `procedural_roles` | 诉讼身份 | ‹› |
| `substantive_role` | 实体身份 | ‹› |
| `names[]` | **各种称法，每个带出处** | ‹› |
| `identity_tokens[]` | 身份要素（`kind`／`value`／`ref`） | ‹› |
| `agent` | 代理人（`name`／`authority`／`ref`） | ‹› |
| `occupation_stated` | 职业 | ‹› |
| `relation_stated` | 当事人间的实体关系 | ‹› |
| `appearance_stated` | 到庭情况 | ‹› |

诉讼身份与实体身份必须分开：同一人可在本诉是被告、反诉是原告。

`names` 记"卷里怎么叫他"，`identity_tokens` 记"凭什么认定是他"。

后三个 `*_stated` 栏，空即"卷里没记载"，不是"没有这回事"，不许推断。

授权范围要看：特别授权可代为承认、放弃、变更诉请与和解，一般授权不可以。

---

## 三、钱的流转

### 借款 `loans[]`（借条上写的）

| 字段 | 含义 | 例 |
|---|---|---|
| `loan_id` | 编号 | ‹› |
| `agreed_at` / `due_date` | 借款日／还款期限 | ‹› |
| `agreed_amount` | **借条纸上写的金额** | ‹› |
| `purpose_stated` / `writing_type` | 用途／凭证形式 | ‹› |
| `ref` | 出处 | ‹› |

> **`agreed_amount` 是纸上写的数，不是到手的数。** 本案借条 ‹›，当日实转 ‹›，差 ‹› 为 ‹理由›。把它当本金，等于把利息算进本金。到手多少看 `deliveries.amount`。

### 交付 `deliveries[]`（钱实际怎么给的）

| 字段 | 含义 | 例 |
|---|---|---|
| `delivery_id` / `loan_id` | 编号／算给哪笔借款 | ‹› |
| `occurred_at` / `amount` | 交付日／**实际交付额** | ‹› |
| `method` | 转账／现金 | ‹› |
| `payer` / `payee` / `payer_relation` | 付款人／收款人／与当事人关系 | ‹› |
| `memo` | 转账附言 | ‹› |
| `ref` | 出处 | ‹› |

一笔借款可分次交付，故笔数金额未必对得上，差额本身是要解释的对象。

### 交付凭证状态 `status`（三态）

| 取值 | 含义 | 后果 |
|---|---|---|
| `有凭证` | 有转账记录、收条等 | 计入 `certified_sum` |
| `仅主张` | 只有陈述，对方未否认 | 不计入凭证口径，也非"没这回事" |
| `有争议` | 无凭证且对方明确否认 | 计入 `unproven_sum` |

本案 ‹哪一笔是哪种，简述›。

配套：`status_basis` 记判定依据，`asserted_by`／`denied_by` 记谁主张谁否认，`asserted_only`（旧字段）、`funding_source`／`funding_ref` 记资金来源。

### 还款 `repayments[]`

`repayment_id`、`paid_at`、`amount`、`method`、`payer`、`memo`、`ref`。本案 ‹举一笔›。

还款与交付是两回事，且存在先息后本的抵充顺序，故须再归到具体债上。

### 归属 `allocations[]`（把钱算到哪笔债上）

| 字段 | 含义 | 例 |
|---|---|---|
| `allocation_id` | 编号 | ‹› |
| `delivery_id` / `repayment_id` | 被归的那笔钱 | ‹› |
| `loan_id` | 归到哪笔借款 | ‹› |
| `amount` | 归过去的金额 | ‹› |
| `basis` | **`卷内明示` 或 `推定`** | ‹› |
| `note` / `ref` | 说明／出处 | ‹› |

标"推定"的不算错，但须写清依据，否则复核者不知该改哪一步。

### 利息约定 `interest_agreements[]`

| 字段 | 含义 | 例 |
|---|---|---|
| `ia_id` / `loan_id` | 编号／对应借款 | ‹› |
| `rate_stated` | **原文怎么写的** | ‹› |
| `rate_monthly` | 折算成小数 | ‹› |
| `is_capitalized` | 利息有否计入本金 | ‹› |
| `capitalized_note` | 记载原文 | ‹› |

原文与折算值分开存：不一致即换算有误，不能拿折算值当原文。

### 担保 `securities[]`

| 字段 | 含义 | 例 |
|---|---|---|
| `sec_id` / `loan_id` | 编号／对应借款 | ‹› |
| `type` | 保证／抵押／质押 | ‹› |
| `guarantor_party_id` | 保证人 | ‹› |
| `mode_stated` | **约定的保证方式** | ‹› |
| `period_stated` | **约定的保证期间** | ‹› |
| `note` / `ref` | 说明／出处 | ‹› |

> **两个空栏目的后果重于填字。** `mode_stated` 空 → 按民法典 686 条推定为**一般保证**，保证人享有先诉抗辩权（须先就主债务人财产强制执行无效果）。`period_stated` 空 → 按 692 条为**主债务履行期届满之日起六个月**。
>
> 空不是"没有担保"，是"按法定推定办"。

---

## 四、结清与换条

结清是一份文书对若干笔债的处理，故单独成表，不挂在借款上。

### `settlements[]`

| 字段 | 含义 | 例 |
|---|---|---|
| `settlement_id` / `doc_id` | 编号／哪份文书 | ‹› |
| `settle_kind` | **结清／部分清偿／换条** | ‹› |
| `settled_loan_ids` | 处理了哪几笔债 | ‹› |
| `closed_amount` | 载明金额 | ‹› |
| `amount_stated` | **文书上写没写金额** | ‹› |
| `settled_scope` | 本金／利息／本息 | ‹› |
| `successor_loan_id` | 换条后的新债 | ‹› |
| `ref` | 出处 | ‹› |

### 三种性质的后果

| 取值 | 法律性质 | 钱怎么算 | 本案 |
|---|---|---|---|
| `结清` | 债务因清偿消灭 | 若有载明金额则入平账 | ‹› |
| `部分清偿` | 消灭一部分 | 只扣对应部分，本金不动 | ‹› |
| `换条` | **债务更新**：旧债消灭、新债产生 | **不算已还**，新债另立 | ‹› |

> **`换条` 记成"结清"，账面会出一个看不出的错。** 本案 ‹旧债金额›，后有 ‹新债金额› 结算借条（本金 ‹›＋利息 ‹›）。若记为"已结清 ‹新债金额›"：旧债的 ‹旧债金额› 消失，新债的 ‹新债金额› 仍在未还之列，一减一加恰被"结清"抵掉，**平账通过而本金少算 ‹差额›**。

换条两头都要留指针，缺一头即断：

| 字段 | 位置 | 指向 | 本案 |
|---|---|---|---|
| `successor_loan_id` | 结清文书上 | 旧债 → 新债 | ‹› |
| `supersedes_loan` | 新债上 | 新债 → 旧债 | ‹› |
| `supersedes_doc` | 新债上 | 新债由哪份文书生出 | ‹› |

### `amount_stated` 与 `closed_amount`

写了数字 → `true`，`closed_amount` 有值（本案例：‹›）。没写 → `false`，为空（本案例：‹›）。

**空不是零**，是"债已了结、了结多少无从得知"。

---

## 五、算出来的数

派生层每格皆 `{v, formula}`：`v` 是结果，`formula` 是算式原文。只有结果没有算式的，该数多半不是算出来的。

### 逐笔三数

| 字段 | 算的是 | 例 |
|---|---|---|
| `actual_received` | 该笔实际到手合计 | ‹› |
| `gap` / `gap_reason` | 借条金额与实到之差／理由 | ‹› |
| `gap_explained` | 差额解释通了没有 | ‹› |
| `repaid_allocated` | 已归到该笔的还款 | ‹› |

`gap_explained` 为 `false` 的，其差额须留在"不明差额"，不得用别处巧合抹平。

### 合计 `balance_total`

| 字段 | 算的是 | 本案 |
|---|---|---|
| `agreed_sum` | 借条金额合计 | ‹› |
| `delivered_sum` | 实际交付合计 | ‹› |
| `certified_sum` | **仅计有凭证的** | ‹› |
| `asserted_only_sum` | 仅主张未否认 | ‹› |
| `disputed_sum` | 有争议 | ‹› |
| `unproven_sum` | 主张未证成合计 | ‹› |
| `gap_book` / `gap_evidenced` | 账面差／凭证口径差 | ‹› |
| `explained` / `verdict` | 差额解释／结论 | ‹› |

> **两个差额必须分开报。** 账面差 ‹›（‹成因›），凭证口径差 ‹›（‹成因›）。只报前者，等于把 ‹› 当成已证成。

### 其他派生

- `claim_total` / `counterclaim_total`：本诉 ‹›（‹加法›），反诉 ‹›（‹加法›）。
- `cap`：本案为 ‹›，`reason` 是 ‹›。`forbidden` 记禁令：不许默认未超上限。**缺证据不能变成对一方有利的结论。**
- `allocation_result`：`computable` 为能算的（‹例›），`uncomputable` 为算不了的及原因（‹例›）。

### 结清状态 `closure`

| 取值 | 含义 | 本案 |
|---|---|---|
| `priced` | 文书载明金额，可入平账 | ‹› |
| `refinanced` | 换条，旧债被新债取代 | ‹› |
| `unpriced` | **文书称已了结，未写金额** | ‹› |
| `unresolved` | 有文书但性质或范围不清 | ‹› |
| `open` | 无结清文书 | ‹› |

> **`unpriced` 与 `uncomputable` 不同。** 前者是卷宗事实层面的空白（文书没写），后者是计算层面缺参数（缺 LPR）。前者补文书或问当事人，后者补市场数据。

每笔另有：`detail` 明细（`settlement_id`、`settle_kind`、`settled_scope`、`amount_stated` 等）、`docs` 文书编号、`why` 理由、`crosscheck` 交叉核对。

`crosscheck` 只在金额可算时有意义。本案：‹›。

`closure_summary`：`counts` 为五态计数（‹›），`settlements_recorded` 为结清文书份数（‹›），`note` 说明 unpriced 与 uncomputable 之别，`warning` 为自动提示（‹›）。

---

## 六、归一：谁是谁

`identity_checks[]` 每条回答"卷里这个称法，是不是这个当事人"。本案 ‹n› 条：认定同一人 ‹n› 条，认不出 ‹n› 条，认定不同 ‹n› 条。

| 字段 | 含义 | 例 |
|---|---|---|
| `target` | 被判断的格子（`.entity` 表／`.id` 主体／`.path` 称法） | ‹› |
| `state` | **结论三态** | ‹› |
| `matched_tokens` | 对上了什么 | ‹› |
| `conflict_tokens` | 矛盾在哪 | ‹› |
| `missing_tokens` | 缺什么所以认不出 | ‹› |
| `reason` | 说明 | ‹› |
| `impact` | 影响等级 | ‹› |

| `state` | 含义 |
|---|---|
| `confirmed_same` | 认定同一人，须写对上什么 |
| `confirmed_diff` | 认定不同人，须写矛盾在哪 |
| `unresolved` | **认不出，即无依据判断，不是"认为是两个人"** |

| `impact` | 含义 |
|---|---|
| `principal` / `standing` / `guarantee` | 影响主体认定／诉讼主体资格／保证人身份 |
| `none` | 查过，无影响 |
| `unassessed` | **尚未评估（不等于无影响）** |

本案 ‹编号› 即 `unresolved`：`missing_tokens` 为 ‹›，卷内仅有 ‹› 这类代称。

---

## 七、证据与争点

### 证据目录 `evidence_items[]`

| 字段 | 含义 | 本案 |
|---|---|---|
| `evidence_id` / `evidence_no` | 内部编号／举证方编号 | ‹› |
| `prove_object_stated` | **举证方自述的证明目的** | ‹› |
| `doc_id` / `page` / `note` | 对应文书／页码／备注 | ‹› |

`prove_object_stated` 是原告说的，不是法院认的。

### 证据指向 `mappings[]`

`evidence_id`、`target`（指向 G1–G8 争点）、`grade`（**直接／间接／仅相关**）、`bridge`（间接档须写推理）、`note`。

八道闸门：G1 证据能力、G2 法律关系定性、G3 借贷合意、G4 交付、G5 本金、G6 利息与费用、G7 阻却与抗辩、G8 虚假诉讼。

### 谁说了什么 `assertions[]`

`target`、`value_stated`（主张内容）、`asserted_by`、`stated_in`、`is_admission`（**是否自认**）、`ref`。本案 ‹n› 条，自认 ‹n› 条。

自认效力最强，可免除对方举证；非自认只是"一方说的"，须另有证据。

### 争点 `conflicts[]`

`target`、`type`、`severity`（高／中）、`note`。本案 ‹n› 条。

此处"冲突"指同一格上有两个不相容的主张，须逐条给结论，不得择一记载。

### 闸门 `gates[]`

`gate_id`／`name`、`status`（审到什么程度）、`finding`（查到什么）、`unresolved`（还差什么）。

`status` 无统一词表，常见有"审完""审完·留有未核项""审完·留有未决""只能审到约定层""已审·未见异常"五种。读时看有无"未核""未决""只能"字样，有则未走到底。

### 载体核对 `carrier_review[]`

`carrier_id`、`doc_id`、`carrier_type`、`state`（`已核`／`未核`／`原件在卷`）、`reason`、`impact`。本案 ‹n› 份未核：‹编号›，理由均为 ‹›。

写"未核"是有效记录，记的是"看了，没核成"；真正的空缺是这一栏不存在。

### 两处疑点记录

- `unresolved_alias[]`：认不出的称法汇总，`name`／`reason`／`impact`／`target`。本案 ‹›。
- `date_issues[]`：日期记载不一致。`target`、`type`（约指／两书记载不符／正文与诉请不符）、`affects`（时效／利息起算／管辖／无影响）、`note`、`refs`（**至少两条**，两处记载都要列）。

本案 ‹›。

### 同额查重 `duplicate_checks[]`

查金额完全相同的两笔。`same_amount`、`members[]`、`is_parallel`／`is_split`／`is_repay_as_new`、`verdict`、`reason`。

本案 ‹空／n 组›，‹是否属正常及理由›。此栏由程序按金额自动分组，有数据即会跑，故此处空是"查了没有"。

### 未决事项 `open_items[]`

`item`（什么没办完）、`why`／`handling`（为什么、怎么处理）、`ref`（出处）。

`handling` 是禁令，不是建议。如 ‹举一条本案的›。

---

## 八、几种写法

### `null` 三种含义

| 位置 | 含义 |
|---|---|
| `relation_stated: null` | 卷里没写 |
| `closed_amount: null` | 文书留白 |
| `mode_stated: null` | 未约定 → 启动法定推定（一般保证） |

### 状态词表是闭集

`state`、`status`、`grade`、`settle_kind`、`impact` 等取值均限于词表内，词表外的值校验不通过。

### 三个旧字段，见到不必困惑

| 旧字段 | 以何为准 |
|---|---|
| `loans[].closed_at`／`closed_amount`／`closed_note` | `settlements[]` |
| `deliveries[].asserted_only` | `deliveries[].status` |
| `loans[].delta`／`delta_reason` | 派生层 `gap`／`formula` |

另：`sum_check` 是已停用的"两笔之和等于第三笔"检测，本案留有 ‹› 组输出。**直接跳过。**

### 时间写法

一律 `2017-06-05`，为便于排序计算。原文照抄在 `quote` 中，两者并存。

---

## 九、字段总索引

<!-- FIELD_INDEX -->
<!-- /FIELD_INDEX -->

---

## 十、边界

**管"说得出依据"，不管"结论对不对"。** 每句可追回原文、每个数留有算式，证明的是没有凭空编造，不是判断正确。引对了不等于理解对了。

**只对民间借贷成立。** 换案由须重拆要件与闸门，不能改名沿用。

**本案有 ‹n› 处空白，记在 `open_items`**：‹逐条列出›。另有 ‹n› 份载体未核原件。

‹若有属法律判断而非事实记录的事项，在此点明"事实层只记原文，不下结论"›。

**填满不等于查清。** 标明"这几处不知道"的材料，比处处有数的材料可靠。
