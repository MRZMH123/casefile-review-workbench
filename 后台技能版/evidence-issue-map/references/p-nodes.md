# L2 命题层：P 表与比较规则

> 本文件是 P 表的字段定义与比较规则。执行步骤见 `SKILL.md`。

---

## 一、28 个谓词

比较的基准由程序固定：`predicate` 只能取下表 28 项之一，`value_type` 决定怎么比，`enum` 是闭集取值。

### 1.1 事实谓词（15 项）

| 谓词 | 主语 | 值类型 | 取值／单位 | 定义 |
|---|---|---|---|---|
| `loan.agreed_amount` | 借款 | amount | 元 | 借条或合同载明的借款金额 |
| `loan.delivered_amount` | 借款 | amount | 元 | 实际交付的总额 |
| `loan.cash_amount` | 借款 | amount | 元 | 交付总额中现金部分 |
| `loan.agreed_date` | 借款 | date | `YYYY-MM-DD` | 借款合意成立日 |
| `loan.due_date` | 借款 | date | `YYYY-MM-DD` | 约定的还款日 |
| `loan.interest_rate` | 借款 | rate | 原样记 | 约定利率；月息三分记「三分」，不换算年化 |
| `loan.purpose` | 借款 | enum | 工程垫资／经营周转／支付工资／家庭生活／其他／未载明 | 借款用途 |
| `loan.signature` | **文书** | enum | 本人书写／非本人书写／本人签名但内容后填／无法确认 | 借条上的签名是否本人所写 |
| `loan.writing_process` | **文书** | enum | 当场签署并填写／空白纸签名后填写／他人代签／无法确认 | 文书的形成过程 |
| `doc.content_amount` | 文书 | amount | 元 | 文书正文记载的金额 |
| `repayment.amount` | 还款 | amount | 元 | 单笔还款金额 |
| `repayment.date` | 还款 | date | `YYYY-MM-DD` | 单笔还款日期 |
| `party.relation` | 当事人 | enum | 夫妻／父子／兄弟／同村邻居／同事／其他／未载明 | 与出借人的身份关系 |
| `party.substantive_role` | 当事人 | enum | 出借人／借款人／借款人配偶／保证人／代签人／其他／未明 | 实体角色，与诉讼地位分列 |
| `case.limitation_interrupt` | 案件 | bool | true／false | 是否存在诉讼时效中断的事实 |

`loan.signature` 与 `loan.writing_process` 的主语是**文书**，不是借款：同一笔借款可能有两张条，两张条分别判定。

### 1.2 评价谓词（13 项）

值不是卷内抄录，是对事实的定性。

| 谓词 | 主语 | 值类型 | 取值／单位 | 定义 |
|---|---|---|---|---|
| `loan.principal_base` | 借款 | amount | 元 | 法律上计作本金的数额；借条所载金额与之分列 |
| `doc.settlement_scope` | 文书 | enum | 仅指明的单笔／双方全部往来／仅利息／仅本金／不明 | 结清文书所指向的范围 |
| `case.allocation_order` | 案件 | enum | 先息后本／先本后息／按约定／未约定 | 还款抵充顺序 |
| `party.liability_basis` | 当事人 | enum | 共同债务／保证／债务加入／不承担责任／其他 | 该当事人承担责任的依据 |
| `money.nature` | 借款 | enum | 借贷／投资／赠与／买卖价款／合伙出资／不当得利／不明 | 款项的法律性质 |
| `contract.validity` | 借款 | enum | 有效／无效／可撤销／效力待定 | 合同效力状态 |
| `contract.invalidity_ground` | 借款 | enum | 套取信贷资金转贷／职业放贷／赌债／违反强制性规定／恶意串通／无／其他 | 无效事由 |
| `liability.spouse` | 当事人 | enum | 共同债务／个人债务／不明 | 配偶是否承担责任 |
| `liability.guarantee_mode` | 当事人 | enum | 连带责任保证／一般保证／未约定 | 保证方式 |
| `liability.guarantee_period` | 当事人 | enum | 未届满／已届满／未约定按法定／不明 | 保证期间状态 |
| `liability.scope` | 当事人 | enum | 本息全额／仅本金／仅利息／法定范围／不明 | 保证或赔偿责任的范围 |
| `case.limitation_status` | 案件 | enum | 未届满／已届满／不明 | 诉讼时效状态 |
| `case.usury` | 案件 | bool | true／false | 出借人是否属职业放贷 |

---

## 二、七种争点与解决路径

| kind | 争什么 | 允许的 resolution_path | 例 |
|---|---|---|---|
| `fact` | 发生了什么 | `evidence`、`expert` | 现金 15 万是否交付 |
| `authenticity` | 材料本身可不可信 | `expert`、`evidence` | 签名是否本人、是否空白纸后填 |
| `legality` | 取证与形式是否合法 | `court` | 无法与原件核对、打印件 |
| `relevance` | 证据与待证事实是否有关 | `court` | 材料与待证事实只有间接联系 |
| `characterization` | 这事在法律上算什么 | `interpretation`、`court` | 借贷还是投资、有效还是无效 |
| `interpretation` | 同一份材料两种读法 | `interpretation` | 收条结清的是单笔还是全部往来 |
| `legal_application` | 对规则本身的理解不同 | `court`（只登记） | 抵充顺序、时效是否中断 |

