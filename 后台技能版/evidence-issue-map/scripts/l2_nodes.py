# -*- coding: utf-8 -*-
"""L2 命题层的闭集定义 —— 全流程唯一来源。

四张表：
    P  命题谓词  —— 28 项，决定比较的语法与取值闭集
    裁定          —— 不相容候选的五种处理
    争点          —— 七类 kind、四路 resolution_path、状态
    属性          —— 举证责任、失败语义、推定、结论位、程序事项类型

比较规则写在 COMPARE 与 check_l2.py，不写在模型提示词里：
模型只判"这两个值为什么不一样"，不判"它们一不一样"。

任何命题的 predicate 只能取 PREDICATES 里的键。取别的 → 校验不通过。
"""

# --------------------------------------------------------------------------
# 命题谓词 P
# --------------------------------------------------------------------------
# 字段说明：
#   name          中文名，进报告
#   subject_type  这条命题说的是谁 —— 决定 subject 的合法前缀
#   value_type    值怎么比 —— amount / date / enum / bool / rate
#   kind          命题性质 —— 决定默认的争点类型与解决路径
#   enum          闭集取值，只有 value_type=enum 时有
#   def           该谓词的定义（怎么取值）

# kind 的七种：
#   fact             发生了什么（交付、日期、签署）
#   authenticity     这份材料本身可不可信（签名真伪、形成过程）
#   legality         取证与形式是否合法（无法核对原件、打印件）
#   relevance        证据与待证事实是否有关
#   characterization 这事在法律上算什么（借贷/投资、有效/无效）
#   interpretation   同一份文书两种读法（结清范围）
#   legal_application 对规则本身的理解不同（抵充顺序、时效），只登记不审

