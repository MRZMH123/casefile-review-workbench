---
name: evidence-issue-map
description: 把卷宗里双方的陈述抽成可比较的命题，由程序全量配对，模型裁定差异性质，再整理成可核验的争议焦点图谱。一条命题只装一个值，谓词走 28 项闭集，比较规则由程序执行；另对每份证据做三性审查（真实性、合法性、关联性）。产出十九项校验（C01–C19）、三份过程文件（待核清单／争点溯源／覆盖定位）与一份争议焦点说明。只读上游事实层，不改任何上游产物，不判输赢、不评证明力。触发词：争议焦点、争点、争点图谱、一致性审查、一致性约束、证据事实冲突、法律事实冲突、命题、命题表、自认、部分自认、同源异读、双方说法不一致、把争点列出来、哪些事实有争议、争点说明、庭前争点整理、三性、证据三性、真实性、合法性、关联性、证据能力。
---

# L2 争议焦点

## 1. 做什么

把双方的陈述拆成「主体＋谓词＋值＋主张方＋出处」的命题，由程序按 `(主体, 谓词)` 全量配对，模型只裁定「为什么不一样」，最后落成争点、举证责任与争点图谱。

一条命题：

```
主体：loan.L3　谓词：loan.delivered_amount　值：400000
主张方：原告　出处：R11（民事起诉状第 5 页）
```

同一主体、同一谓词上出现两个不相容的值，才是一个候选争点。撞不出来的不进争点表。

## 2. 边界

| | 上游 `evidence-audit-pipeline` | 本 skill | 下游 `evidence-mapping-l3` |
|---|---|---|---|
| 管什么 | 人／钱／文书归一、平账 | 哪两处说法撞了 | 证据能不能顶住要件 |
| 产物 | `06_facts.json` | `07b_l2_props.json` | `07c_l3.json` |
| 依赖方向 | 不知道本 skill 存在 | 单向读 facts | 读 facts，可选读本层的 `status` |

四条硬边界，越界即校验不通过：

1. **不重做归一。** 主体一律用 facts 里的 ID（`loan.L3`、`party.P4`）。ID 有问题在报告里记一条，不回改。
2. **不判输赢、不评证明力。** 只输出存在性、相容性、解决路径，不输出哪一方更可信。
3. **不改上游产物。** 只写本层文件。
4. **只审证据卷宗。** 不生成「缺席」类争点；不把「对方未反驳」当自认；不把到庭、送达、释明、合并审理写进程序事项（C17 报错）。卷内只有一方表过态的事实，报告单列，与「双方一致」分开。

## 3. 输入契约

```jsonc
{
  "loans":    [{"loan_id": "L1", "agreed_amount": 100, "agreed_at": "2000-01-01"}],
  "parties":  [{"party_id": "P4", "procedural_roles": ["本诉被告"], "substantive_role": "保证人"}],
  "documents":[{"doc_id": "DOC05", "doc_type": "借条", "name": null}],
  "refs":     [{"ref_id": "R32", "doc_id": "DOC05", "page": 19,
                "quote": "示例甲方收到演示款项。"}],
  "repayments": [{"repayment_id": "RP1", "amount": 10}],
  "evidence_items": [{"evidence_id": "E05", "evidence_no": "原告证据5", "doc_id": "DOC05"}]
}
```

`refs` 为必需：**每条命题必须指回一句原文**，指不回去的命题不许写。`parties.procedural_roles` 用于判定原告方与被告方，按本诉身份。

可选输入：`07_audit.json` 的 `assertions[]` 可作种子，但覆盖面不全，补抽的必须带 `ref`。

## 4. 命题规则

逐段保留陈述人的身份与语气。“即便收到”“退一步讲”、转述和“没有亲眼看到”等原话进入带限定的命题记录。配对无条件自认、印证或矛盾时须另有独立的明确陈述，不得把一方为论辩而作的假设转成无条件自认。