对应关系由 C09 校验：`characterization` 配 `evidence` 即报错。

---

## 二·补、证据三性审查（证据级）

三性逐份证据过一遍，不走命题。产物 `admissibility_review[]`，一份证据一条。状态闭集：

| 门槛 | 状态 | 校验要点（C19） |
|---|---|---|
| 真实性 | `undisputed`／`disputed`／`questionable`／`na` | `disputed`、`questionable` 须挂 `authenticity` 争点或写 `note` |
| 合法性 | `ok`／`questionable`／`inadmissible`／`na` | `questionable`、`inadmissible` 须写 `ground`（非 `none`）与 `note` |
| 关联性 | `relevant`／`irrelevant`／`unclear`／`na` | `irrelevant`、`unclear` 须写 `note` |

合法性事由 `LEG_GROUNDS`：`illegal_obtainment`（非法取证）／`form_irregular`（形式不合）／`no_original`（无法核对原件）／`other`。

诉讼文书三性标 `na`。三性有争议的证据在报告第四节逐份列出。

---

## 三、比较规则

### 3.1 四种结果

| 结果 | 判据 | 后续 |
|---|---|---|
| `identical` | 值完全相同 | 双方一致，不构成争点，进「无争议」一节 |
| `compatible` | 日期相差 ≤ 3 天 | 口径差，不需裁定 |
| `partial` | 一方认可的数落在对方主张之内 | 已认部分退出，差额成争点 |
| `incompatible` | 其余不等 | 必须裁定 |

### 3.2 两个正交标记

- `same_source`：两条命题引同一份材料 → 同源异读，不是两个事实。
- `same_assertant`：同一方的前后说法 → 陈述反复，不是对方争点。

两者均由程序判定，不采模型意见。

### 3.3 部分自认的计算

金额没有区间概念，判据是：`posture=admit` 的命题，其值等于两条中的较小值。

```
原告：交付 400000（assert）
被告：交付 250000（admit）
→ partial，已认 250000，争议标的 150000
```

差额由程序算，不由模型给数。

---

## 四、举证责任归属

默认「谁主张谁举证」。偏离默认的谓词列于 `l2_nodes.BURDEN_BY_PREDICATE`：

| 谓词 | 归属 | 依据 |
|---|---|---|
| `loan.delivered_amount`／`loan.cash_amount`／`loan.principal_base`／`loan.purpose`／`money.nature` | 出借人 | 民间借贷为实践合同，交付事实由出借人证明 |
| `loan.signature`／`loan.writing_process` | 出借人（借据持有人） | 私文书证的真实性由提交方证明 |
| `contract.validity`／`contract.invalidity_ground`／`case.usury`／`case.limitation_status`／`liability.guarantee_period` | 主张抗辩一方 | 抗辩事由不因写成「否认」而免除举证 |
| `liability.spouse` | 债权人 | 主张共同债务，须就用于共同生活或共同经营举证 |
| `liability.guarantee_mode` | 债权人 | 主张连带须证明有约定；无约定按第 686 条推定为一般保证 |
| `case.limitation_interrupt` | 主张中断一方 | 中断属原告的再抗辩 |
| `party.substantive_role`／`doc.settlement_scope`／`case.allocation_order` | 法院依职权 | 不分配举证责任 |

谓词层定语义归属，`issues[].burden_on` 落 `party_id`。同一待证事实下的不同争点可以有相反的归属。

三栏配套语义：

| 栏 | 取值 | 校验要点 |
|---|---|---|
| `failure_mode` | `strengthen`／`unclear`／`na` | `strengthen` 须写补证方向；`unclear` 须写穷尽理由（≥10 字） |
| `presumption` | `none`／`legal`／`factual` | `legal` 须写条文依据；法律推定反驳方举本证，事实推定反证即可动摇 |
| `conclusion_slot` | `principal`／`interest`／`capacity`／`elements`／`procedure` | 主位一选一，附加位不得重复 |

---

## 五、与证据层的接口

```
L2 → L3 :  propositions[].status = disputed | admitted | undisputed
L3 → L2 :  mappings[] 的 (element, polarity)
```

第一组用于收窄 L3 的分母：已自认的要件标「无需举证」，不再算支撑率。

第二组用于识别定性争点：同一要件上同时存在 `support` 与 `against` 映射，即为一个评价争点候选。该类争点无法只靠谓词配对撞出——双方不会在同一格上写两个相反的值。

---

## 六、扩充谓词的规则

1. 只改 `scripts/l2_nodes.py` 的 `PREDICATES`，不改其他文件；`PREDICATE_IDS` 随之生成。
2. 新增项必须写全五项：`name`、`subject_type`、`value_type`、`kind`，`value_type=enum` 时补 `enum`。
3. `subject_type` 只能是 `loan`／`doc`／`party`／`repayment`／`case`。
4. 评价谓词须在 `BURDEN_BY_PREDICATE` 中明确归属；缺省即按「谁主张谁举证」。
5. 换案由时，P 表与比较容差（`DATE_TOLERANCE_DAYS`、金额零容差）须整表重定。
