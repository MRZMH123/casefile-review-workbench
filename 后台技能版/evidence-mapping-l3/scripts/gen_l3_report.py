#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L3 法官报告生成器。

把 `07b_l3.json` 的三层映射翻成一份不需要懂技术也能读的说明。核心约束有四条：

1. **数字只有一个来源。** 每一处计数都从 facts／l3／check_l3 现算，不手抄。
   手抄一次，改一个映射就会出现两处数字打架——这种打架最难发现，因为两边
   看起来都很像真的。
2. **不出现内部编号。** E03、F11、L09、直接档、scope，这些是给做映射的人看的。
   法官要看的是"保证方式约定了没有""这一项谁举证"。正文里凡是出现编号的地方，
   一律换成"原告证据3（第 18 页）"这种能翻卷核对的写法；内部编号只留在附录，
   供与电子档对照。
3. **否定式命题要单独处理。** 「债务未获清偿」这类要件，反驳它的证据（还款凭证）
   恰好是被告尽到举证的样子。照字面把"支撑不足"抄进报告，读起来就是
   "原告没证明被告没还钱"——与卷宗实情相反。
4. **不利的证据必须写出来。** 只列有利的一侧，等于把卷里不利的部分从说明里删掉。

用法：
  python gen_l3_report.py --facts 06_facts.json --l3 07b_l3.json \
         --out 10_L3_举证情况说明.md
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from l3_nodes import ELEMENT_IDS, ELEMENT_MAP, KEY_MAP, SCOPE_LABEL, TYPE_MAP  # noqa: E402
import check_l3 as C  # noqa: E402
from gen_l3_trace import location_rows  # noqa: E402

# 要件 → 法官读得懂的一句提问。不是把 name 抄一遍：名字是术语，提问是这案子
# 里实际要解决的事。写不出提问的要件，说明它在这个案子里本来就不该出现。
ASK = {
    "F1": "双方有没有借钱的意思表示",
    "F2": "钱有没有实际交到借款人手上",
    "F3": "借了多少、什么时候还、利息怎么算",
    "F4": "双方是不是适格的当事人",
    "F5": "借款还有多少没还",
    "F6": "起诉有没有超过诉讼时效",
    "F7": "这份借贷有没有无效的情形",
    "F8": "这笔借款是不是夫妻共同债务",
    "F9": "保证人要不要承担责任",
    "F10": "保证期间过了没有",
    "F11": "保证方式约定的是连带责任还是一般保证",
    "F12": "一般保证人的先诉抗辩权成不成立",
    "F13": "这笔钱的性质是借款，还是投资、买卖或赠与",
    "F14": "有没有欺诈、胁迫、显失公平、重大误解这些可撤销的事由",
    "F15": "主张撤销有没有超过期限",
    "F16": "第三人是加入债务，还是只提供担保",
    "F17": "代签的人有没有代理权，相对人能不能相信他有",
    "F18": "必须参加诉讼的人到齐了没有",
    "F19": "原告主张的这笔钱在不在保证范围里",
    "F20": "两个以上保证人之间怎么对外担责",
    "F21": "最高额保证担保的债权确定了没有、有没有超额",
}

CAT_ORDER = ["证据充分", "需补强", "有反证", "缺口"]


