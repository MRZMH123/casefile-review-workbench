# -*- coding: utf-8 -*-
"""L3 语义映射校验器。

查什么（编号对应 SKILL.md 的义务表）：
    L01  证据类型必须在法定八类里（闭集）
    L02  要件必须在 F1–F21 里（闭集）
    L03  案件要素必须在 K1–K8 里（闭集）
    L04  每份证据必须且只能归入一个证据类型
    L05  每份证据至少有一条要件映射，或登记弃映射的理由
    L06  每条要素抽取必须有出处，且出处能在 refs 里查到
    L07  间接档必须写桥；桥不许是空话
    L08  证据能力状态必须合法；判"不能单独"须对上第 90 条五项之一
    L09  反查：每个要件能列出支撑它的证据（反向指针不缺）
    L10  要素冲突：同一对象同一要素出现两个不相容取值
    L11  适用范围与映射对不上（激活了却零映射／没激活却有映射）
    L12  要件级弃映射缺理由，或指向闭集外的要件

核心算法是 compute_floor()：程序只算支撑档位的【下限】，
最终档由模型判。模型偏离下限必须写理由——这是 M2 约束成对的落地。

scope 与 kind 是两个维度：kind 管"这项谁举证"，scope 管"本案有没有这一项"。
两者混在一起会出现两种错——普通案子里 F8/F9/F10 永远零映射被算成"举证不足"，
或者只告借款人时却给夫妻共同债务挂了映射。分别由 EMPTY_IS_NORMAL 和
check_activation（L11）处理。

问题分两级。L09 与 L11 的左半边记为「案情缺口」（产物合格、案子缺证据），
其余记为「结构错误」（产物要返工）。退出码只看结构错误——
否则一起"原告举证不足"的案子会被当成"映射做坏了"。

要件级弃映射：有些要件的零映射不是缺口而是法律补位（F19 未约定范围按 691 条
补齐），一律算"举证不足"是把规则译错了。口子由 L12 看着：理由不足 20 字、
或指向闭集外，即为结构错误。L09 跳过已登记弃映射的要件，与 L11 口径对齐。
"""

import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from l3_nodes import (  # noqa: E402
    ADMISSIBILITY, DATE_TOLERANCE_DAYS, ELEMENT_IDS, ELEMENT_MAP,
    ELEMENT_KEYS, EMPTY_IS_NORMAL, GRADES, GRADES_COUNTED, KEY_MAP, KIND_LABEL,
    RULE90_CASES, SCOPE_LABEL, TYPE_IDS, TYPE_MAP, VERDICT_INADMISSIBLE,
    VERDICT_NA, VERDICT_NO_BURDEN, VERDICT_SUFFICIENT, VERDICT_WEAK,
)

# 桥不能是这些。写这些等于没写。
BRIDGE_BANAL = ("综上", "显然", "由此可见", "不言而喻", "众所周知", "如上所述")
BRIDGE_MIN_LEN = 15


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def pad(s, n):
    s = str(s)
    width = sum(2 if ord(c) > 127 else 1 for c in s)
    return s + " " * max(0, n - width)


def parse_date(v):
    if not v:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日"):
        try:
            from datetime import datetime
            return datetime.strptime(str(v)[:10], fmt).date()
        except ValueError:
            continue
    return None