以当事人否认担责为例，“不承担责任”属于 `party.liability_basis`；`liability.scope` 填已经主张的范围（如仅本金、本息全额）。同一份答辩可以同时否认担责、备选争执范围，各引对应原话。枚举或主语类型校验失败时逐条回查，保留通过的命题及其出处。

### 4.1 一条命题只装一个值

`"400000（转账 250000＋现金 150000）"` 必须拆成两条：交付总额 40 万、其中现金 15 万。

拆开后，对方认可 25 万只对「总额」那条生效，「现金」那条独立成争点，差额由程序算出。

### 4.2 五个字段缺一不可

| 字段 | 取值 | 说明 |
|---|---|---|
| `subject` | `类型.ID`：`loan.L3`、`doc.DOC05`、`party.P4`、`repayment.RP1`、`case` | 必须在 facts 中存在，且类型与谓词主语类型一致 |
| `predicate` | `l2_nodes.PREDICATES` 的 28 项之一 | 不许现场造。要加谓词，改 `l2_nodes.py` 并写清依据 |
| `value` | 标量 | 金额写数字，日期写 `YYYY-MM-DD`，枚举写闭集原词 |
| `asserted_by` | 当事人称谓或 `party_id` | 与 `stated_in` 分开：转述别人的话，「谁说的」与「写在哪」不是一回事 |
| `ref` | `refs.ref_id` | 必填，且能在 `refs` 中查到 |

`posture` 取 `assert`／`admit`／`deny`／`unknown`。**自认只在这一栏体现**，写进 `value` 程序看不见。

### 4.3 分母独立

该比较多少对，只由程序按 `(主体, 谓词)` 全量铺开计算。不得从 `comparisons` 或 `issues` 反推。

## 5. 五步

| 步 | 做什么 | 谁做 | 产物 |
|---|---|---|---|
| S0 | 命题化：从双方陈述抽命题 | 模型 | `propositions[]` |
| S1 | 全量配对：同主体同谓词两两比 | **纯程序** | `comparisons[]` |
| S2 | 裁定：不相容的，为什么 | 模型 | `verdicts[]` |
| S3 | 成文：把站得住的冲突写成争点 | 模型 | `issues[]` |
| S4 | 校验与图谱 | **纯程序** | `09_checks/*`、`graph` |

顺序固定：先命题、再配对、再裁定、再成文。不得先写争点再找证据。

另有一项证据级审查与 S0 并行：**三性审查**（真实性、合法性、关联性）。逐份证据过三道门槛，产物 `admissibility_review[]`，一份证据一条。三性有问题分别通向不同争点——真实性有争议 → `authenticity` 争点，合法性存疑 → `legality` 争点，关联性存疑 → `relevance` 争点。诉讼文书三性标 `na`。

## 6. 配对与裁定

### 6.1 比较规则（程序执行）

| 值类型 | 相容判据 | 不相容 |
|---|---|---|
| amount / rate | 差值 < 0.01 | 数值不等 |
| date | 相差 ≤ 3 天 | 超过 3 天 |
| enum / bool | 完全相同 | 不同即不相容 |

四种结果：

| 结果 | 含义 | 后续 |
|---|---|---|
| `identical` | 取值相同 | 双方一致，进「无争议」一节 |
| `compatible` | 相容不等值（日期口径差） | 不需裁定 |
| `partial` | **部分自认**：一方认可的数落在对方主张之内 | 已认部分退出，差额成争点 |
| `incompatible` | 不相容 | 必须裁定 |

两个正交标记：`same_source`（两条命题引同一份材料，属同源异读）、`same_assertant`（同一方前后不一致，属陈述反复）。二者都不是对方争点，不得混入。

### 6.2 裁定（五种，理由不少于 15 字）