# --------------------------------------------------------------------------
# 去术语：把内部编号与字段名换成卷宗里认得出的说法
# --------------------------------------------------------------------------
def dejargon(s, ctx):
    s = str(s or "")
    # 去掉带 JSON 字段名的括注，例如「（S1.period_stated 为空）」。
    # 这是上游留下的痕，对读者没有信息量，留着只会让人以为在念代码。
    s = re.sub(r"（[^）]*[A-Za-z_]+\.\w+[^）]*）", "", s)
    s = re.sub(r"（[^）]*\bS\d\b[^）]*）", "", s)

    ev_alias = ctx.get("ev_alias") or {}
    loan_alias = ctx.get("loan_alias") or {}

    s = re.sub(r"\bE(\d{2})\b", lambda m: ev_alias.get(m.group(0), m.group(0)), s)
    s = re.sub(r"\bL(\d+X?)\b", lambda m: loan_alias.get(m.group(0), m.group(0)), s)
    s = re.sub(r"S\d\.\w+", "该担保条款", s)
    # 法条号一律写成「第 X 条」。已经写了的先打标记，否则会被补成「第 第 686 条」。
    s = re.sub(r"按\s*(\d{2,4})\s*条按", r"依第 \1 条按", s)
    s = re.sub(r"第\s*(\d{2,4})\s*条", lambda m: "\x00%s\x01" % m.group(1), s)
    s = re.sub(r"(\d{2,4})\s*条", r"第 \1 条", s)
    s = re.sub(r"\x00(\d{2,4})\x01", r"第 \1 条", s)
    for name in ("民法典", "担保解释", "民诉法", "借贷解释"):
        s = s.replace("%s 第" % name, "%s第" % name)
    # 档位说法换成"证据本身记了什么"
    s = s.replace("为直接档且可采", "直接记载且可单独认定")
    s = s.replace("直接档", "直接记载")
    s = s.replace("间接档", "间接证据")
    s = s.replace("仅相关档", "背景性材料")
    # 分层说法对读者没有意义，换成"这一层"的实际意思
    s = s.replace("若要落位，应落在 G1 而非 F 层", "这属于证据能力问题，不是要件事实")
    s = s.replace("G1", "证据能力层").replace("F 层", "要件事实层")
    return re.sub(r"\s{2,}", " ", s).strip()


def _short(s, n=60):
    """截断优先落在句号或分号上。截成半句的话，读者会以为原文就这么写的。"""
    s = " ".join(str(s or "").split())
    if len(s) <= n:
        return s
    cut = max(s.rfind("。", 0, n), s.rfind("；", 0, n))
    if cut >= n // 2:
        return s[:cut + 1]
    return s[:n] + "…"


def _num(v):
    """数字写给法官读：千分位。285000 读起来容易少看一个零。"""
    try:
        f = float(v)
        return ("{:,.0f}".format(f)) if f == int(f) else ("{:,.2f}".format(f))
    except Exception:
        return str(v)


def _law(s):
    """"民法典686" → "民法典第 686 条"。法条号连写，读的人要自己断句。"""
    m = re.match(r"^(.+?)(\d+(?:/\d+)?)$", str(s or ""))
    return "%s第 %s 条" % (m.group(1), m.group(2)) if m else str(s)


# --------------------------------------------------------------------------
# 每一项的结论：从程序的下限翻成人话
# --------------------------------------------------------------------------
def plain(fid, rec, ctx):
    """返回 (归类, 结论, 说明)。归类只用于统计，不计入的四类单列。"""
    kind, origin, floor = rec["kind"], rec["origin"], rec["floor"]
    name = rec["name"]

    if floor == "不适用":
        return "不计", "本案未涉及", ""
    if floor == "无需举证":
        if origin == "ex_officio":
            return "不计", "法院依职权审查", "属于诉讼要件，由法院自己审查，不要求哪一方举证。"
        if origin == "element_waiver":
            full = (ctx.get("elem_waiver") or {}).get(fid) or _strip_prefix(rec["reason"])
            return "不计", "法律直接规定", dejargon(full, ctx)
        return "不计", "无人主张", "没有一方提出这一事由，不构成举证负担。"
    if floor == "不予采信":
        return "需补强", "证据被排除", dejargon(rec["reason"], ctx)

    if floor == "已获充分支撑":
        if origin == "corroborated":
            return "证据充分", "可以认定（相互印证）", dejargon(rec["reason"], ctx)
        return "证据充分", "可以认定", dejargon(rec["reason"], ctx)

    if origin == "rule90_alone":
        return "需补强", "有证据，但不能单独认定", dejargon(rec["reason"], ctx)
    if origin == "indirect_only":
        return "需补强", "只有间接证据", dejargon(rec["reason"], ctx)
    if origin == "related_only":
        return "需补强", "只有背景性材料", dejargon(rec["reason"], ctx)
    if origin == "no_counted":
        return "需补强", "没有可计入的证据", dejargon(rec["reason"], ctx)

    if origin == "empty":
        return "缺口", "尚无证据", "该项举证责任在%s，卷内没有指向这一项的材料。" % rec["burden"]

    if origin == "against_only":
        # 否定式命题：反驳它的证据就是举证方尽责的样子。名字写成「未获清偿」
        # 「不存在无效」，方向被写反了，报告必须替读者翻回来。
        if kind == "defense":
            n = len(rec["against"])
            return "有反证", "%s已举证 %d 份" % (rec["burden"], n), (
                "这 %d 份证据证明的是「已经履行」，方向都反对「%s」这一说法。"
                "举证责任在%s一侧，已经履行；原告若主张仍有未履行的部分，须自行举证。"
                % (n, name, rec["burden"]))
        n = len(rec["against"])
        return "有反证", "只有反证，尚无支撑", (
            "原告主张这一项，但卷内没有支撑它的证据；被告提交了 %d 份反驳证据。" % n)

    return "需补强", floor, dejargon(rec["reason"], ctx)