def to_num(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("，", "").strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# 适用范围激活 —— 从 facts 独立算
# --------------------------------------------------------------------------
# 撤销抗辩的关键词。这里刻意不收单字「撤销」——卷里「申请撤诉」「撤销起诉」
# 都会命中它，于是一起普通案子凭空多出 F14／F15 两个缺口。只收能指向
# 实体撤销权的词组。
REVOCATION_KW = ("可撤销", "撤销权", "请求撤销", "撤销合同", "欺诈", "胁迫",
                 "显失公平", "重大误解")
# 债务加入的关键词。含「差额补足」「流动性支持」是因为担保解释 36 条把这两类
# 增信文件也拉进了"保证还是加入"的辨别范围，出现即须判性质。
JOINDER_KW = ("加入债务", "债务加入", "共同偿还", "共同还款", "共同承担",
              "愿意承担", "承诺还款", "差额补足", "流动性支持")
# 表见代理的关键词。前提是"以他人名义"——所以收的都是代签、无权代理一类，
# 不收单字「代理」（诉讼代理人、委托代理人在卷里遍地都是）。
AGENCY_KW = ("代签", "代为签署", "无权代理", "超越代理权", "代理权终止",
             "表见代理", "未经授权", "擅自以", "冒名")


def _claim_texts(facts):
    """把 facts 里承载"主张"的文本摊平，附上出处。

    只读客观字段：诉请、证据的证明对象、答辩要点（若上游提供）。
    不读 l3.json 里模型写的任何自述——那是被审查对象，不是判据。
    """
    out = []
    for c in facts.get("claims") or []:
        out.append(("claims:%s" % (c.get("claim_id") or "?"),
                    str(c.get("item") or "")))
    for e in facts.get("evidence_items") or []:
        out.append(("evidence:%s" % (e.get("evidence_id") or "?"),
                    str(e.get("prove_object_stated") or "")))
    for i, d in enumerate(facts.get("defenses") or []):
        if isinstance(d, dict):
            txt = " ".join(str(d.get(k) or "") for k in
                           ("item", "text", "content", "summary", "basis", "name"))
            out.append(("defenses:%s" % (d.get("defense_id") or i), txt))
        else:
            out.append(("defenses:%s" % i, str(d)))
    return out


def _hit(texts, kws):
    """返回（是否命中, 依据）。依据写成「出处 出现「词」」，便于人工复核。"""
    for where, txt in texts:
        for k in kws:
            if k in txt:
                return True, "%s 出现「%s」" % (where, k)
    return False, ""


def activation_trace(facts):
    """每个 scope 的激活状态与依据。

    判据只认 facts 里的当事人清单、担保清单、诉请和证据的证明对象，
    不读模型的自述。模型在 l3.json 里写"本案无配偶"不算数——当事人表里 P3
    写着「借款配偶／本诉被告」，那就是有，回避不了。

    为什么不由模型声明：声明权等于免责权。一句"本案不涉及"就能把
    F8／F14／F16 几项从分母里抹掉，报告立刻好看，但那是假的好看。

    为什么每条都留 why：这几个判据是启发式的（尤其撤销、加入、代签三路），
    会漏。漏的方向是"少算"，少算不会让报告难看，所以不会引起注意——
    必须把依据打出来，让人能对着卷宗自己核一遍，才发现"这条其实有，程序没认"。
    """
    parties = facts.get("parties", []) or []
    secs = facts.get("securities", []) or []
    claims = facts.get("claims", []) or []
    texts = _claim_texts(facts)

    def is_dft(p):
        return any("被告" in str(r) for r in (p.get("procedural_roles") or []))

    def is_personal_security(s):
        """人的担保（保证）→ True；抵押／质押／留置等物的担保 → False。"""
        t = str(s.get("type") or "")
        if "保证" in t:
            return True
        if any(x in t for x in ("抵押", "质押", "留置", "定金")):
            return False
        return "担保" in t

    # ── 配偶 ────────────────────────────────────────────────────────────
    spouse, spouse_why = False, ""
    for p in parties:
        role = str(p.get("substantive_role") or "")
        if "配偶" in role and is_dft(p):
            spouse, spouse_why = True, "%s 的角色为「%s」且列为被告" % (
                p.get("party_id"), role)
            break
    if not spouse:
        for c in claims:
            item = str(c.get("item") or "")
            if ("配偶" in item or "夫妻" in item or "共同债务" in item) and "连带" in item:
                spouse, spouse_why = True, "%s 直接要求配偶连带" % c.get("claim_id")
                break

    # ── 保证 ────────────────────────────────────────────────────────────
    guar, guar_why = False, ""
    for s in secs:
        if is_personal_security(s):
            guar, guar_why = True, "%s 为人的担保（%s）" % (
                s.get("sec_id"), s.get("type"))
            break
    if not guar:
        for p in parties:
            role = str(p.get("substantive_role") or "")
            if ("保证" in role or "担保" in role) and is_dft(p):
                guar, guar_why = True, "%s 的角色为「%s」且列为被告" % (
                    p.get("party_id"), role)
                break
    if not guar:
        for c in claims:
            item = str(c.get("item") or "")
            if "保证" in item or "担保" in item:
                guar, guar_why = True, "%s 文本含保证／担保" % c.get("claim_id")
                break

    # 连带责任保证的两条要件（F11／F12）只在原告主动要「连带」时才进分母。
    # 只看诉请文本，不看模型怎么说：主张了什么，就举证什么。
    joint, joint_why = False, ""
    if guar:
        for c in claims:
            if "连带" in str(c.get("item") or ""):
                joint = True
                joint_why = "%s 主张「连带」" % c.get("claim_id")
                break

    # ── 撤销 ────────────────────────────────────────────────────────────
    # 撤销是形成权，必须由当事人主张；法院不主动替谁撤销。
    # 所以只看"有没有人主张"，不看"事实上有没有欺诈"。
    rev, rev_why = _hit(texts, REVOCATION_KW)

    # ── 债务加入 ────────────────────────────────────────────────────────
    # 两个入口：担保清单里出现第三人为"加入债务"性质的主体，或诉请／证明对象
    # 里出现加入债务的表述。配偶与保证人不算——那两条各有自己要件。
    joinder, joinder_why = _hit(texts, JOINDER_KW)
    if not joinder:
        for p in parties:
            role = str(p.get("substantive_role") or "")
            if any(k in role for k in ("加入债务", "债务加入", "共同债务人")):
                joinder, joinder_why = True, "%s 的角色为「%s」" % (
                    p.get("party_id"), role)
                break

    # ── 表见代理 ────────────────────────────────────────────────────────
    agency, agency_why = _hit(texts, AGENCY_KW)
    if not agency:
        for p in parties:
            blob = "%s %s" % (p.get("substantive_role") or "",
                              p.get("relation_stated") or "")
            if any(k in blob for k in ("代签", "代签人", "代理人")):
                agency, agency_why = True, "%s 的角色／关系含代签、代理" % p.get("party_id")
                break

    # ── 共同保证 ────────────────────────────────────────────────────────
    # 按 loan_id 分组数人头：两笔不同借款各有一个保证人，不构成"同一债务
    # 两个以上保证人"（699 条的前提是同一债务）。
    by_loan = defaultdict(list)
    for s in secs:
        if is_personal_security(s):
            by_loan[s.get("loan_id") or "?"].append(s.get("guarantor_party_id"))
    multi, multi_why = False, ""
    for lid, gs in by_loan.items():
        gs = {g for g in gs if g}
        if len(gs) >= 2:
            multi = True
            multi_why = "%s 项下保证人 %s 共 %d 人" % (lid, "、".join(sorted(gs)), len(gs))
            break

    # ── 最高额保证 ──────────────────────────────────────────────────────
    maxg, maxg_why = False, ""
    for s in secs:
        t = str(s.get("type") or "")
        if is_personal_security(s) and "最高额" in t:
            maxg, maxg_why = True, "%s 类型为「%s」" % (s.get("sec_id"), t)
            break
        if is_personal_security(s) and (s.get("max_amount") not in (None, "", [])):
            maxg, maxg_why = True, "%s 载有最高债权额" % s.get("sec_id")
            break

    return {
        "always": (True, "恒需"),
        "spouse_sued": (spouse, spouse_why),
        "guarantor_sued": (guar, guar_why),
        "joint_guarantee_claimed": (joint, joint_why),
        "revocation_claimed": (rev, rev_why),
        "debt_joinder_claimed": (joinder, joinder_why),
        "agency_claimed": (agency, agency_why),
        "multi_guarantor": (multi, multi_why),
        "max_amount_guarantee": (maxg, maxg_why),
    }


def activated(facts):
    """本案激活了哪些 scope —— 布尔视图。"""
    return {k: v[0] for k, v in activation_trace(facts).items()}


def in_scope(fid, act):
    return act.get(ELEMENT_MAP[fid].get("scope"), False)


# --------------------------------------------------------------------------
# L01–L03 闭集
# --------------------------------------------------------------------------
def check_closed_set(l3):
    bad = []
    for c in l3.get("classifications", []) or []:
        t = c.get("type")
        if t not in TYPE_IDS:
            bad.append({"code": "L01", "where": c.get("evidence_id"),
                        "value": t,
                        "why": "证据类型「%s」不在法定八类里" % t,
                        "fix": "只能填 %s 之一；自创分类会丢掉该种类自带的证据规则"
                               % "／".join(TYPE_IDS)})
        sub = c.get("sub")
        if t in TYPE_MAP and sub and sub not in TYPE_MAP[t]["subs"]:
            bad.append({"code": "L01", "where": c.get("evidence_id"),
                        "value": "%s/%s" % (t, sub),
                        "why": "子类「%s」不在 %s 的预设子类里" % (sub, t),
                        "fix": "子类只是检索标签，造新的没有意义；确实需要请改 l3_nodes.py"})

    for m in l3.get("mappings", []) or []:
        e = m.get("element")
        if e not in ELEMENT_IDS:
            bad.append({"code": "L02", "where": "%s→%s" % (m.get("evidence_id"), e),
                        "value": e,
                        "why": "要件「%s」不在 F1–F%s 里" % (e, ELEMENT_IDS[-1][1:]),
                        "fix": "只能填 %s；要加要件先改 l3_nodes.py 并重新生成表二"
                               % "／".join(ELEMENT_IDS)})

    for k in l3.get("keys", []) or []:
        kid = k.get("k_id")
        if kid not in ELEMENT_KEYS:
            bad.append({"code": "L03", "where": "%s.%s" % (k.get("evidence_id"), kid),
                        "value": kid,
                        "why": "要素「%s」不在 K1–K8 里" % kid,
                        "fix": "只能填 %s" % "／".join(ELEMENT_KEYS)})
    return bad


# --------------------------------------------------------------------------
# L04–L05 完整性
# --------------------------------------------------------------------------
def check_completeness(l3, facts):
    bad = []
    ev_ids = [e["evidence_id"] for e in facts.get("evidence_items", [])]
    cls = defaultdict(list)
    for c in l3.get("classifications", []) or []:
        cls[c.get("evidence_id")].append(c)

    for eid in ev_ids:
        n = len(cls.get(eid, []))
        if n == 0:
            bad.append({"code": "L04", "where": eid, "value": "—",
                        "why": "这份证据没有归入任何法定证据种类",
                        "fix": "每份证据必须且只能有一个 T；找不到对应种类"
                               "说明它不是证据，是线索"})
        elif n > 1:
            bad.append({"code": "L04", "where": eid, "value": "%d 个" % n,
                        "why": "同一份证据被归入 %d 个证据种类" % n,
                        "fix": "法定种类互斥；一份材料含多种证据的，拆成多份证据分别编目"})

    mapped = {m.get("evidence_id") for m in l3.get("mappings", []) or []}
    waived = {w.get("evidence_id"): w for w in l3.get("mapping_waivers", []) or []}
    for eid in ev_ids:
        if eid in mapped:
            continue
        w = waived.get(eid)
        if not w:
            bad.append({"code": "L05", "where": eid, "value": "无映射",
                        "why": "这份证据没有指向任何要件，也没有登记为什么",
                        "fix": "要么补映射，要么在 mapping_waivers 里写明"
                               "「与本案要件无关」及依据"})
        elif not w.get("reason") or len(str(w["reason"])) < 10:
            bad.append({"code": "L05", "where": eid, "value": "理由过短",
                        "why": "弃映射登记了，但没说清为什么",
                        "fix": "写清这份证据证明了什么别的、为什么不进要件映射"})
    return bad


# --------------------------------------------------------------------------
# L06 要素抽取的出处
# --------------------------------------------------------------------------
def check_key_refs(l3, facts):
    bad = []
    refs = {r["ref_id"]: r for r in facts.get("refs", [])}
    keys = l3.get("keys", []) or []

    if not keys:
        bad.append({"code": "L06", "where": "—", "value": "0 条",
                    "why": "一条要素抽取都没有。没有要素层，冲突就无处落地",
                    "fix": "每份记载了金额／日期／主体的证据，至少抽一条 K"})

    for k in keys:
        rid = k.get("ref")
        where = "%s.%s" % (k.get("evidence_id"), k.get("k_id"))
        if not rid:
            bad.append({"code": "L06", "where": where, "value": "无 ref",
                        "why": "要素值没有出处，等于凭空来的",
                        "fix": "指向 refs 里的 ref_id"})
        elif rid not in refs:
            bad.append({"code": "L06", "where": where, "value": rid,
                        "why": "出处「%s」在 refs 里不存在" % rid,
                        "fix": "补 refs，或改成真实存在的 ref_id"})
        if k.get("value") in (None, "", []):
            bad.append({"code": "L06", "where": where, "value": "空值",
                        "why": "登记了要素但没有值",
                        "fix": "有值填值；卷里没写的，用 value=null 并写 stated=false"})
    return bad


# --------------------------------------------------------------------------
# L07 桥
# --------------------------------------------------------------------------
def check_bridges(l3):
    bad = []
    for m in l3.get("mappings", []) or []:
        where = "%s→%s" % (m.get("evidence_id"), m.get("element"))
        g = m.get("grade")
        p = m.get("polarity") or "support"
        if p not in ("support", "against"):
            bad.append({"code": "L07", "where": where, "value": p,
                        "why": "方向「%s」不合法" % p,
                        "fix": "只能填 support（支持）／against（反驳）；"
                               "反驳证据不许当成支撑证据混进去"})
        if g not in GRADES:
            bad.append({"code": "L07", "where": where, "value": g,
                        "why": "档位「%s」不在三档里" % g,
                        "fix": "只能填 直接／间接／仅相关"})
            continue
        if g == "间接":
            b = (m.get("bridge") or "").strip()
            if not b:
                bad.append({"code": "L07", "where": where, "value": "空",
                            "why": "间接档没写桥。桥是模型最爱跳过的那一跳",
                            "fix": "写成一句可被对方反驳的话：凭什么这笔转账就是本案借款"})
            elif len(b) < BRIDGE_MIN_LEN:
                bad.append({"code": "L07", "where": where, "value": b[:20],
                            "why": "桥只有 %d 字，撑不起一个推断" % len(b),
                            "fix": "至少要能说清「凭什么」和「若桥不成立会怎样」"})
            elif any(b == w or b.startswith(w) and len(b) < 25 for w in BRIDGE_BANAL):
                bad.append({"code": "L07", "where": where, "value": b[:20],
                            "why": "桥是空话（「%s」开头），没有可攻击的命题" % b[:6],
                            "fix": "能被攻击才算可核查；写成「综上」等于没写"})
        if p == "against" and not (m.get("reason") or "").strip():
            bad.append({"code": "L07", "where": where, "value": "缺理由",
                        "why": "标了反驳，但没写它反驳的是哪一点",
                        "fix": "写清「这份证据否定的是什么命题」；"
                               "反驳比支持更需要理由，因为它会推翻已算出的东西"})
    return bad


# --------------------------------------------------------------------------
# L08 证据能力
# --------------------------------------------------------------------------
def check_admissibility(l3, facts):
    bad = []
    ev_ids = {e["evidence_id"] for e in facts.get("evidence_items", [])}
    adm = {a.get("evidence_id"): a for a in l3.get("admissibility", []) or []}

    for eid in ev_ids:
        if eid not in adm:
            bad.append({"code": "L08", "where": eid, "value": "未判定",
                        "why": "没有证据能力结论。能力先行，缺一格就没法算支撑",
                        "fix": "标 admissible／corroboration_required／excluded"})

    for eid, a in adm.items():
        st = a.get("state")
        if st not in ADMISSIBILITY:
            bad.append({"code": "L08", "where": eid, "value": st,
                        "why": "能力状态「%s」不合法" % st,
                        "fix": "只能填 %s" % "／".join(ADMISSIBILITY)})
            continue
        if st == "corroboration_required":
            c = a.get("rule90_case")
            if not c:
                bad.append({"code": "L08", "where": eid, "value": "缺事由",
                            "why": "判了「不能单独作为认定依据」，但没说是第 90 条哪一项",
                            "fix": "填 %s 之一" % "／".join(RULE90_CASES)})
            elif c not in RULE90_CASES:
                bad.append({"code": "L08", "where": eid, "value": c,
                            "why": "事由「%s」对不上第 90 条五项" % c,
                            "fix": "只有这五项能推出「不能单独」；其余情形要么可采、要么排除"})
        if st == "excluded" and not (a.get("basis") or "").strip():
            bad.append({"code": "L08", "where": eid, "value": "缺依据",
                        "why": "判了不可采，但没写凭什么排除",
                        "fix": "写明：非法取证／来源不明／侵害他人权益，并指出卷内位置"})
    return bad


# --------------------------------------------------------------------------
# L09 反向指针 + L10 冲突
# --------------------------------------------------------------------------
def reverse_index(l3, facts):
    """由要件反查证据。程序生成，不许模型自己写。"""
    docs = {e["evidence_id"]: e.get("doc_id") for e in facts.get("evidence_items", [])}
    idx = {f: [] for f in ELEMENT_IDS}
    for m in l3.get("mappings", []) or []:
        f = m.get("element")
        if f in idx:
            idx[f].append({
                "evidence_id": m.get("evidence_id"),
                "doc_id": docs.get(m.get("evidence_id")),
                "grade": m.get("grade"),
                "bridge": m.get("bridge") or "",
            })
    return idx


def check_reverse(l3, facts=None):
    act = activated(facts or {})
    bad = []
    # 要件级弃映射：登记了就说明"这一项我想过了，确实无处落位"，
    # 与"漏了"不同。所以 L09 不再报——否则 F19（未约定保证范围，按 691 条
    # 法定补位）这类"依法无需举证"会被当成原告缺口，报告读起来像在做错事。
    # 口子的防线在 L12：弃映射必须写清理由，不能一句话把要件从分母里摘掉。
    waived_e = {w.get("element") for w in l3.get("mapping_waivers", []) or []
                if w.get("element")}
    for f in ELEMENT_IDS:
        if not in_scope(f, act):
            continue          # 本案没这一项，零映射不是缺口
        rows = [m for m in l3.get("mappings", []) or [] if m.get("element") == f]
        meta = ELEMENT_MAP[f]
        if not rows and meta["kind"] == "claim" and f not in waived_e:
            # 请求权要件为空，不是校验失败，是案件事实——但必须显式记录
            bad.append({"code": "L09", "where": f, "value": "0 份",
                        "why": "「%s」是请求权要件，但一份证据都没指向它" % meta["name"],
                        "fix": "确有证据的补映射；确实没有的，这就是本案的证据缺口，"
                               "须在报告缺口表里单列"})
    # 反向指针完整性：每条映射都能在索引里找到
    idx = reverse_index(l3, {"evidence_items": []})
    for f, items in idx.items():
        for it in items:
            if not it["evidence_id"]:
                bad.append({"code": "L09", "where": f, "value": "—",
                            "why": "映射记录缺 evidence_id，反查会断",
                            "fix": "补 evidence_id"})
    return bad


# --------------------------------------------------------------------------
# L11 适用范围与映射对不对得上
# --------------------------------------------------------------------------
def check_activation(l3, facts):
    """两个方向都查。

    激活了却零映射 —— 当事人表里有配偶／保证人，却没有任何证据指向 F8–F10。
                     这多半是漏映射，不是"确实没证据"：人都在庭上了。
    没激活却有映射 —— 把证据硬塞进本案不存在的要件。比如只告了借款人，
                     却给 F8 夫妻共同债务挂了一条映射，等于替原告加了一项诉请。

    没有 scope 时，F8–F10
    要么不存在，要么必须永远算，两种情况都错。
    """
    act = activated(facts)
    trace = activation_trace(facts)
    bad = []
    mapped = set()
    for m in l3.get("mappings", []) or []:
        mapped.add(m.get("element"))
    waived = {w.get("element") for w in l3.get("mapping_waivers", []) or []
              if w.get("element")}

    for f in ELEMENT_IDS:
        meta = ELEMENT_MAP[f]
        sc = meta.get("scope")
        if sc == "always":
            continue
        on = act.get(sc, False)
        if on and f not in mapped and f not in waived:
            bad.append({"code": "L11", "where": f, "value": SCOPE_LABEL.get(sc, sc),
                        "why": "「%s」已激活（%s），但既没有映射，也没登记弃映射"
                               % (meta["name"], trace.get(sc, (True, ""))[1] or "依据在上游清单里"),
                        "fix": "补映射；确实无从落位的，在 mapping_waivers 里带上 "
                               "element 写清理由"})
        if (not on) and f in mapped:
            bad.append({"code": "L11", "where": f, "value": "越界映射",
                        "why": "「%s」的激活条件未满足（%s），却被映射了"
                               % (meta["name"], SCOPE_LABEL.get(sc, sc)),
                        "fix": "删掉这条映射；确属本案争点的，先在 facts 里补齐当事人"})
    return bad


# --------------------------------------------------------------------------
# L12 要件级弃映射：允许留空，但必须说清凭什么
# --------------------------------------------------------------------------
# 这个口子接的是 F19「保证范围及于原告主张的债权项」这一类：
# 借条只写「担保人（签名并捺印）」，没约定范围。按 691 条，
# 未约定时保证范围由法律补齐——**这一项本来就没有证据可指，也不需要指**。
# 没有口径，它就只能是"原告举证不足"，而那不是事实，是规则的误译。
#
# 口子的风险同样明确：一句「本案不涉及」就能把任何要件从分母里摘掉，
# 分母小了，支撑率自然好看。所以理由必须指出**具体条文或具体事实**，
# 长度只是最低门槛——真正的防线是"读的人能据此复核"。
ELEMENT_WAIVER_MIN_LEN = 20


def check_element_waivers(l3):
    bad = []
    for w in l3.get("mapping_waivers", []) or []:
        f = w.get("element")
        if not f:
            continue            # 证据级弃映射，归 L05 管
        where = "弃映射·%s" % f
        if f not in ELEMENT_IDS:
            bad.append({"code": "L12", "where": where, "value": f,
                        "why": "弃映射指向的要件「%s」不在闭集里" % f,
                        "fix": "只能填 %s" % "／".join(ELEMENT_IDS)})
            continue
        reason = str(w.get("reason") or "").strip()
        if len(reason) < ELEMENT_WAIVER_MIN_LEN:
            bad.append({"code": "L12", "where": where,
                        "value": "%d 字" % len(reason),
                        "why": "「%s」登记了弃映射，理由只有 %d 字，"
                               "撑不起「这一项确实无需举证」" % (ELEMENT_MAP[f]["name"],
                                                          len(reason)),
                        "fix": "写清是法律补位（指出条文，如「未约定范围，"
                               "按 691 条法定范围」）还是本案不存在该争点"})
    return bad


def conflicts(l3):
    """同一对象、同一要素、两个不相容取值 → 一个候选争点。

    判定按值类型走，不靠语感（audit-constraints.md 第 3.1 节）。
    """
    groups = defaultdict(list)
    for k in l3.get("keys", []) or []:
        groups[(k.get("k_id"), k.get("subject") or "本案")].append(k)

    out = []
    for (kid, subject), rows in groups.items():
        vals = [r for r in rows if r.get("value") is not None]
        if len(vals) < 2:
            continue
        meta = KEY_MAP.get(kid, {})
        vt = meta.get("value_type")

        hits = []
        if vt == "amount":
            nums = {to_num(r["value"]) for r in vals}
            nums.discard(None)
            if len(nums) > 1:
                hits = sorted(nums)
        elif vt == "date":
            ds = [parse_date(r["value"]) for r in vals]
            ds = [d for d in ds if d]
            if len(ds) >= 2 and (max(ds) - min(ds)).days > DATE_TOLERANCE_DAYS:
                hits = ["%s ~ %s" % (min(ds), max(ds))]
        elif vt in ("party", "account", "place", "sign", "term"):
            vs = {str(r["value"]).strip() for r in vals}
            vs.discard("")
            if len(vs) > 1:
                hits = sorted(vs)
        elif vt == "rate":
            vs = {to_num(r["value"]) for r in vals}
            vs.discard(None)
            if len(vs) > 1:
                hits = sorted(vs)

        if hits:
            out.append({
                "k_id": kid, "k_name": meta.get("name"), "subject": subject,
                "value_type": vt, "values": hits,
                "sources": [{"evidence_id": r.get("evidence_id"), "value": r.get("value"),
                             "ref": r.get("ref")}
                            for r in vals],
                "verdict": "待判",
                "note": "程序只负责撞出来。是不是真冲突（口径不同／时间点不同／"
                        "一个是约定一个是实际），由模型判并在争点表里落地",
            })
    return out


# --------------------------------------------------------------------------
# 核心：支撑档位的下限
# --------------------------------------------------------------------------
def compute_floor(l3, facts):
    """程序算下限，模型判最终档。

    规则：
      1. 先按能力筛：excluded 一律出局，不参与任何计数
      2. 全被排除 → 不予采信（且记下"是被排除"而非"没提交"）
      3. 有直接档且可采 → 已获充分支撑
      4. 直接档但"不能单独"（第 90 条）→ 须有独立来源印证，否则支撑不足
      5. 只有间接／仅相关 → 支撑不足
      6. 一份都没有 → 支撑不足

    方向在筛之前就分开：against 的不进支撑计数，只进"相反证据"清单。
    """
    docs = {e["evidence_id"]: e.get("doc_id") for e in facts.get("evidence_items", [])}
    adm = {a.get("evidence_id"): a.get("state") for a in l3.get("admissibility", []) or []}
    act = activated(facts)
    # 要件级弃映射要在这里也认一次。L09／L11 已经认了，如果算下限时不认，
    # 报告会自相矛盾：校验说"这一项登记过、不算缺口"，支撑表却说"支撑不足"。
    # 一处说无需举证、一处说原告没举证，读的人只能信一个，而两个都是本程序说的。
    elem_waiver = {w.get("element"): str(w.get("reason") or "")
                   for w in l3.get("mapping_waivers", []) or [] if w.get("element")}

    by_elem = defaultdict(list)
    for m in l3.get("mappings", []) or []:
        by_elem[m.get("element")].append(m)

    out = {}
    for f in ELEMENT_IDS:
        links = by_elem.get(f, [])
        meta = ELEMENT_MAP[f]
        rec = {"element": f, "name": meta["name"], "kind": meta["kind"],
               "burden": meta["burden"], "scope": meta.get("scope"),
               "applicable": True, "n_links": len(links), "against": []}

        # 本案没有这一项 → 不进分母，但要留痕说明为什么不在
        if not in_scope(f, act):
            rec.update({"floor": VERDICT_NA, "applicable": False,
                        "origin": "out_of_scope",
                        "reason": "本案未涉及：%s" % SCOPE_LABEL.get(meta.get("scope"), "")})
            out[f] = rec
            continue

        # 方向先分开：反驳证据不参与支撑计数，但必须留名
        pro = [m for m in links if (m.get("polarity") or "support") == "support"]
        con = [m for m in links if m.get("polarity") == "against"]
        rec["against"] = [{"evidence_id": m.get("evidence_id"),
                           "grade": m.get("grade"),
                           "reason": (m.get("reason") or "")[:60]} for m in con]

        if not pro:
            # 已经登记弃映射的，先看它。这是显式判断，比下面两张默认表更具体。
            # 但如果卷里存在相反证据，一律不认——有反证就必须正面处理，
            # 不能靠一张"我用不着举证"的登记绕过去。
            if f in elem_waiver and not con:
                rec.update({"floor": VERDICT_NO_BURDEN, "applicable": False,
                            "origin": "element_waiver",
                            "reason": "已登记要件级弃映射：%s" % elem_waiver[f][:56]})
                out[f] = rec
                continue
            # 没人主张就不需要举证 —— 这不是缺口，别算进"支撑不足"
            if f in EMPTY_IS_NORMAL and not con:
                # 两类要分开说：抗辩类是"没人主张"，诉讼要件是"法院依职权"。
                # 混成一句"无人主张该事由"，读的人会以为 F18 也要有人来提。
                if meta["kind"] == "procedural":
                    rec.update({"floor": VERDICT_NO_BURDEN, "applicable": False,
                                "origin": "ex_officio",
                                "reason": "诉讼要件，由法院依职权审查，不分配举证责任；"
                                          "零映射不构成任何一方的负担"})
                else:
                    rec.update({"floor": VERDICT_NO_BURDEN, "applicable": False,
                                "origin": "not_asserted",
                                "reason": "无人主张该事由（无相反证据亦无支撑证据），"
                                          "本项不构成举证负担"})
                out[f] = rec
                continue
            rec.update({"floor": VERDICT_WEAK,
                        "origin": "against_only" if con else "empty",
                        "reason": ("只有 %d 份反驳证据，没有任何支撑证据" % len(con))
                                  if con else "未提交任何指向该要件的证据"})
            out[f] = rec
            continue

        states = [(m, adm.get(m.get("evidence_id"), "admissible")) for m in pro]
        excluded = [x for x in states if x[1] == "excluded"]
        usable = [x for x in states if x[1] != "excluded"]

        if not usable:
            rec.update({"floor": VERDICT_INADMISSIBLE, "origin": "all_excluded",
                        "reason": "%d 份证据全部因证据能力被排除；"
                                  "与「未提交」不是一回事" % len(excluded)})
            out[f] = rec
            continue

        direct = [x for x in usable if x[0].get("grade") == "直接"]
        indirect = [x for x in usable if x[0].get("grade") == "间接"]
        related = [x for x in usable if x[0].get("grade") == "仅相关"]

        solid = [x for x in direct if x[1] == "admissible"]
        if solid:
            rec.update({"floor": VERDICT_SUFFICIENT, "origin": "direct+admissible",
                        "reason": "%s 为直接档且可采" %
                                  "、".join(x[0]["evidence_id"] for x in solid)})
            out[f] = rec
            continue

        if direct:
            # 全是"不能单独"的直接档，找独立来源
            srcs = {docs.get(x[0].get("evidence_id")) for x in direct}
            others = [x for x in usable
                      if x[0].get("grade") in GRADES_COUNTED
                      and docs.get(x[0].get("evidence_id")) not in srcs]
            need = [x[0]["evidence_id"] for x in direct]
            if others:
                rec.update({"floor": VERDICT_SUFFICIENT, "origin": "corroborated",
                            "reason": "%s 不能单独认定（第 90 条），但有独立来源 %s 印证"
                                      % ("、".join(need),
                                         "、".join(x[0]["evidence_id"] for x in others))})
            else:
                rec.update({"floor": VERDICT_WEAK, "origin": "rule90_alone",
                            "reason": "%s 直接记载了该事实，但属第 90 条「不能单独"
                                      "作为认定依据」，卷内无独立来源印证" % "、".join(need)})
            out[f] = rec
            continue

        if indirect:
            rec.update({"floor": VERDICT_WEAK, "origin": "indirect_only",
                        "reason": "仅有间接档 %s，需桥成立且无相反证据才可能升高"
                                  % "、".join(x[0]["evidence_id"] for x in indirect)})
        elif related:
            rec.update({"floor": VERDICT_WEAK, "origin": "related_only",
                        "reason": "仅有仅相关档 %s，按 R3-3 不计入支撑"
                                  % "、".join(x[0]["evidence_id"] for x in related)})
        else:
            rec.update({"floor": VERDICT_WEAK, "origin": "no_counted",
                        "reason": "无计入支撑的档位"})
        out[f] = rec
    return out


# --------------------------------------------------------------------------
# 两类问题：产物不合格，还是案子本身证据不足
# --------------------------------------------------------------------------
# L09 与 L11 的左半边（激活了却零映射）说的都是同一件事：这个要件没人举证。
# 它可能有两种成因——模型漏映射，或者原告确实没证据。两者都该进报告，
# 但都不是"产物不合格"：格式、闭集、出处、桥、能力全都合规。
#
# 混在一张表里的后果很具体：原告主张配偶连带、保证人连带，卷内
# 却没有任何支撑证据。若算作"校验不通过 2 处"，读的人会以为映射做坏了，
# 于是去改产物；实际该改的是诉讼策略。
#
# 所以分开：「结构错误」= 产物要返工；「案情缺口」= 产物合格，案子缺证据。
GAP_CODES = {"L09"}


def severity(issue):
    if issue.get("code") in GAP_CODES:
        return "gap"
    # L11 两个方向不一样：越界映射是产物错（给本案不存在的要件挂了映射），
    # 激活了却零映射是案情缺口（人在庭上，却没人为这一项举证）。
    if issue.get("code") == "L11" and issue.get("value") != "越界映射":
        return "gap"
    return "error"


# --------------------------------------------------------------------------
# 汇总
# --------------------------------------------------------------------------
def run(facts, l3):
    issues = []
    issues += check_closed_set(l3)
    issues += check_completeness(l3, facts)
    issues += check_key_refs(l3, facts)
    issues += check_bridges(l3)
    issues += check_admissibility(l3, facts)
    issues += check_reverse(l3, facts)
    issues += check_activation(l3, facts)
    issues += check_element_waivers(l3)

    for i in issues:
        i["severity"] = severity(i)
    n_err = sum(1 for i in issues if i["severity"] == "error")

    trace = activation_trace(facts)
    return {
        "issues": issues,
        "counts": {"error": n_err, "gap": len(issues) - n_err},
        "scopes": {k: v[0] for k, v in trace.items()},
        "activation": {k: {"on": v[0], "why": v[1]} for k, v in trace.items()},
        "floors": compute_floor(l3, facts),
        "conflicts": conflicts(l3),
        "reverse_index": reverse_index(l3, facts),
    }


def render(res, facts):
    issues = res["issues"]
    by_code = defaultdict(list)
    for i in issues:
        by_code[i["code"]].append(i)

    print(pad("编号", 6) + pad("性质", 6) + pad("结果", 6) + "说明")
    print("-" * 88)
    names = {
        "L01": "证据类型越出法定八类",
        "L02": "要件越出闭集",
        "L03": "要素越出闭集",
        "L04": "证据未归类或归类重复",
        "L05": "证据无映射且无弃映射理由",
        "L06": "要素抽取缺出处或空值",
        "L07": "桥缺失或为空话",
        "L08": "证据能力未判定或事由不合法",
        "L09": "请求权要件无任何证据指向",
        "L10": "要素取值冲突（转为候选争点）",
        "L11": "适用范围与映射对不上（漏映射／越界映射）",
        "L12": "要件级弃映射缺理由或指向闭集外",
    }
    sev_name = {"error": "结构", "gap": "缺口"}
    for code in sorted(names):
        rows = by_code.get(code, [])
        n = len(rows)
        sev = sev_name.get(rows[0]["severity"], "—") if rows else "—"
        flag = "通过" if n == 0 else "有漏"
        print(pad(code, 6) + pad(sev, 6) + pad(flag, 6) + "%s（%d 处）" % (names[code], n))

    for code in sorted(by_code):
        rows = by_code[code]
        if not rows:
            continue
        print("\n[%s·%s] %s" % (code, sev_name.get(rows[0]["severity"], "—"),
                                names[code]))
        for r in rows[:12]:
            print("    %-14s %s" % (r["where"], r["why"]))
            print("    %-14s → %s" % ("", r["fix"]))
        if len(rows) > 12:
            print("    ……另有 %d 处" % (len(rows) - 12))

    print("\n" + "=" * 88)
    print("要件支撑下限（程序算的，模型可上调也可下调，但必须写理由）")
    sc = res.get("scopes", {})
    act_info = res.get("activation") or {}
    on = [SCOPE_LABEL[k] for k, v in sc.items() if v and k != "always"]
    print("适用范围：%s" % ("、".join(on) if on
                            else "仅基础要件（无配偶、无保证人、无人主张撤销或加入债务）"))
    # 激活依据要逐条打出来。五个新 scope 的判据是启发式的，会漏；漏的方向是
    # "少算"，而少算不会让报告难看，所以不会自己跳出来——只能靠人对着卷宗核。
    # 把依据写在旁边，核的时候才有得对。
    for k, info in act_info.items():
        if k == "always" or not info.get("on"):
            continue
        if info.get("why"):
            print("    %-26s ← %s" % (SCOPE_LABEL.get(k, k), info["why"]))
    print("-" * 88)
    print(pad("要件", 6) + pad("性质", 10) + pad("举证", 24) + pad("下限", 14) +
          pad("反证", 6) + "依据")
    short_kind = {"claim": "请求权", "defense": "抗辩", "procedural": "诉讼"}
    n_app = 0
    for f in ELEMENT_IDS:
        r = res["floors"][f]
        if r.get("applicable"):
            n_app += 1
        print(pad(f, 6) + pad(short_kind[r["kind"]], 10) +
              pad(r["burden"], 24) + pad(r["floor"], 14) +
              pad(len(r["against"]) or "—", 6) + r["reason"][:40])
    print("-" * 88)
    print("本案适用 %d 项；另 %d 项不适用或无需举证，不计入分母"
          % (n_app, len(ELEMENT_IDS) - n_app))

    has_against = [(f, res["floors"][f]) for f in ELEMENT_IDS if res["floors"][f]["against"]]
    if has_against:
        print("\n存在相反证据的要件（不许直接下结论，必须正面处理）：")
        for f, r in has_against:
            print("   %s %s ← %s" % (f, r["name"],
                                     "、".join(a["evidence_id"] for a in r["against"])))
            for a in r["against"]:
                print("        %s（%s）%s" % (a["evidence_id"], a["grade"], a["reason"]))

    conf = res["conflicts"]
    print("\n要素冲突：%d 组" % len(conf))
    for c in conf[:6]:
        print("   %s %s（%s）→ %s ｜ 来源 %s"
              % (c["k_id"], c["k_name"], c["subject"], c["values"],
                 "、".join(str(s["evidence_id"]) for s in c["sources"])))
    if len(conf) > 6:
        print("   ……另有 %d 组" % (len(conf) - 6))

    n_err = res.get("counts", {}).get("error", len(issues))
    n_gap = res.get("counts", {}).get("gap", 0)
    n_val = len(conf)
    print("\n结构错误 %d 处（产物要返工）；案情缺口 %d 处（产物合格，案子缺证据）；"
          "候选争点 %d 组" % (n_err, n_gap, n_val))
    if n_val:
        print("候选争点不算失败——它是程序查出、要模型判性质的东西。")
    if n_gap:
        print("案情缺口不是校验失败——它是报告正文该写的东西，别拿去改产物。")
    return n_err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    l3 = json.loads(Path(args.l3).read_text(encoding="utf-8"))
    res = run(facts, l3)
    bad = render(res, facts)

    if args.json:
        Path(args.json).write_text(
            json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