PREDICATES = {
    # ---------------- 借款本体 ----------------
    "loan.agreed_amount": {
        "name": "约定借款金额",
        "subject_type": "loan",
        "value_type": "amount",
        "kind": "fact",
        "def": "借条或合同载明的借款金额",
    },
    "loan.delivered_amount": {
        "name": "实际交付金额",
        "subject_type": "loan",
        "value_type": "amount",
        "kind": "fact",
        "def": "实际交付的总额",
    },
    "loan.cash_amount": {
        "name": "其中现金交付金额",
        "subject_type": "loan",
        "value_type": "amount",
        "kind": "fact",
        "def": "交付总额中的现金部分",
    },
    "loan.agreed_date": {
        "name": "借款合意日期",
        "subject_type": "loan",
        "value_type": "date",
        "kind": "fact",
        "def": "借款合意成立日",
    },
    "loan.due_date": {
        "name": "约定还款日",
        "subject_type": "loan",
        "value_type": "date",
        "kind": "fact",
        "def": "约定的还款日",
    },
    "loan.interest_rate": {
        "name": "约定利率",
        "subject_type": "loan",
        "value_type": "rate",
        "kind": "fact",
        "def": "约定利率，原样记；月息三分记三分，不换算年化",
    },
    "loan.principal_base": {
        "name": "本金基数",
        "subject_type": "loan",
        "value_type": "amount",
        "kind": "characterization",
        "def": "法律上计作本金的数额；与借条所载金额分列",
    },
    "loan.purpose": {
        "name": "借款用途",
        "subject_type": "loan",
        "value_type": "enum",
        "kind": "fact",
        "enum": ["工程垫资", "经营周转", "支付工资", "家庭生活", "其他", "未载明"],
        "def": "借款用途",
    },
    "loan.signature": {
        "name": "借条签名是否本人",
        "subject_type": "doc",
        "value_type": "enum",
        "kind": "authenticity",
        "enum": ["本人书写", "非本人书写", "本人签名但内容后填", "无法确认"],
        "def": "借条上的签名是否本人所写",
    },
    "loan.writing_process": {
        "name": "文书形成过程",
        "subject_type": "doc",
        "value_type": "enum",
        "kind": "authenticity",
        "enum": ["当场签署并填写", "空白纸签名后填写", "他人代签", "无法确认"],
        "def": "文书的形成过程",
    },
    # ---------------- 文书本体 ----------------
    "doc.content_amount": {
        "name": "文书记载金额",
        "subject_type": "doc",
        "value_type": "amount",
        "kind": "fact",
        "def": "文书正文记载的金额",
    },
    "doc.settlement_scope": {
        "name": "结清文书的范围",
        "subject_type": "doc",
        "value_type": "enum",
        "kind": "interpretation",
        "enum": ["仅指明的单笔", "双方全部往来", "仅利息", "仅本金", "不明"],
        "def": "结清文书所指向的范围",
    },
    # ---------------- 款项往来 ----------------
    "repayment.amount": {
        "name": "还款金额",
        "subject_type": "repayment",
        "value_type": "amount",
        "kind": "fact",
        "def": "单笔还款金额",
    },
    "repayment.date": {
        "name": "还款日期",
        "subject_type": "repayment",
        "value_type": "date",
        "kind": "fact",
        "def": "单笔还款日期",
    },
    "case.allocation_order": {
        "name": "抵充顺序",
        "subject_type": "case",
        "value_type": "enum",
        "kind": "legal_application",
        "enum": ["先息后本", "先本后息", "按约定", "未约定"],
        "def": "还款抵充顺序",
    },
    # ---------------- 主体 ----------------
    "party.relation": {
        "name": "当事人关系",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "fact",
        "enum": ["夫妻", "父子", "兄弟", "同村邻居", "同事", "其他", "未载明"],
        "def": "与出借人的身份关系",
    },
    "party.substantive_role": {
        "name": "实体角色",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "fact",
        "enum": ["出借人", "借款人", "借款人配偶", "保证人", "代签人", "其他", "未明"],
        "def": "该当事人的实体角色，与诉讼地位分列",
    },
    "party.liability_basis": {
        "name": "担责依据",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["共同债务", "保证", "债务加入", "不承担责任", "其他"],
        "def": "该当事人承担责任的依据",
    },
    # ---------------- 定性 ----------------
    "money.nature": {
        "name": "款项性质",
        "subject_type": "loan",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["借贷", "投资", "赠与", "买卖价款", "合伙出资", "不当得利", "不明"],
        "def": "款项的法律性质",
    },
    "contract.validity": {
        "name": "合同效力",
        "subject_type": "loan",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["有效", "无效", "可撤销", "效力待定"],
        "def": "合同效力状态",
    },
    "contract.invalidity_ground": {
        "name": "无效事由",
        "subject_type": "loan",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["套取信贷资金转贷", "职业放贷", "赌债", "违反强制性规定", "恶意串通", "无", "其他"],
        "def": "无效事由",
    },
    # ---------------- 责任 ----------------
    "liability.spouse": {
        "name": "配偶是否担责",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["共同债务", "个人债务", "不明"],
        "def": "配偶是否承担责任",
    },
    "liability.guarantee_mode": {
        "name": "保证方式",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["连带责任保证", "一般保证", "未约定"],
        "def": "保证方式",
    },
    "liability.guarantee_period": {
        "name": "保证期间状态",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "legal_application",
        "enum": ["未届满", "已届满", "未约定按法定", "不明"],
        "def": "保证期间状态",
    },
    "liability.scope": {
        "name": "责任范围",
        "subject_type": "party",
        "value_type": "enum",
        "kind": "characterization",
        "enum": ["本息全额", "仅本金", "仅利息", "法定范围", "不明"],
        "def": "保证或赔偿责任的范围",
    },
    # ---------------- 案件层 ----------------
    "case.limitation_status": {
        "name": "诉讼时效状态",
        "subject_type": "case",
        "value_type": "enum",
        "kind": "legal_application",
        "enum": ["未届满", "已届满", "不明"],
        "def": "诉讼时效状态",
    },
    "case.limitation_interrupt": {
        "name": "是否存在时效中断事实",
        "subject_type": "case",
        "value_type": "bool",
        "kind": "fact",
        "def": "是否存在诉讼时效中断的事实",
    },
    "case.usury": {
        "name": "是否属职业放贷",
        "subject_type": "case",
        "value_type": "bool",
        "kind": "characterization",
        "def": "出借人是否属职业放贷",
    },
}