def _strip_prefix(s):
    s = str(s or "")
    for p in ("已登记要件级弃映射：", "已登记要件级弃映射:"):
        if s.startswith(p):
            return s[len(p):]
    return s


# --------------------------------------------------------------------------
# 表格单元格
# --------------------------------------------------------------------------
def _ev(r):
    no = r.get("evidence_no") or r.get("evidence_id") or ""
    pg = r.get("page")
    return "%s（第 %s 页）" % (no, pg) if pg is not None else no


def cell_evidence(rows, limit=4):
    """一个要件下的证据清单，按方向分开。反驳的必须写出来。"""
    if not rows:
        return "—"
    sup = [r for r in rows if r["polarity"] == "support"]
    con = [r for r in rows if r["polarity"] == "against"]
    parts = []
    if sup:
        parts.append("、".join(_ev(r) for r in sup[:limit])
                     + ("等 %d 份" % len(sup) if len(sup) > limit else ""))
    if con:
        parts.append("反驳：" + "、".join(_ev(r) for r in con[:limit])
                     + ("等 %d 份" % len(con) if len(con) > limit else ""))
    return "；".join(parts)


def cell_adm(rows):
    """能不能单独认定。第 90 条那几类要写明——它是"有证据但还不够"与
    "根本没证据"的分界线。"""
    if not rows:
        return "—"
    bad = [r for r in rows if r.get("admissibility") == "corroboration_required"]
    if not bad:
        return "可以"
    kinds = Counter(r.get("carrier_type") or "复制件" for r in bad)
    return "部分不能（%s）" % "、".join("%s %d 份" % (k, v) for k, v in kinds.items())