| 裁定 | 什么时候 | 后果 |
|---|---|---|
| `real_conflict` | 两个值不可并存 | 落成一个未决争点 |
| `partial_admission` | 一方认可一部分 | 已认部分退出争点，只争差额 |
| `explained` | 差额有卷内可核的原因（预扣利息、换条、口径差） | 不落争点，理由须指向具体机制 |
| `same_source_diff_read` | 双方引同一份材料得出相反结论 | 落成解释类争点 |
| `mis_grouped` | 两条命题不是同一个问题 | 拆谓词，不落争点 |

## 7. 争点成文

每个争点必备：`kind`、`resolution_path`、`element`、`cmp_ids`，加下表九项属性。

### 7.1 七类争点与允许的解决路径

| kind | 争什么 | 允许的 resolution_path |
|---|---|---|
| `fact` | 发生了什么 | `evidence`、`expert` |
| `authenticity` | 这份材料可不可信 | `expert`、`evidence` |
| `legality` | 取证与形式是否合法 | `court`（依申请或依职权排除） |
| `relevance` | 证据与待证事实是否有关 | `court` |
| `characterization` | 这事在法律上算什么 | `interpretation`、`court` |
| `interpretation` | 同一份文书两种读法 | `interpretation` |
| `legal_application` | 对规则本身的理解不同 | `court`（只登记） |

对应关系是硬的，写错按 C09 报错。`characterization` 不得配 `evidence`。

争点必须两方各说一句：至少两条命题、两个不同主张方。

### 7.2 九项属性

| 字段 | 取值 | 说明 |
|---|---|---|
| `burden_on` | `party_id` 或 `court` | 争点级举证责任，写 ID 不写「原告／被告」 |
| `failure_mode` | `strengthen`／`unclear`／`na` | 补得上／补不上／不靠举证 |
| `strengthen_note` | 文本 | `failure_mode=strengthen` 时必填：补什么 |
| `exhaust_note` | 文本，≥10 字 | `failure_mode=unclear` 时必填：为什么补不上 |
| `presumption` | `none`／`legal`／`factual` | 法律推定反驳方举本证；事实推定反证即可动摇 |
| `presumption_basis` | 文本 | `presumption=legal` 时必填，写条文 |
| `conclusion_slot` | `principal`／`interest`／`capacity`／`elements`／`procedure` | 争点影响判决的哪一项 |
| `conclusion_slot_extra` | 数组 | 附加位，不得与主位重复 |
| `admission_exception` | `none`／`identity`／`public_interest`／`false_claim`／`multiple` | 自认能否关闭争点 |

`burden_split`（可选）：同一争点内举证责任分段归属时使用，每段 `{"party": party_id, "scope": 文本}`。

**`burden_on` 写 `party_id`。** 角色判定按本诉身份，不按字面匹配（反诉原告同时是本诉被告）。

## 8. 产物

```jsonc
{
  "propositions": [{"prop_id": "P13", "subject": "loan.L3",
                    "predicate": "loan.cash_amount", "value": 150000,
                    "asserted_by": "原告", "stated_in": "起诉状", "ref": "R11",
                    "posture": "assert"}],
  "verdicts":     [{"cmp_id": "CMP011", "verdict": "real_conflict",
                    "mechanism": "现金未交付",
                    "reason": "原告主张现金 15 万，被告明确否认，卷内无取现记录",
                    "ref": "R15"}],
  "issues":       [{"issue_id": "I02", "title": "现金 15 万元是否实际交付",
                    "kind": "fact", "cmp_ids": ["CMP011"], "prop_ids": ["P11", "P13"],
                    "element": "F2", "resolution_path": "evidence",
                    "severity": "高", "status": "open",
                    "admitted_part": 250000, "disputed_part": 150000,
                    "burden_on": "P1", "failure_mode": "strengthen",
                    "strengthen_note": "调取同期取现记录，或申请在场人出庭",
                    "presumption": "none", "presumption_basis": null,
                    "conclusion_slot": "principal", "conclusion_slot_extra": [],
                    "admission_exception": "none"}],
  "corroborations": [{"prop_ids": ["P05", "P06"], "independent": false,
                      "sources": ["R37", "R18"], "note": "一方自认，不算独立来源"}],
  "procedural_matters": [{"item_id": "M01", "type": "expert", "status": "todo",
                          "ref": "R15", "why": "借条签名与形成时间需鉴定，检材须当庭确认"}],
  "admissibility_review": [{"evidence_id": "E03",
                            "authenticity": {"status": "disputed", "issue_id": "I01",
                                             "note": "签名有争议，笔迹鉴定为倾向性认定"},
                            "legality": {"status": "ok", "ground": "none"},
                            "relevance": {"status": "relevant"}}]
}
```