PREDICATE_IDS = list(PREDICATES)
PREDICATE_MAP = PREDICATES

SUBJECT_TYPES = {
    "loan": "loans",
    "doc": "documents",
    "party": "parties",
    "repayment": "repayments",
    "case": None,
}

# --------------------------------------------------------------------------
# 三种状态词表
# --------------------------------------------------------------------------
VERDICT_REAL = "real_conflict"
VERDICT_PARTIAL = "partial_admission"
VERDICT_EXPLAINED = "explained"
VERDICT_SAME_SOURCE = "same_source_diff_read"
VERDICT_MISGROUP = "mis_grouped"

VERDICTS = {
    VERDICT_REAL: "真冲突：两个值不可并存，须由证据或鉴定解决",
    VERDICT_PARTIAL: "部分自认：一方认可的数额落在对方主张之内，差额才是争议标的",
    VERDICT_EXPLAINED: "可解释：差额有卷内可核的原因（预扣利息、换条、口径差）",
    VERDICT_SAME_SOURCE: "同源异读：双方引同一份材料得出相反结论，属解释问题",
    VERDICT_MISGROUP: "错配：两条命题其实不是同一个问题，须拆分谓词",
}

ISSUE_KINDS = {
    "fact": "事实争点（发生了什么）",
    "authenticity": "真实性争点（这份材料可不可信）",
    "legality": "合法性争点（取证与形式是否合法）",
    "relevance": "关联性争点（证据与待证事实是否有关）",
    "characterization": "定性争点（这事在法律上算什么）",
    "interpretation": "解释争点（同一份文书两种读法）",
    "legal_application": "法律适用争点（对规则本身的理解不同）",
}

PATHS = {
    "evidence": "举证（证明责任＋证明标准）",
    "expert": "鉴定（笔迹、形成时间、电子数据真实性）",
    "interpretation": "解释（文义、体系、目的、习惯）",
    "court": "法院依职权（本系统只登记，不代判）",
}

# kind → 允许的解决路径。characterization 不得配 evidence（C09）。
KIND_PATHS = {
    "fact": ["evidence", "expert"],
    "authenticity": ["expert", "evidence"],
    "legality": ["court"],
    "relevance": ["court"],
    "characterization": ["interpretation", "court"],
    "interpretation": ["interpretation"],
    "legal_application": ["court"],
}

# 争点状态
STATUS_OPEN = "open"
STATUS_ADMITTED = "admitted"
STATUS_MOOT = "moot"
STATUSES = {
    STATUS_OPEN: "未决",
    STATUS_ADMITTED: "因自认或可解释而关闭",
    STATUS_MOOT: "前提不成立（如该笔借款已被认定不存在）",
}

# 值比较的容差
DATE_TOLERANCE_DAYS = 3

# 零争点的情形说明（写进报告，不得作为通过依据）
EMPTY_OK = "本案全部命题均无不相容取值——无争点本身是结论，须在报告里写明"


# --------------------------------------------------------------------------
# C11 举证责任：争点级的归属
# --------------------------------------------------------------------------
# 谓词层记语义归属，落到具体当事人由 issue.burden_on 指定 party_id。
BURDEN_ASSERTANT = "assertant"    # 谁主张、谁举证
BURDEN_PLAINTIFF = "plaintiff"    # 法定归出借人／债权人
BURDEN_DEFENDANT = "defendant"    # 抗辩事由，归主张抗辩的一方
BURDEN_COURT = "court"            # 法院依职权，不发生举证责任分配

BURDENS = {
    BURDEN_ASSERTANT: "谁主张谁举证",
    BURDEN_PLAINTIFF: "法定由出借人／债权人举证",
    BURDEN_DEFENDANT: "法定由主张抗辩一方举证",
    BURDEN_COURT: "法院依职权认定，不分配举证责任",
}

