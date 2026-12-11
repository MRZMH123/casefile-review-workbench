# 三张表的格式

## 表一 · 外部视角 `03_table_external.json`

来源：卷宗 ＋ 法院编目表骨架。**视角必须外生——不能拿 L1 的变量来定抽取框架。**

```jsonc
{
  "_meta": {"step": "03", "producer": "model", "inputs": [{"path": "02_frame.md", "sha256": "…"}], "frame_version": "1"},

  "catalog": [                       // 编目骨架：法院怎么编目，就怎么记
    {"evidence_no": "证据一", "name": "借条一张", "form": "书证", "pages": "第7页",
     "prove_object_stated": "借贷关系成立", "page": 7, "why": "卷首证据目录原文"}
  ],

  "parties": [                       // 谁在卷里出现、什么身份
    {"label": "示例甲方", "role": "出借人", "page": 1, "why": "演示借条签署处"}
  ],

  "timeline": [                      // 按时间排，不按证据编号排
    {"date": "2000-01-01", "event": "演示借条载明金额 100 元", "page": 1, "why": "演示借条"}
  ],

  "claims": [                        // 当事人主张：谁、在哪、说了什么
    {"by": "示例甲方", "in": "演示起诉状", "content": "示例甲方主张款项待还", "page": 1, "why": "示例诉请"}
  ],

  "money": [                         // 每一笔钱，不管是交付还是还款
    {"kind": "出借", "amount": 100, "method": "现金", "date": "2000-01-01",
     "page": 1, "why": "演示借条"}
  ],

  "other": [                         // 框架收不住的，单列，不硬塞
    {"item": "被告提交另案判决三份", "page": 31, "why": "可能涉职业放贷，但本案无主张"}
  ],

  "not_found": [                     // 框架要求有、卷里没有的
    {"item": "被告身份信息", "why": "起诉状只有姓名，无身份证号"}
  ]
}
```

**每个条目必须带 `page` 和 `why`。** `why` 写"为什么抽它"，一句话；写不出理由的条目，多半是戴着规则眼镜看见的。

`not_found` 是这张表的关键部分：它记的是"框架要求、卷里没有"，直接喂给后面判断要不要补证。

---

## 表二 · 规则视角 `04_table_rule.json`

来源：`references/layers.md` 第五节的 40 个变量。**纯程序生成，每次逐字一致。**

```jsonc
{
  "_meta": {"step": "04", "producer": "program", "rule_version": "L1-R1", "inputs": [{"path": "references/layers.md", "sha256": "…"}]},

  "fields": [
    {
      "field": "identity_state",
      "layer": "audit",              // fact | audit | derived
      "type": "enum",
      "enum": ["confirmed_same", "confirmed_diff", "unresolved"],
      "required": true,
      "owner": "model",              // program | model
      "rule": "R1-5",                // 来自哪条规则
      "note": "认不出时必须落 unresolved，不许沉默合并"
    },
    {
      "field": "allocations",
      "layer": "fact",
      "type": "array<object>",
      "fields": ["delivery_id", "repayment_id", "loan_id", "amount", "basis"],
      "required": true,
      "owner": "model",
      "rule": "R1-16",
      "cardinality": "N:M"           // 多对多，不许嵌进 loans[]
    }
  ]
}
```

**`layer` 这一栏是这张表的全部意义。** 它决定了字段最后落到哪个文件——落到事实层的要出处，落到审查层的要 `target`，落到派生层的只许算。

**生成规则**：同一份配置，同一份输出。程序比对 sha256，不一致就报错，不许覆盖。

---

## 表三 · 对位 `05_alignment.json`

来源：表一 × 表二。

```jsonc
{
  "_meta": {"step": "05", "producer": "model", "inputs": [
    {"path": "03_table_external.json", "sha256": "…"},
    {"path": "04_table_rule.json", "sha256": "…"}]},

  "pairs": [
    {"external": "money[0].amount", "rule": "agreed_amount",
     "class": "A", "match_type": "auto", "reason": "字段名与语义均对应"},

    {"external": "money[0].method", "rule": "deliveries.method",
     "class": "A", "match_type": "judged",
     "reason": "表一记「现金」在 money 下，规则要求拆到 deliveries；语义同一，只是层级不同"},

    {"external": "timeline[3].event", "rule": null,
     "class": "B", "subtype": "rule_gap",
     "reason": "卷内记载「借款用于儿子学费」，判案要用于认定用途，但 L1 无对应字段",
     "gap": "缺 loan.purpose_stated"},

    {"external": "catalog[2]", "rule": null,
     "class": "B", "subtype": "noise",
     "reason": "证据目录的装订方式，判案不需要"},

    {"external": null, "rule": "identity_state",
     "class": "C", "subtype": "audit_field",
     "reason": "记的是「我们有多确定」，卷宗里永远没有，不该从表一抽"},

    {"external": null, "rule": "borrower.id_no",
     "class": "C", "subtype": "need_evidence",
     "reason": "被告身份证号卷内缺失，影响主体适格与送达"}
  ],

  "summary": {"A": 12, "B_noise": 4, "B_rule_gap": 2, "C_audit_field": 5, "C_need_evidence": 1}
}
```

### 匹配顺序

1. **字面**：字段名相同、包含关系、别名表 → `match_type: "auto"`
2. **结构**：同一实体下的同义字段（`money.amount` ↔ `loans.agreed_amount`）→ 仍算 `auto`，但要写明路径
3. **语义**：剩下的人工判 → `match_type: "judged"`，**`reason` 必须指出是哪两个字对得上**

### 三条禁令

```
× 不许"看着差不多"就判 A —— 判错比漏判更坏，它会把错位带进事实层
× 不许把 C 类硬补进表一 —— audit_field 本来就不该从卷宗抽
× 不许把 B 类的 rule_gap 悄悄删掉 —— 那正是这套规则在真实卷宗上不够用的证据
```

### 这张表输出的是什么

不是"合并两张表"，是一份规则诊断：

- `B/rule_gap` = 规则该有而没有的字段
- `C/need_evidence` = 要补的证据
- `B/noise` = 卷宗里判案用不上的东西

这三类合起来回答的是"这套规则在真实卷宗上哪里不够用"。