`comparisons` 由程序写，模型不得填。`corroborations.independent` 由程序按出处文书类型计算，模型不得自评。

`admissibility_review` 逐份证据一条，三性各一个状态（闭集见 `l2_nodes` 的 `AUTH_STATUSES`／`LEG_STATUSES`／`REL_STATUSES`）。`authenticity.status` 为 `disputed`／`questionable` 时，要么挂 `issue_id`（真实性争点），要么写 `note` 说明；`legality.status` 为 `questionable`／`inadmissible` 时，`ground` 不得为 `none` 且须写 `note`；`relevance.status` 为 `irrelevant`／`unclear` 时须写 `note`。诉讼文书三性标 `na`。

骨架见 `templates/l2-skeleton.json`。

## 9. 校验

```bash
S=<本 skill>/scripts
python $S/check_l2.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --json 09_checks/l2.json
python $S/negative_test_l2.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --json 09_checks/negative_l2.json
```

| 编号 | 查什么 | 级别 |
|---|---|---|
| C01 | 主语合法（ID 在 facts 里）且与谓词主语类型匹配 | 结构 |
| C02 | 谓词在闭集内 | 结构 |
| C03 | 值类型匹配（金额可解析、日期 ISO、枚举在闭集） | 结构 |
| C04 | 有出处、出处可查、有主张方 | 结构 |
| C05 | 不相容候选已裁定，裁定合法，理由充分 | 结构 |
| C06 | 争点有两条命题、两个主张方、挂到真冲突 | 结构 |
| C07 | 部分自认拆出已认与争议两个数 | 结构 |
| C08 | 与证据层对账（双向） | 缺口 |
| C09 | 争点类型与解决路径不矛盾 | 结构 |
| C10 | 争点挂要件、状态合法 | 结构 |
| C11 | 举证责任写了、落在该落的当事人身上；依职权事项不分配给当事人 | 结构／缺口 |
| C12 | 失败语义与举证责任、解决路径不矛盾；「真伪不明」写穷尽理由，「可补证」写补证方向 | 结构 |
| C13 | 否认落到具体取值，不是「不予认可」；有答辩却零否认 → 缺口 | 结构／缺口 |
| C14 | 涉身份关系、公共利益、虚假诉讼嫌疑的，自认不生效，争点不得关闭 | 结构 |
| C15 | 结论位在闭集内，附加位不重复主位 | 结构 |
| C16 | 推定类型在闭集内；法律推定必须写依据 | 结构 |
| C17 | 程序事项单列、类型状态合法；有鉴定争点必须列鉴定事项；写到庭、送达、释明的报错 | 结构／缺口 |
| C18 | 印证组同对象同谓词；独立性按出处计算（自认不算独立来源）；取值一致的配对必须进印证表 | 结构／缺口 |
| C19 | 三性审查逐份覆盖证据编目、状态在闭集内；真实性有争议须挂真实性争点或写清理由，合法性存疑须写事由与说明，关联性存疑须写说明 | 结构 |

`结构` 级错误使退出码为 1，`缺口` 级不影响退出码，写进报告。

C08 两个方向：

