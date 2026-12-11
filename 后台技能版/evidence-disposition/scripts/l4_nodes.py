# -*- coding: utf-8 -*-
"""L4 处置层的闭集定义 —— 全流程唯一来源。

三类内容：
    1. 分流表 —— 缺口（未决项）落到三种去向之一：动作 / 风险记录 / 无需处理。
    2. 动作类型与责任人 —— 动作怎么写、交给谁。
    3. 阻断规则 —— 缺口聚合后，能否进入送达／开庭。
"""

# --------------------------------------------------------------------------
# 三种去向
# --------------------------------------------------------------------------
DISPOSITION_ACTION = "action"   # 生成一个程序动作
DISPOSITION_RISK = "risk"       # 补不上，记录不利后果归属，不生成动作
DISPOSITION_NONE = "none"       # 无需处理（不适用／无需举证／不靠举证解决）

DISPOSITIONS = {
    DISPOSITION_ACTION: "生成程序动作",
    DISPOSITION_RISK: "风险记录：补不上，按证明责任归属不利后果",
    DISPOSITION_NONE: "无需处理",
}

# --------------------------------------------------------------------------
# 动作类型闭集
# --------------------------------------------------------------------------
ACTION_TYPES = {
    "supplement_investigation": "补充侦查（刑事）",
    "obtain_evidence":          "补充举证／调取证据（民事）",
    "expert_examination":       "鉴定／勘验",
    "witness_notice":           "通知证人出庭／调取言词证据",
    "court_investigate":        "法院依职权调查",
    "clarify":                  "释明／补强文本",
    "serve":                    "送达",
    "schedule":                 "排期／开庭",
    "notify":                   "告知／指定期限",
    "archive":                  "归档／记录",
}

ACTION_TYPE_IDS = list(ACTION_TYPES)

# --------------------------------------------------------------------------
# 分流表
# --------------------------------------------------------------------------
# 争点缺口按 failure_mode × resolution_path 两个字段查表。
# failure_mode 回答"补不补得上"，resolution_path 回答"用哪种方式补"。
ROUTING = {
    "strengthen": {
        "evidence": "obtain_evidence",      # 刑事语境下由 case_type 换成补充侦查
        "expert": "expert_examination",
        "interpretation": "clarify",
        "court": "court_investigate",
    },
    "unclear": {},        # 任何路径都是 risk
    "na": {},             # 任何路径都是 none
}

CRIMINAL_EVIDENCE_ACTION = "supplement_investigation"

# 程序事项（status=todo）按 type 查表
PROCEDURAL_ROUTING = {
    "expert": "expert_examination",
    "evidence_deadline": "notify",
    "party": "court_investigate",
    "jurisdiction": "court_investigate",
    "preservation": "notify",
    "other": "notify",
}

# 要件缺口按 floor × kind 分流
FLOOR_INSUFFICIENT = "支撑不足"
FLOOR_EXCLUDED = "不予采信"
FLOOR_NEED_NO_PROOF = "无需举证"
FLOOR_NOT_APPLICABLE = "不适用"
FLOOR_SUPPORTED = "已获充分支撑"

# kind 取自 L3 floors 的 kind 字段（claim=请求权／defense=抗辩／suit=诉讼）
CLAIM_KIND = "claim"

# --------------------------------------------------------------------------
# 阻断规则
# --------------------------------------------------------------------------
GATE_BLOCKED = "blocked"           # 存在阻断级缺口，不得进入送达／开庭
GATE_CONDITIONAL = "conditional"   # 存在非阻断缺口，可推进，但清单随案
GATE_CLEAR = "clear"               # 无缺口

GATES = {
    GATE_BLOCKED: "存在阻断级缺口，不得进入送达／开庭",
    GATE_CONDITIONAL: "存在非阻断缺口，可推进，但处置清单随案",
    GATE_CLEAR: "无缺口，可直接进入送达／排期",
}

BLOCK_R1 = "R1_claim_unclear"          # 请求权要件真伪不明
BLOCK_R2 = "R2_high_severity_unissued" # 高严重度争点补证未发出
BLOCK_R3 = "R3_evidence_excluded"      # 证据被排除，不得作为定案依据

BLOCK_DESCRIPTIONS = {
    BLOCK_R1: "请求权要件支撑不足且补不上（failure_mode=unclear），不利后果已落在原告一侧",
    BLOCK_R2: "严重度为高的争点可补证但补证动作尚未发出，不得开庭",
    BLOCK_R3: "存在被排除（不予采信）的证据，该证据不得作为定案依据",
}

# --------------------------------------------------------------------------
# 动作必填字段
# --------------------------------------------------------------------------
ACTION_REQUIRED_FIELDS = ("gap_ids", "type", "target", "what", "why", "acceptance")
ACTION_OPTIONAL_FIELDS = ("ref", "deadline")

# 空话黑名单：what 或 acceptance 出现这些，视为没写
EMPTY_PHRASES = (
    "进一步查清", "进一步核实", "进一步调查", "依法处理", "继续侦查",
    "查清事实", "补充侦查", "补充证据", "补强证据", "待查",
)

# --------------------------------------------------------------------------
# 责任人闭集（target）：按案由
# --------------------------------------------------------------------------
TARGETS_CIVIL = ("原告", "被告", "第三人", "法院", "鉴定机构", "其他")
TARGETS_CRIMINAL = ("公安", "检察", "法院", "被告人", "被害人", "鉴定机构", "其他")

# --------------------------------------------------------------------------
# 红线：本层不得产出的文书
# --------------------------------------------------------------------------
FORBIDDEN_OUTPUTS = ("送达回证", "决定书", "判决书", "裁定书", "调解书", "逮捕证", "起诉书")

# 动作状态机
ACTION_STATUS_DRAFT = "draft"       # 草稿
ACTION_STATUS_ISSUED = "issued"     # 已发出
ACTION_STATUS_SUPPLIED = "supplied" # 已回填
ACTION_STATUS_WAIVED = "waived"     # 已豁免

ACTION_STATUSES = {
    ACTION_STATUS_DRAFT: "草稿",
    ACTION_STATUS_ISSUED: "已发出",
    ACTION_STATUS_SUPPLIED: "已回填",
    ACTION_STATUS_WAIVED: "已豁免",
}

# 风险记录字段
RISK_REQUIRED_FIELDS = ("gap_id", "reason", "consequence")

# 无需处理记录字段
NONE_REQUIRED_FIELDS = ("gap_id", "reason")

# 豁免理由最少字数
WAIVE_REASON_MIN = 20