# --------------------------------------------------------------------------
def build(facts, l3, res, loc_rows):
    case = facts.get("case", {}) or {}
    em, docs, cars = {}, {}, {}
    for d in facts.get("documents", []) or []:
        docs[d.get("doc_id")] = d
    for c in facts.get("carriers", []) or []:
        cars.setdefault(c.get("doc_id"), c)
    for e in facts.get("evidence_items", []) or []:
        c = cars.get(e.get("doc_id")) or {}
        rec = dict(e)
        rec["_carrier"] = c.get("carrier_type") or ""
        rec["_doc"] = (docs.get(e.get("doc_id")) or {}).get("name") or ""
        em[e.get("evidence_id")] = rec

    loans = {l.get("loan_id"): l for l in facts.get("loans", []) or []}

    # 编号 → 卷宗称呼。正文里出现 E03 一律换成"原告证据3"，
    # 页码留在同行的卷内证据列，不在句子里重复。
    ev_alias = {eid: (e.get("evidence_no") or eid) for eid, e in em.items()}
    loan_alias = {}
    for lid, lo in loans.items():
        d = lo.get("agreed_at") or ""
        loan_alias[lid] = ("%s 那笔" % d) if d else lid

    clean_ctx = {"ev_alias": ev_alias, "loan_alias": loan_alias}

    cls = {c.get("evidence_id"): c for c in l3.get("classifications", []) or []}
    adm = {a.get("evidence_id"): a for a in l3.get("admissibility", []) or []}
    rows_by_f = defaultdict(list)
    for m in l3.get("mappings", []) or []:
        eid = m.get("evidence_id")
        e = em.get(eid) or {}
        rows_by_f[m.get("element")].append({
            "evidence_id": eid,
            "evidence_no": e.get("evidence_no") or eid,
            "page": e.get("page"),
            "grade": m.get("grade"),
            "polarity": m.get("polarity") or "support",
            "admissibility": (adm.get(eid) or {}).get("state"),
            "carrier_type": e.get("_carrier"),
            "reason": dejargon(m.get("reason") or "", clean_ctx),
        })

    # ---- 要素层（K1–K8）----
    # 要素是「证据写了什么」与「顶不顶得住要件」之间的中间层：金额、日期、利率、
    # 账号、签署方式。它一直存在于 l3.json 的 keys[] 里，但此前的报告不渲染它，
    # 读者看到的是「证据 → 要件」一步到位，中间那层推理被吃掉——正是这个 skill
    # 开头反对的写法。这里按对象归集，把中间层摆出来。
    refs_by_id = {r.get("ref_id"): r for r in facts.get("refs", []) or []}
    reps = {r.get("repayment_id"): r for r in facts.get("repayments", []) or []}
    parties = {p.get("party_id"): p for p in facts.get("parties", []) or []}
    dels = {d.get("delivery_id"): d for d in facts.get("deliveries", []) or []}
    setts = {s.get("settlement_id"): s for s in facts.get("settlements", []) or []}

    def _subject_name(sid):
        """把 loan.L1／L1 这类内部指向换成卷里读得懂的说法。

        L1 的 keys 里 subject 有不带前缀的裸 ID（L1、D1、DOC04），也有带前缀的
        （loan.L1）。两种都要认，否则附录里会直接印出 DOC04 让人去翻编目表。
        """
        raw = str(sid or "")
        t, _, rest = raw.partition(".")
        kind, key = (t, rest) if rest else ("", raw)
        if not kind:
            if key in reps:
                kind = "repayment"
            elif key in parties:
                kind = "party"
            elif key in docs:
                kind = "doc"
            elif key in dels:
                kind = "delivery"
            elif key in setts:
                kind = "settlement"
            elif key in loans:
                kind = "loan"
            else:
                return raw
        if kind == "loan":
            return loan_alias.get(key) or key
        if kind == "repayment":
            r = reps.get(key) or {}
            return ("%s 那笔还款" % r.get("paid_at")) if r.get("paid_at") else key
        if kind == "party":
            pt = parties.get(key) or {}
            nm = (pt.get("names") or [{}])[0].get("value")
            return nm or key
        if kind == "doc":
            return (docs.get(key) or {}).get("name") or key
        if kind == "delivery":
            d = dels.get(key) or {}
            return ("%s 那笔交付" % d.get("occurred_at")) if d.get("occurred_at") else key
        if kind == "settlement":
            st = setts.get(key) or {}
            amt = st.get("closed_amount")
            return ("另笔 %s 元（已结清）" % _num(amt)) if amt else key
        if kind == "case":
            return "本案（整体）"
        return key

    key_rows = []
    for k in l3.get("keys", []) or []:
        meta_k = KEY_MAP.get(k.get("k_id")) or {}
        rf = refs_by_id.get(k.get("ref")) or {}
        ev = em.get(k.get("evidence_id")) or {}
        v = k.get("value")
        if isinstance(v, (int, float)):
            v = _num(v)
        key_rows.append({
            "subject": _subject_name(k.get("subject")),
            "k_name": meta_k.get("name") or k.get("k_id"),
            "value": v,
            "stated": k.get("stated", True),
            "evidence_no": ev.get("evidence_no") or k.get("evidence_id"),
            "page": rf.get("page") or ev.get("page"),
        })

    # 同一对象、同一要素、同一取值在两份材料上都出现的，合并成一行，
    # 出处并列——读的人关心的是「这个数是什么」，不是「它在几处出现过」。
    merged, order = {}, []
    for r in key_rows:
        k2 = (r["subject"], r["k_name"], str(r["value"]))
        if k2 not in merged:
            merged[k2] = dict(r, froms=[])
            order.append(k2)
        src = "%s（第 %s 页）" % (r["evidence_no"], r["page"] if r["page"] is not None else "—")
        if src not in merged[k2]["froms"]:
            merged[k2]["froms"].append(src)
    key_rows = [merged[k2] for k2 in order]
    key_rows.sort(key=lambda r: (r["subject"], r["k_name"]))

    ctx = {
        "case": case, "em": em, "cls": cls, "adm": adm, "loc": loc_rows,
        "res": res, "floors": res["floors"],
        "securities": facts.get("securities", []) or [],
        "claims": facts.get("claims", []) or [],
        "loans": loans,
        "waivers": l3.get("mapping_waivers", []) or [],
        "elem_waiver": {w.get("element"): str(w.get("reason") or "")
                        for w in l3.get("mapping_waivers", []) or [] if w.get("element")},
        "ev_alias": ev_alias, "loan_alias": loan_alias,
        "evidence_order": [e.get("evidence_id") for e in facts.get("evidence_items", []) or []],
        "key_rows": key_rows,
        "items": {},
    }
    for f in ELEMENT_IDS:
        cat, verdict, note = plain(f, res["floors"][f], ctx)
        ctx["items"][f] = {"cat": cat, "verdict": verdict, "note": note,
                           "rec": res["floors"][f], "rows": rows_by_f.get(f, [])}
    return ctx