- 本层有未决争点、证据层判该待证事实「无需举证」→ 记录缺口；
- 证据层有相反证据、本层无对应争点 → 记录缺口。

`negative_test_l2.py` 为校验器自检，覆盖 26 类已知失败，每类必须被抓到。修改 `check_l2.py` 后必须重跑。

## 10. 过程文件与报告

```bash
python $S/gen_l2_trace.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --out-dir 09_checks
python $S/gen_l2_report.py --facts 06_facts.json --l2 07b_l2_props.json \
       --l3 09_checks/l3.json --out 10_L2_争议焦点图谱.md
```

| 文件 | 回答 | 内容 |
|---|---|---|
| `l2_targets.json` | 该核的有没有漏核 | 按命题全量铺开，逐条记「与谁配过对、裁定了没有」 |
| `l2_trace.json` | 这条争点落在哪 | 一行一个争点：双方原话、页码、裁定、对应待证事实 |
| `l2_coverage.json` | 分母与覆盖对不对 | 配对总数、零命题的谓词、每页命题数；另附举证责任、失败语义、结论位分布与印证、程序事项计数 |

报告九节：总览 → 争点与待证事实的对应 → 双方无争议的部分 → 证据三性审查 → 逐项说明 → 独立来源印证 → 需当庭处理（含程序事项）→ 与证据说明的口径差异 → 边界；附证据页码索引、核对指引、条文清单。

报告四条硬要求：

1. 不出现内部编号（`P13`、`CMP011`、`F2`、`real_conflict` 一律不进正文）。
2. 数字单源，全部现算，不手抄。
3. 双方说法都写。
4. 与证据说明对不上的地方写明是哪一处，不掩饰。

## 11. 与证据层的接口

两组字段，双向：

```
L2 → L3 :  propositions[].status = disputed | admitted | undisputed
L3 → L2 :  mappings[] 的 (element, polarity)
```

第一组使 L3 可对已自认的要件标「无需举证」；第二组使本层可识别定性争点：同一要件上同时存在 `support` 与 `against` 映射，即为一个评价争点候选。

`refs` 与页码的准确性沿用上游，本层不重核。

## 12. 文件

| 文件 | 内容 |
|---|---|
| `README.md` | 用途、目录、跑一次、输入输出 |
| `LIMITS.md` | 适用范围、前置条件、程序查不出的错 |
| `references/p-nodes.md` | 28 个谓词全表、七类争点、四条路径、比较规则、举证责任归属、三性闭集 |
| `scripts/l2_nodes.py` | 闭集唯一来源（P 表、裁定、争点类型、路径、举证责任、失败语义、推定、结论位、程序类型、三性状态） |
| `scripts/check_l2.py` | 十九项校验 + 全量配对 + 跨层对账 + 三性审查 + 图谱 |
| `scripts/gen_l2_trace.py` | 三份过程文件 |
| `scripts/gen_l2_report.py` | 争议焦点说明 |
| `scripts/negative_test_l2.py` | 26 类负例（校验器自检；按语义定位目标，本卷无对应形态的记「跳过」，与「没抓到」分开报） |
| `scripts/stamp.py` | 产物盖章（`_meta` + 哈希） |
| `templates/l2-skeleton.json` | 填空骨架 |

## 还款抗辩的两侧命题

抵充顺序的命题须有发言方明确陈述的规则。回单未填用途、起诉状未提顺序，均不足以给该方填写“未约定”或“先本后息”。只有一方提出适用顺序时，在要件映射和报告中保留其法律意见。

逐笔对照诉状与答辩。原告明确主张整笔债务分文未付，被告主张其中一笔现金还款，两端使用同一 repayment 主体和 repayment.amount，分别记录明确否认的零元和所称金额。相同当事人、同笔债务和时间范围均能对上时列为真冲突；无收条属于凭证缺口，不能抹去还款抗辩。只缺凭证、没有回应和只否认其他债务均不可推为零。月份精度保留原样，不补造日期。