BURDEN_COURT_ON = "court"   # issue.burden_on 取此值表示法院依职权

# 只列"偏离默认（谁主张谁举证）"的谓词。默认不写即 assertant。
BURDEN_BY_PREDICATE = {
    # 交付事实由出借人举证（民间借贷为实践合同）
    "loan.delivered_amount": BURDEN_PLAINTIFF,
    "loan.cash_amount": BURDEN_PLAINTIFF,
    "loan.principal_base": BURDEN_PLAINTIFF,
    "loan.purpose": BURDEN_PLAINTIFF,
    "money.nature": BURDEN_PLAINTIFF,
    # 私文书证的真实性由提交方（借据持有人）证明；对方只需使其真伪不明
    "loan.signature": BURDEN_PLAINTIFF,
    "loan.writing_process": BURDEN_PLAINTIFF,
    # 抗辩事由：主张者举证，不论写成否认还是抗辩
    "contract.validity": BURDEN_DEFENDANT,
    "contract.invalidity_ground": BURDEN_DEFENDANT,
    "case.usury": BURDEN_DEFENDANT,
    "case.limitation_status": BURDEN_DEFENDANT,
    "liability.guarantee_period": BURDEN_DEFENDANT,
    # 债权人主张共同债务，须就"用于共同生活／经营"举证
    "liability.spouse": BURDEN_PLAINTIFF,
    # 主张连带保证须证明有约定；无约定按 686 条推定为一般保证
    "liability.guarantee_mode": BURDEN_PLAINTIFF,
    # 时效中断由主张中断的一方举证（通常是原告）
    "case.limitation_interrupt": BURDEN_PLAINTIFF,
    # 依职权认定
    "party.substantive_role": BURDEN_COURT,
    "doc.settlement_scope": BURDEN_COURT,
    "case.allocation_order": BURDEN_COURT,
}


# --------------------------------------------------------------------------
# C12 失败语义：补不补得上，是两回事
# --------------------------------------------------------------------------
FAIL_STRENGTHEN = "strengthen"   # 证据不足，可补强
FAIL_UNCLEAR = "unclear"         # 真伪不明，按证明责任承担不利后果
FAIL_NA = "na"                   # 不适用（不靠举证解决）

FAILURE_MODES = {
    FAIL_STRENGTHEN: "证据不足，可补强（须写补证方向）",
    FAIL_UNCLEAR: "真伪不明（补不上，按证明责任分配不利后果）",
    FAIL_NA: "不适用（非举证路径，或法院依职权）",
}
EXHAUST_MIN = 10   # 判"真伪不明"必须写清为什么补不上


# --------------------------------------------------------------------------
# C15 结论位：争点最终影响判决的哪一个出口
# --------------------------------------------------------------------------
SLOTS = {
    "principal": "本金净额",
    "interest": "利息与费用",
    "capacity": "证据能力（可采性）",
    "elements": "请求权是否成立（含抗辩）",
    "procedure": "程序事项",
}


# --------------------------------------------------------------------------
# C16 推定：对方要举本证还是反证，取决于推定的种类
# --------------------------------------------------------------------------
PRESUMPTION_NONE = "none"
PRESUMPTION_LEGAL = "legal"
PRESUMPTION_FACTUAL = "factual"

PRESUMPTIONS = {
    PRESUMPTION_NONE: "无推定，按一般证明责任分配",
    PRESUMPTION_LEGAL: "法律推定：反驳方须举本证推翻，反证不足仅使其回到真伪不明",
    PRESUMPTION_FACTUAL: "事实推定：反证使事实陷入真伪不明即可，无需推翻",
}
PRESUMPTION_BASIS_MIN = 6   # 法律推定必须写依据


# --------------------------------------------------------------------------
# C14 自认的法定例外（证据规定第 8 条）
# --------------------------------------------------------------------------
ADM_NONE = "none"
ADMISSIONS = {
    ADM_NONE: "无例外，自认可以关闭争点",
    "identity": "涉身份关系，自认不生效",
    "public_interest": "涉公共利益，自认不生效",
    "false_claim": "有虚假诉讼／职业放贷嫌疑，自认不生效",
    "multiple": "同时涉及上述数项",
}