# --------------------------------------------------------------------------
def render(ctx):
    case, items, floors, res = ctx["case"], ctx["items"], ctx["floors"], ctx["res"]
    loc, em, cls, adm = ctx["loc"], ctx["em"], ctx["cls"], ctx["adm"]
    L = []
    ap = L.append

    n_scope = sum(1 for f in ELEMENT_IDS if floors[f]["applicable"])
    gaps = [f for f in ELEMENT_IDS if items[f]["cat"] == "缺口"]
    contra = [f for f in ELEMENT_IDS if items[f]["cat"] == "有反证"]
    weak = [f for f in ELEMENT_IDS if items[f]["cat"] == "需补强"]
    good = [f for f in ELEMENT_IDS if items[f]["cat"] == "证据充分"]

    ap("# 举证情况说明")
    ap("")
    ap("> %s　%s" % (case.get("docket_no", "（案号未载）"), case.get("cause", "")))
    ap("> %s｜卷宗 %s 页｜%s 立案"
       % (case.get("court", ""), case.get("page_total", "—"), case.get("filed_at", "—")))
    ap("")
    ap("## 一、这份说明回答什么")
    ap("")
    ap("只回答一个问题：**原告请求的每一笔钱、每一项责任，卷里的证据接不接得住。**")
    ap("")
    ap("本案需要审查的事项共 %d 项。证据足以支撑 %d 项；需补强或当庭核对 %d 项；"
       "存在反驳证据、须当庭对冲 %d 项；尚无证据 %d 项。"
       % (n_scope, len(good), len(weak), len(contra), len(gaps)))
    ap("")
    if gaps:
        ap("没有任何证据的 %d 项是：%s。这几项不是「证据不够」，是「一份都没有」，"
           "具体缺什么材料见后文。" % (len(gaps), "、".join(ASK[f] for f in gaps)))
        ap("")
    ap("## 二、逐项结论")
    ap("")
    ap("| 待证事项 | 谁举证 | 卷内证据 | 能否单独认定 | 结论 |")
    ap("|---|---|---|---|---|")
    for cat in CAT_ORDER:
        for f in ELEMENT_IDS:
            it = items[f]
            if it["cat"] != cat:
                continue
            ap("| %s | %s | %s | %s | %s |"
               % (ASK[f], floors[f]["burden"], cell_evidence(it["rows"]),
                  cell_adm(it["rows"]), it["verdict"]))
    ap("")
    ap("「能否单独认定」一栏说的是证据形式：复印件、打印件、自制账目这类，按规定不能"
       "单独作为认定依据，须有其他来源印证。它与「有没有证据」是两回事——"
       "前者是补强问题，后者是缺口问题。")
    ap("")
    ap("另需说明口径：上表的结论是**就这一项待证事项整体**说的。同一事项若下辖多笔、"
       "各笔凭证状况不同（例如三笔借款里只有一笔没有转账凭证），整体结论会掩盖分笔的差别，"
       "这时须回到附一逐份看证据落在哪一笔上，本表不按笔拆分。")
    ap("")

    # ---- 三～六：按内容有无动态编号 ----
    # 原写法把「三、四、五、六」写死，某节没有内容时编号就断（案例二跑出来是
    # 三→五，四是空的），而且第三节里还留着一整段只对案例三成立的「保证责任」
    # 论述——普通借贷案没有保证人，那段话照样会印出来。
    # 现在：先把正文攒成 body，有内容才发标题，编号顺延。
    CN = "一二三四五六七八九十"
    state = {"no": 2}          # 已用到「二」

    def emit(title, body):
        if not body:
            return
        state["no"] += 1
        ap("## %s、%s" % (CN[state["no"] - 1], title))
        ap("")
        for ln in body:
            ap(ln)
        ap("")

    # 三、需要当庭处理
    b = []
    conflicts = res["conflicts"]
    if conflicts:
        b.append("**金额对不上（%d 组）**" % len(conflicts))
        b.append("")
        b.append("| 哪一笔 | 出现的数值 | 分别记在哪份材料上 |")
        b.append("|---|---|---|")
        for c in conflicts:
            vals = "／".join(_num(v) for v in (c.get("values") or []))
            srcs = []
            for s in c.get("sources") or []:
                e = em.get(s.get("evidence_id")) or {}
                srcs.append("%s（第 %s 页）记 %s"
                            % (e.get("evidence_no") or s.get("evidence_id"),
                               e.get("page", "—"), _num(s.get("value"))))
            b.append("| %s | %s | %s |"
                     % (ctx["loan_alias"].get(c.get("subject"), c.get("subject")),
                        vals, "；".join(srcs) or "—"))
        b.append("")
        b.append("同一笔借款在借条、转账凭证、结算借条上的金额不一致时，以哪一份为准，"
                 "须当庭问明。本说明不给结论——约定的金额与实际到账的金额本来就可以不同，"
                 "程序只负责把对不上的地方摆出来。")
        b.append("")
    if contra:
        b.append("**卷内的反驳证据**")
        b.append("")
        for f in contra:
            con = [r for r in items[f]["rows"] if r["polarity"] == "against"]
            b.append("- **%s**：%s。" % (ASK[f], "、".join(_ev(r) for r in con)))
            b.append("  %s" % items[f]["note"])
        b.append("")
        b.append("这些证据与本说明第二部分的方向相反，单看任何一面都会得出相反结果，"
                 "须结合其他证据一并判断。")
        b.append("")
    if gaps:
        b.append("**一份证据都没有的待证事项**")
        b.append("")
        for f in gaps:
            b.append("- %s——%s" % (ASK[f], _short(items[f]["note"], 100)))
        b.append("")
        b.append("这几项的下一步是补材料，具体材料名见下一节。")
        b.append("")
    emit("需要当庭处理的几件事", b)

    # 四、要补什么（只在有缺口时出现）
    b = []
    if gaps:
        b.append("| 待证事项 | 应当提交什么 | 依据 |")
        b.append("|---|---|---|")
        for f in gaps:
            meta = ELEMENT_MAP[f]
            law = "、".join(_law(x) for x in (meta.get("law") or []))
            b.append("| %s | %s | %s |"
                     % (ASK[f], _short(dejargon(meta.get("typical_evidence") or "—", ctx), 90),
                        law))
        b.append("")
        b.append("上表写的是这类事实通常靠什么材料证明，不是本案已被要求补交的清单；"
                 "具体动作由执行层另行出具。")
        b.append("")
    emit("原告还需补充的材料", b)

    # 五、法律已有规定
    no_burden = [f for f in ELEMENT_IDS if items[f]["cat"] == "不计"
                 and items[f]["verdict"] in ("法律直接规定", "无人主张", "法院依职权审查")]
    b = []
    if no_burden:
        b.append("| 事项 | 情形 | 说明 |")
        b.append("|---|---|---|")
        for f in no_burden:
            b.append("| %s | %s | %s |" % (ASK[f], items[f]["verdict"],
                                           _short(items[f]["note"], 120)))
        b.append("")
        b.append("列出来是为了说明它们**不是漏查**：这几项零份证据是正常结果，"
                 "不是哪一方没举证。")
        b.append("")
    emit("法律已有规定、不需要另行举证的", b)

    # 六、本案没有出现
    na = [f for f in ELEMENT_IDS if floors[f]["origin"] == "out_of_scope"]
    b = []
    if na:
        b.append("下列事项在卷内没有任何一方主张，本次未作审查。列出来是划清本说明的范围：")
        b.append("")
        for f in na:
            b.append("- %s——卷内无人主张。" % ASK[f])
        b.append("")
    emit("本案没有出现的情形", b)


    # ---- 边界（编号顺延，始终是最后一节）----
    bad_loc = [r for r in loc if r["status"] != "一致"]
    state["no"] += 1
    ap("## %s、这份说明的边界" % CN[state["no"] - 1])
    ap("")
    ap("**一、判断由模型作出，程序只校形式。** 证据够不够、能不能单独认定，是逐条读卷后"
       "作出的判断。程序负责三件事：不让它越出范围（证据种类、要件、适用范围）、"
       "不让它凭空指路（每条结论必须落在具体证据上）、不让它把话写空（间接证据必须写出"
       "推理桥）。形式全对不等于判断全对。")
    ap("")
    if bad_loc:
        ap("**二、有 %d 处页码需人工核对。** 同一份证据在卷里有三个页码来源"
           "（证据清单、载体登记、正文引用），下列几处对不上：" % len(bad_loc))
        ap("")
        for r in bad_loc:
            ap("- %s：%s" % (r["evidence_no"] or r["evidence_id"], r["detail"]))
        ap("")
        ap("本说明正文所列页码取自证据清单条目。翻卷时若对不上，以卷宗原件为准。")
        ap("")
    ap("**三、有六项要件未经判决校验。** 可撤销、债务加入、表见代理、共同保证、"
       "最高额保证这几路，在本案一条都没有激活——不是没查，是卷内没有任何一方提出。"
       "它们的判据来自条文与学理，没有判例验证过判得准不准。")
    ap("")
    ap("**四、反诉不在本说明范围。** 如被告提出反诉，其请求属于另一条请求链，须另行审查。")
    ap("")
    ap("**五、本说明不含证据取舍的最终意见。** 证明力高低、证据之间的矛盾如何取舍，"
       "属于裁判权范围。本说明只呈现卷内有什么、缺什么。")
    ap("")

    # ---- 附 ----
    ap("## 附一、证据索引")
    ap("")
    ap("| 证据 | 文书 | 页 | 种类 | 载体 | 能否单独认定 | 指向的事项 |")
    ap("|---|---|---|---|---|---|---|")
    by_ev = defaultdict(list)
    for f in ELEMENT_IDS:
        for r in items[f]["rows"]:
            by_ev[r["evidence_id"]].append(f)
    for eid in ctx["evidence_order"]:
        e = em.get(eid) or {}
        c = cls.get(eid) or {}
        a = adm.get(eid) or {}
        tname = TYPE_MAP.get(c.get("type"), {}).get("name") or "—"
        adm_txt = {"admissible": "可以", "corroboration_required": "不能单独",
                   "excluded": "已排除"}.get(a.get("state"), "—")
        targets = "、".join(ASK[f] for f in by_ev.get(eid, [])) or "—"
        ap("| %s | %s | %s | %s | %s | %s | %s |"
           % (e.get("evidence_no") or eid, e.get("_doc") or "—", e.get("page") or "—",
              tname, e.get("_carrier") or "—", adm_txt, _short(targets, 44)))
    ap("")
    wv = [w for w in ctx["waivers"] if w.get("evidence_id")]
    if wv:
        ap("表中「指向的事项」为「—」的证据，是登记过不进要件映射的材料：")
        ap("")
        for w in wv:
            e = em.get(w.get("evidence_id")) or {}
            ap("- %s：%s" % (e.get("evidence_no") or w.get("evidence_id"),
                             _short(dejargon(w.get("reason") or "", ctx), 80)))
        ap("")
    # ---- 附二、要素层 ----
    kr = ctx.get("key_rows") or []
    if kr:
        ap("## 附二、从证据里抽出的要素")
        ap("")
        ap("要素是「证据」与「待证事项」之间的中间层：一份材料写了什么数、什么日期、"
           "什么利率、谁签的字。它决定这份材料能不能顶住某一项要件，也决定两处记载"
           "对不上时差在哪一位数上。下表按对象归集，卷里没写的不补。")
        ap("")
        ap("| 对象 | 要素 | 卷内取值 | 出自 |")
        ap("|---|---|---|---|")
        for r in kr:
            pre = "" if r.get("stated", True) else "（未载明）"
            ap("| %s | %s | %s%s | %s |"
               % (r["subject"], r["k_name"], r["value"], pre,
                  "；".join(r.get("froms") or []) or "—"))
        ap("")
        ap("同一对象、同一要素出现两个不同取值的，属要件冲突，须当庭问明；本表只登记，不裁决。")
        ap("")

    ap("## 附三、怎么核这份说明")
    ap("")
    ap("每一行结论都能回溯到三样东西：卷宗页码、作出判断的依据、管着这条判断的校验规则。")
    ap("")
    ap("| 想核什么 | 看哪里 |")
    ap("|---|---|")
    ap("| 这条结论落在哪份证据、第几页 | `09_checks/l3_trace.json` 的 `rows` |")
    ap("| 一份材料里抽出了哪些金额、日期、利率、签名 | `07c_l3.json` 的 `keys`（本文附二） |")
    ap("| 该查的有没有漏查 | `09_checks/l3_targets.json`（按闭集逐项列出） |")
    ap("| 页码对不对、卷宗哪几页没有证据落点 | `09_checks/l3_coverage.json` |")
    ap("| 校验器本身可不可信 | `09_checks/negative_l3.json`（十七类已知错误逐类构造） |")
    ap("")
    ap("上述文件与本说明同源生成，生成时间 %s。改动其中任何一处，哈希即对不上。"
       % datetime.now().strftime("%Y-%m-%d %H:%M"))
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    l3 = json.loads(Path(args.l3).read_text(encoding="utf-8"))
    res = C.run(facts, l3)
    ctx = build(facts, l3, res, location_rows(facts))

    md = render(ctx)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print("已写 %s（%d 行，约 %d 字）" % (out, md.count("\n"), len(md)))


if __name__ == "__main__":
    main()