# 命中即要求标例外（只作触发，不代替判断）
ADMISSION_TRIGGERS = {
    "identity": ("夫妻", "婚姻", "配偶", "身份关系", "抚养", "继承", "未成年"),
    "false_claim": ("虚假诉讼", "职业放贷", "另案", "涉众", "恶意串通", "伪造"),
    "public_interest": ("公共利益", "社会公共", "不特定多数"),
}


# --------------------------------------------------------------------------
# C17 程序事项：不进争点图谱，单列
# --------------------------------------------------------------------------
# 本层只审证据卷宗：不设「到庭情况」一类，不以「未到庭」「缺席」作为命题取值。
# 卷内无相反主张的不生成争点，且不视为自认（自认须 posture=admit 并有可查陈述）。
PROCEDURAL_TYPES = {
    "jurisdiction": "管辖",
    "party": "当事人追加或变更",
    "expert": "鉴定",
    "evidence_deadline": "举证期限",
    "preservation": "保全",
    "other": "其他",
}
PROCEDURAL_STATUS = {
    "todo": "需要处理",
    "done": "已处理",
    "na": "无需处理",
}

# 输入只有证据卷宗。程序事项出现下列字样即报错，须删除该项，
# 不得改写成「卷内未载」。
OUT_OF_SCOPE_TERMS = (
    "到庭", "缺席", "未到", "出庭", "庭审笔录", "开庭", "送达", "释明",
    "合并审理", "中止诉讼", "是否答辩",
)


# --------------------------------------------------------------------------
# C13 概括否认：表态不是取值
# --------------------------------------------------------------------------
VAGUE_DENIALS = (
    "不予认可", "不认可", "有异议", "不属实", "不真实", "不予确认",
    "全部否认", "均否认", "不承认", "无关", "不同意",
)


# --------------------------------------------------------------------------
# C19 证据三性审查：真实性、合法性、关联性
# --------------------------------------------------------------------------
# 三性是证据能力的门槛，逐份证据过一遍（证据级），不是命题级。
# 命题回答"谁说了什么"，三性回答"这份材料能不能用"。
# 三性有问题分别通向不同争点：
#   真实性有争议 → authenticity 争点；合法性存疑 → legality 争点；
#   关联性存疑 → relevance 争点。

AUTH_UNDISPUTED = "undisputed"
AUTH_DISPUTED = "disputed"
AUTH_QUESTIONABLE = "questionable"
AUTH_NA = "na"
AUTH_STATUSES = {
    AUTH_UNDISPUTED: "真实性无争议",
    AUTH_DISPUTED: "真实性有争议（构成争点）",
    AUTH_QUESTIONABLE: "真实性存疑（需鉴定或补正）",
    AUTH_NA: "不适用（非实物证据）",
}

LEG_OK = "ok"
LEG_QUESTIONABLE = "questionable"
LEG_INADMISSIBLE = "inadmissible"
LEG_NA = "na"
LEG_STATUSES = {
    LEG_OK: "取证程序与形式合法",
    LEG_QUESTIONABLE: "合法性存疑",
    LEG_INADMISSIBLE: "依法应排除",
    LEG_NA: "不适用",
}

LEG_GROUND_NONE = "none"
LEG_GROUNDS = {
    LEG_GROUND_NONE: "无",
    "illegal_obtainment": "非法取证（严重侵害他人合法权益或违反法律禁止性规定）",
    "form_irregular": "证据形式不符合法定种类或要件",
    "no_original": "无法与原件核对",
    "other": "其他",
}

REL_RELEVANT = "relevant"
REL_IRRELEVANT = "irrelevant"
REL_UNCLEAR = "unclear"
REL_NA = "na"
REL_STATUSES = {
    REL_RELEVANT: "与待证事实有关联",
    REL_IRRELEVANT: "与待证事实无关联",
    REL_UNCLEAR: "关联性存疑",
    REL_NA: "不适用",
}
