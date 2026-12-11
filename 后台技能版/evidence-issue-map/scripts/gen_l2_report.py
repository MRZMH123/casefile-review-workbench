# -*- coding: utf-8 -*-
"""L2 争议焦点说明。

四条硬要求：

  1. 不出现内部编号。命题号、候选号、要件号一律换成卷宗称呼与中文名，
     编号只留在附录，供与电子档对照。
  2. 数字只有一个来源。所有计数从 l2 产物现算，不手抄。
  3. 双方说法都要写。只写一方，等于把卷里另一半删掉。
  4. 边界写在报告里，含与证据说明口径不一致之处，写明是哪一处。

本报告不判输赢，只回答"哪些事有争、争在哪、该由谁来解决"。
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from l2_nodes import (  # noqa: E402
    ADM_NONE, ADMISSIONS, AUTH_STATUSES, FAILURE_MODES, ISSUE_KINDS,
    LEG_GROUNDS, LEG_STATUSES, PATHS, PREDICATE_MAP,
    PRESUMPTION_LEGAL, PRESUMPTIONS, PROCEDURAL_STATUS, PROCEDURAL_TYPES,
    REL_STATUSES, SLOTS,
    STATUS_OPEN, VERDICT_PARTIAL, VERDICT_REAL, VERDICT_SAME_SOURCE,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_l2  # noqa: E402

KIND_HUMAN = {
    "fact": "事实之争",
    "authenticity": "材料真实性之争",
    "legality": "证据合法性之争",
    "relevance": "证据关联性之争",
    "characterization": "性质认定之争",
    "interpretation": "解释之争",
    "legal_application": "法律适用之争",
}
PATH_HUMAN = {
    "evidence": "由负举证责任的一方举证",
    "expert": "需鉴定",
    "interpretation": "依解释规则认定",
    "court": "由法院依职权认定",
}
# 给法官读的失败后果，不用「失败语义」这类内部叫法
FAIL_HUMAN = {
    "strengthen": "可以补证",
    "unclear": "补不上，按举证责任承担不利后果",
    "na": "不靠举证解决",
}
NUM = "一二三四五六七八九十"


def party_label(facts, pid):
    """将内部主体编号显示为原文中的角色名或标签。

    注意「反诉原告」同时是「本诉被告」，角色判定按本诉身份走，
    否则会把被告写成原告。
    """
    if not pid:
        return "未写"
    if pid == "court":
        return "法院依职权"
    for p in facts.get("parties", []) or []:
        if p.get("party_id") != pid:
            continue
        roles = [str(r) for r in p.get("procedural_roles") or []]
        role = ""
        if any("本诉原告" in r for r in roles):
            role = "原告"
        elif any("本诉被告" in r for r in roles):
            role = "被告"
        elif any("原告" in r for r in roles):
            role = "原告"
        elif any("被告" in r for r in roles):
            role = "被告"
        names = [n.get("value") for n in p.get("names", []) or []]
        name = next((n for n in names if n and len(n) >= 2 and "某" not in n), "")
        return (role + name) or pid
    return pid


def cn_num(n):
    if n <= 10:
        return NUM[n - 1]
    if n < 20:
        return "十" + NUM[n - 11]
    if n % 10 == 0:
        return NUM[n // 10 - 1] + "十"
    return NUM[n // 10 - 1] + "十" + NUM[n % 10 - 1]


def money(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if x == int(x):
        x = int(x)
    if abs(x) >= 10000:
        s = ("%.2f" % (x / 10000.0)).rstrip("0").rstrip(".")
        return "%s 万元" % s
    return "%s 元" % x


def fmt_value(pred, v):
    p = PREDICATE_MAP.get(pred) or {}
    vt = p.get("value_type")
    if vt == "amount":
        if isinstance(v, (int, float)) and v == 0:
            return "未收到（否认）"
        return money(v)
    if vt == "bool":
        return "是" if v is True else "否"
    return str(v)


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def subject_label(facts, s):
    """把 loan.L2X 换成卷宗里认得出的说法：金额加成立日。"""
    if not s:
        return ""
    t, _, i = str(s).partition(".")
    if t == "loan":
        for x in facts.get("loans", []) or []:
            if x.get("loan_id") == i:
                amt = x.get("agreed_amount")
                return "%s借款（%s）" % (money(amt), x.get("agreed_at") or "日期未载")
    if t == "doc":
        for x in facts.get("documents", []) or []:
            if x.get("doc_id") == i:
                return x.get("name") or x.get("doc_type") or ""
    return ""


def build_ctx(facts):
    docs = {d.get("doc_id"): d for d in facts.get("documents", []) or []}
    ev = {}
    for e in facts.get("evidence_items", []) or []:
        ev.setdefault(e.get("doc_id"), e)
    refs = {}
    for r in facts.get("refs", []) or []:
        rid = r.get("ref_id")
        if not rid:
            continue
        item = ev.get(r.get("doc_id")) or {}
        refs[rid] = {
            "page": r.get("page"),
            "quote": (r.get("quote") or "").strip(),
            "doc": docs.get(r.get("doc_id")) or {},
            "evidence_no": item.get("evidence_no"),
            "evidence_id": item.get("evidence_id"),
        }
    return refs


def cite(refs, rid):
    r = refs.get(rid) or {}
    if not r:
        return "出处待核"
    d = r.get("doc") or {}
    name = r.get("evidence_no") or d.get("name") or d.get("doc_type") or "卷内材料"
    page = r.get("page")
    return "%s，第 %s 页" % (name, page) if page else name


def dejargon(text, fname):
    """把内部编号换成人话。宁可多删，不许漏。"""
    import re
    text = re.sub(r"\bF\d{1,2}\b", lambda m: fname.get(m.group(0), "对应待证事实"), text)
    text = re.sub(r"\b(P|CMP|I)\d{2,3}\b", "", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def render(facts, l2, l2res, l3res):
    props = {p["prop_id"]: p for p in l2.get("propositions") or []}
    issues = [i for i in l2.get("issues") or [] if i.get("status") == STATUS_OPEN]
    refs = build_ctx(facts)
    fname = {}
    if l3res:
        for f, row in (l3res.get("floors") or {}).items():
            fname[f] = row.get("name") or f

    cmps = l2res.get("comparisons") or []
    cmap = {c["cmp_id"]: c for c in cmps}
    vmap = {}
    for v in l2.get("verdicts") or []:
        vmap[v.get("cmp_id")] = v

    L = []
    A = L.append
    A("# 争议焦点图谱说明")
    A("")
    A("本说明整理本案的争议焦点：哪些事实双方说法不同、差在哪里、应当由谁、"
      "以什么方式解决。不含胜负判断，也不含证明力评价。")
    A("")

    # ---------------- 一、总览 ----------------
    A("## 一、争点总览")
    A("")
    A("本案由卷内双方陈述比对得出 %d 个争点。其中材料真实性 %d 个、事实之争 %d 个、"
      "性质认定 %d 个、解释之争 %d 个、法律适用 %d 个。"
      % (len(issues),
         sum(1 for i in issues if i.get("kind") == "authenticity"),
         sum(1 for i in issues if i.get("kind") == "fact"),
         sum(1 for i in issues if i.get("kind") == "characterization"),
         sum(1 for i in issues if i.get("kind") == "interpretation"),
         sum(1 for i in issues if i.get("kind") == "legal_application")))
    A("")
    A("表里多出两列：**谁举证**与**举不到会怎样**。这两列不是分析意见，"
      "是争点本身带的信息——同一个待证事实，换个主张方，后果就落在不同的人身上。"
      "最后一列写明这个争点最后影响判决的哪一项，便于对表。")
    A("")
    A("| 序号 | 争点 | 类型 | 谁举证 | 举不到会怎样 | 影响哪一项 |")
    A("|---|---|---|---|---|---|")
    for n, it in enumerate(issues, 1):
        slots = [it.get("conclusion_slot")] + list(it.get("conclusion_slot_extra") or [])
        A("| %s | %s | %s | %s | %s | %s |"
          % (cn_num(n), dejargon(it.get("title", ""), fname),
             KIND_HUMAN.get(it.get("kind"), ""),
             party_label(facts, it.get("burden_on")),
             FAIL_HUMAN.get(it.get("failure_mode"), "未写"),
             "、".join(SLOTS.get(s, "") for s in slots if s)))
    A("")

    # ---------------- 二、图谱：争点挂在哪些待证事实下 ----------------
    A("## 二、争点与待证事实的对应")
    A("")
    A("按待证事实分组。同一项事实下挂几个争点，说明这一项要分几步才能查清；"
      "只有一项事实没有争点，说明它在本案不需要再争。")
    A("")
    A("```")
    by_f = defaultdict(list)
    for n, it in enumerate(issues, 1):
        by_f[it.get("element")].append((n, it))
    for f, lst in by_f.items():
        A(fname.get(f, "未对应到具体待证事实"))
        for k, (n, it) in enumerate(lst):
            branch = "└─" if k == len(lst) - 1 else "├─"
            A("%s 争点%s　%s" % (branch, cn_num(n), dejargon(it.get("title", ""), fname)))
        A("")
    A("```")
    A("")

    # ---------------- 三、无争议的部分 ----------------
    A("## 三、双方没有争议的部分")
    A("")
    A("以下事实双方说法一致，不再需要举证，不计入争点数量。")
    A("")
    agreed = [c for c in cmps if c["result"] == "identical"]
    partial = [c for c in cmps if c["result"] == "partial"]
    if agreed:
        for c in agreed:
            p = PREDICATE_MAP.get(c["predicate"]) or {}
            lab = subject_label(facts, c["subject"])
            A("- **%s%s**：双方均为 %s。原告方见%s；被告方见%s。"
              % (lab + "的" if lab else "", p.get("name"),
                 fmt_value(c["predicate"], c["a"]["value"]),
                 cite(refs, c["a"]["ref"]), cite(refs, c["b"]["ref"])))
    for c in partial:
        lab = subject_label(facts, c["subject"])
        A("- **%s%s**：一方主张 %s，另一方认可其中 %s，已认可部分不再争执。"
          % (lab + "的" if lab else "",
             PREDICATE_MAP.get(c["predicate"], {}).get("name"),
             fmt_value(c["predicate"], max(c["a"]["value"], c["b"]["value"])),
             money(c.get("admitted_part"))))
    if not agreed and not partial:
        A("- 本案未见双方明确一致的事实陈述。")
    A("")

    # 只有一方表过态、卷内没有相反记载的，单列。
    # 这一批绝不能读成"双方一致"，更不能读成"对方自认"——本说明不掌握
    # 到庭与答辩情况，也不作这种推定。
    paired = set()
    for c in cmps:
        if c["a"].get("by") != c["b"].get("by"):
            paired.add(c["a"]["prop_id"])
            paired.add(c["b"]["prop_id"])
    lone = [p for pid, p in props.items() if pid not in paired]
    if lone:
        A("另有 %d 项事实，卷内只有一方表过态、没有相反的记载：" % len(lone))
        A("")
        for p in lone:
            lab = subject_label(facts, p.get("subject"))
            A("- %s%s：**%s**称 %s（见%s）"
              % (lab + "的" if lab else "",
                 (PREDICATE_MAP.get(p.get("predicate")) or {}).get("name", ""),
                 p.get("asserted_by"),
                 fmt_value(p.get("predicate"), p.get("value")),
                 cite(refs, p.get("ref"))))
        A("")
        A("这一批不列入争点，但**不等于对方认可**，也不等于双方说法一致。"
          "本说明只审证据卷宗，不掌握到庭、答辩与缺席情况，"
          "不作「未反驳即认可」的推定。是否需要对方明确表态，由审判人员决定。")
        A("")

    # ---------------- 四、证据三性审查 ----------------
    adm = l2.get("admissibility_review") or []
    A("## 四、证据三性审查")
    A("")
    A("证据能不能用，先过三道门槛：**真实性**（材料是不是真的、有没有被改动）、"
      "**合法性**（取证程序与形式合不合规）、**关联性**（与待证事实有没有关系）。"
      "三性有问题的证据，即使内容与某一方说法一致，也不能直接采信。")
    A("")
    ev_by_id = {e.get("evidence_id"): e for e in facts.get("evidence_items") or []}
    docs = {d.get("doc_id"): d for d in facts.get("documents") or []}

    def ev_label(eid):
        e = ev_by_id.get(eid) or {}
        d = docs.get(e.get("doc_id")) or {}
        no = e.get("evidence_no") or eid
        name = d.get("name") or d.get("doc_type") or ""
        return "%s（%s）" % (no, name) if name else no

    flagged = []
    n_na = 0
    for r in adm:
        au = r.get("authenticity") or {}
        lg = r.get("legality") or {}
        rl = r.get("relevance") or {}
        probs = []
        if au.get("status") in ("disputed", "questionable"):
            probs.append(("authenticity", au))
        if lg.get("status") in ("questionable", "inadmissible"):
            probs.append(("legality", lg))
        if rl.get("status") in ("irrelevant", "unclear"):
            probs.append(("relevance", rl))
        if probs:
            flagged.append((r.get("evidence_id"), r, probs))
        if au.get("status") == "na":
            n_na += 1

    n_clean = len(adm) - len(flagged) - n_na
    A("本案 %d 份证据逐份过了一遍：三性无争议 %d 份；有争议或存疑 %d 份，"
      "逐份如下；另有 %d 份系诉讼文书，不属三性审查对象。"
      % (len(adm), n_clean, len(flagged), n_na))
    A("")
    if flagged:
        A("| 证据 | 真实性 | 合法性 | 关联性 |")
        A("|---|---|---|---|")
        for eid, r, probs in flagged:
            au = r.get("authenticity") or {}
            lg = r.get("legality") or {}
            rl = r.get("relevance") or {}

            def cell(obj, statuses, clean):
                st = obj.get("status")
                if st == clean:
                    return "—"
                zh = statuses.get(st, st)
                note = obj.get("note") or ""
                return "%s%s" % (zh, ("，" + note) if note else "")

            A("| %s | %s | %s | %s |"
              % (ev_label(eid),
                 cell(au, AUTH_STATUSES, "undisputed"),
                 cell(lg, LEG_STATUSES, "ok"),
                 cell(rl, REL_STATUSES, "relevant")))
        A("")
        A("上表「真实性有争议」的证据，对应第五节里的材料真实性争点；"
          "「合法性存疑」的证据，需当庭核查取证与形式是否合规后再决定采信；"
          "「关联性存疑」的证据，须说明它与待证事实的联系后才能用于认定。")
        A("")
    else:
        A("本案证据在三性上均无争议，可直接进入待证事实的比对。")
        A("")

    # ---------------- 五、逐项说明 ----------------
    A("## 五、逐项说明")
    A("")
    for n, it in enumerate(issues, 1):
        A("### 争点%s　%s" % (cn_num(n), dejargon(it.get("title", ""), fname)))
        A("")
        groups = defaultdict(list)
        for pid in it.get("prop_ids") or []:
            p = props.get(pid)
            if p:
                groups[p.get("predicate")].append(p)
        for pred, ps in groups.items():
            pname = (PREDICATE_MAP.get(pred) or {}).get("name", "")
            parts = []
            for p in ps:
                parts.append("**%s**主张「%s」（见%s）"
                             % (p.get("asserted_by"),
                                fmt_value(pred, p.get("value")),
                                cite(refs, p.get("ref"))))
            A("- 关于%s：%s。" % (pname, "；".join(parts)))
        A("")
        # 差额与已认部分
        for cid in it.get("cmp_ids") or []:
            c = cmap.get(cid) or {}
            if c.get("result") == "partial":
                A("其中 %s已被认可，争议标的为 %s。"
                  % (money(c.get("admitted_part")), money(c.get("delta"))))
                A("")
                break
        tail = PATH_HUMAN.get(it.get("resolution_path"), "")
        if it.get("resolution_path") == "court" and it.get("burden_on") != "court":
            tail += "；但提出该主张的一方仍须就基础事实举证"
        A("属于%s。%s。" % (KIND_HUMAN.get(it.get("kind"), ""), tail))
        A("")
        A("**举证责任**：%s。%s。"
          % (party_label(facts, it.get("burden_on")),
             FAIL_HUMAN.get(it.get("failure_mode"), "未写")))
        for idx, s in enumerate(it.get("burden_split") or []):
            A("%s，%s由%s举证。"
              % ("其中" if idx == 0 else "另",
                 s.get("scope"), party_label(facts, s.get("party"))))
        if it.get("failure_mode") == "strengthen" and it.get("strengthen_note"):
            A("补证方向（%s）：%s。"
              % (party_label(facts, it.get("burden_on")),
                 dejargon(it["strengthen_note"], fname)))
        if it.get("failure_mode") == "unclear" and it.get("exhaust_note"):
            A("补不上的原因：%s。" % dejargon(it["exhaust_note"], fname))
        if it.get("presumption") and it.get("presumption") != "none":
            A("依据%s。%s。"
              % (dejargon(str(it.get("presumption_basis") or ""), fname),
                 PRESUMPTIONS.get(it["presumption"], "")))
        if it.get("admission_exception") and it.get("admission_exception") != ADM_NONE:
            A("%s，即使一方承认，仍须审查。"
              % ADMISSIONS.get(it["admission_exception"], ""))
        if it.get("note"):
            note = dejargon(it["note"], fname)
            # 与补证／穷尽说明重复的，不重复说一遍
            other = dejargon(str(it.get("exhaust_note") or it.get("strengthen_note") or ""), fname)
            dup = bool(note[:10]) and (note[:10] in other or (other[:10] and other[:10] in note))
            if not dup:
                A("")
                A("说明：" + note + "。")
        A("")

    # ---------------- 五、印证 ----------------
    corr = l2.get("corroborations") or []
    A("## 六、有没有独立来源印证")
    A("")
    A("争点的反面是印证：同一条事实被两处以上指向，就不必再争。"
      "这里单列，是因为**一方自认、或者双方各说一句一样的话，不构成印证**——"
      "自认只是承认对方的主张，没有产生第二个证据。")
    A("")
    if corr:
        n_ind = sum(1 for c in corr if c.get("independent"))
        A("全案共 %d 组取值一致的事实，其中由独立来源印证的 %d 组。" % (len(corr), n_ind))
        A("")
        A("| 事实 | 取值 | 来源 | 是否独立 | 说明 |")
        A("|---|---|---|---|---|")
        for c in corr:
            ps = [props[x] for x in (c.get("prop_ids") or []) if x in props]
            if not ps:
                continue
            pred = ps[0].get("predicate")
            lab = subject_label(facts, ps[0].get("subject")) or ""
            srcs = "；".join(cite(refs, s) for s in (c.get("sources") or []))
            A("| %s%s | %s | %s | %s | %s |"
              % (lab + "的" if lab else "",
                 (PREDICATE_MAP.get(pred) or {}).get("name", ""),
                 fmt_value(pred, ps[0].get("value")),
                 srcs or "—",
                 "是" if c.get("independent") else "否",
                 dejargon(c.get("note") or "", fname)))
        A("")
        if n_ind == 0:
            A("**本案没有一处事实获得独立来源印证。** 上表里的一致，"
              "全部是双方陈述吻合或一方自认。这意味着：一旦这些一致被推翻，"
              "卷内没有第二份不同种类的证据可以补上。")
            A("")
    else:
        A("本案未见取值一致的事实，也没有可用的印证结构。")
        A("")

    # ---------------- 六、需当庭处理 ----------------
    A("## 七、需要当庭处理的事项")
    A("")
    by_path = defaultdict(list)
    for it in issues:
        by_path[it.get("resolution_path")].append(it)
    if by_path.get("expert"):
        A("**需要鉴定。** " + "；".join(
            dejargon(i["title"], fname) for i in by_path["expert"]) +
          "。鉴定事项与检材须当庭确认，鉴定不能的后果由负有举证责任的一方承担。")
        A("")
    if by_path.get("evidence"):
        A("**需要举证。** 谁举证见下；对方单纯否认的，不因否认而转移举证责任。")
        A("")
        by_b = defaultdict(list)
        for i in by_path["evidence"]:
            by_b[i.get("burden_on")].append(i)
        for b, lst in by_b.items():
            A("- 由%s举证：%s。"
              % (party_label(facts, b),
                 "；".join(dejargon(i["title"], fname) for i in lst)))
        A("")
    if by_path.get("interpretation"):
        A("**需要解释。** " + "；".join(
            dejargon(i["title"], fname) for i in by_path["interpretation"]) +
          "。这几项事实本身争议不大，争的是文字与性质怎么理解，"
          "应按文义、体系、目的与交易习惯认定，不按举证责任分配处理。")
        A("")
    if by_path.get("court"):
        A("**由法院依职权认定。** " + "；".join(
            dejargon(i["title"], fname) for i in by_path["court"]) +
          "。这几项涉及合同效力、责任性质与期间计算，不受当事人自认约束，"
          "也不因一方未举证而当然不利于该方。")
        A("")

    pm = l2.get("procedural_matters") or []
    if pm:
        A("**程序事项。** 下列事项不进争点，但需在庭审中逐项确认。")
        A("")
        A("| 序号 | 事项 | 状态 | 说明 | 出处 |")
        A("|---|---|---|---|---|")
        for k, r in enumerate(pm, 1):
            A("| %s | %s | %s | %s | %s |"
              % (cn_num(k),
                 PROCEDURAL_TYPES.get(r.get("type"), ""),
                 PROCEDURAL_STATUS.get(r.get("status"), ""),
                 dejargon(r.get("why") or "", fname),
                 cite(refs, r.get("ref")) if r.get("ref") else "卷内未载"))
        A("")

    # ---------------- 七、与证据说明的口径差异 ----------------
    cross = [o for o in (l2res.get("issues") or []) if o.get("code") == "C08"]
    A("## 八、与证据说明的口径差异")
    A("")
    if cross:
        A("本说明与《举证情况说明》有 %d 处口径不一致。列出来，供对照核查，不掩饰。"
          % len(cross))
        A("")
        for o in cross:
            if o.get("issue_id"):
                rs = dejargon(o.get("layer_reason", ""), fname)
                if len(rs) > 56:
                    rs = rs[:56] + "……"
                A("- **%s**：证据说明判该待证事实为「%s」（理由是%s），"
                  "本说明把它列为未决争点。"
                  % (dejargon(o.get("title", ""), fname),
                     o.get("floor", "无需举证"), rs))
            else:
                A("- **%s**：证据说明列了 %d 份相反证据，本说明没有对应争点，"
                  "须核是否漏了主张。"
                  % (o.get("element_name", ""), len(o.get("again") or [])))
        A("")
        A("原因是两份文件读的输入不同：证据说明只读当事人诉请，本说明读双方的"
          "全部事实主张。**在两者一致之前，涉及上述事项的举证结论不宜单独引用。**")
    else:
        A("本说明与《举证情况说明》在争点范围上一致，未发现口径差异。")
    A("")

    # ---------------- 八、边界 ----------------
    A("## 九、这份说明的边界")
    A("")
    A("1. 本说明只整理争点，不含胜负判断，也不评价哪一方证据更强。"
      "「谁举证」「举不到会怎样」写的是分配规则，不是对结果的预测。")
    A("2. 争点由卷内双方陈述比对得出。**没有主张过的事不入争点**，"
      "即使客观上可能存疑；法院依职权审查的事项（如合同效力）另有标注。")
    A("3. 本说明不替代鉴定、不替代质证，也不解决法律适用争议。"
      "标注为“由法院依职权认定”的几项，本说明只登记争点，不给结论。")
    A("4. 标为「补不上」的，是按卷内现有材料判断；如出现新的检材或证人，"
      "该判断应当重做。")
    A("5. **本说明只审证据卷宗。** 庭审笔录、送达回证、到庭与答辩情况不在审查范围内，"
      "本说明不掌握、也不推断。因此「卷内只有一方表过态」既不能读成对方认可，"
      "也不能读成双方一致——这类事实已在第三节单列。")
    A("6. 全部结论可回查：每个争点的双方原话、页码、裁定理由，"
      "都在随附的《争点溯源表》与《待核清单》里。")
    A("")

    # ---------------- 附录 ----------------
    A("## 附一　争点—证据—页码索引")
    A("")
    A("| 争点 | 相关材料 | 页码 |")
    A("|---|---|---|")
    for n, it in enumerate(issues, 1):
        pages, names = set(), set()
        for pid in it.get("prop_ids") or []:
            p = props.get(pid) or {}
            r = refs.get(p.get("ref")) or {}
            if r.get("page"):
                pages.add(str(r["page"]))
            if r.get("evidence_no"):
                names.add(r["evidence_no"])
            elif (r.get("doc") or {}).get("name"):
                names.add(r["doc"]["name"])
        A("| 争点%s | %s | %s |"
          % (cn_num(n), "、".join(sorted(names)) or "—",
             "、".join(sorted(pages, key=lambda x: int(x))) or "—"))
    A("")
    A("## 附二　怎么核这份说明")
    A("")
    A("随附三份过程文件，逐条对应：")
    A("")
    A("- **待核清单**：按全部 %d 条事实主张铺开，逐条问“与谁配过对、裁定了没有”。"
      "漏一条，清单上就空一格。" % len(props))
    A("- **争点溯源表**：一行一个争点，从双方原话、页码，到裁定理由与对应待证事实。")
    A("- **覆盖与定位**：比较对数、争点分布、哪些页有落点。")
    A("")
    A("三份文件与正文的数字由同一段程序现算，不手工抄录；对不上时以过程文件为准。")
    A("")

    # ---------------- 附三：文中条文 ----------------
    import re
    arts = sorted({m for m in re.findall(r"(\d{3,4})\s*条", "\n".join(L))}, key=int)
    if arts:
        A("## 附三　文中提到的法条编号")
        A("")
        A("正文提到下列条文编号，均系转述争点内容时带出，**本说明不代法源核验**。"
          "正式引用前请核对现行有效性与条文序号。")
        A("")
        A("| 条文 | 核验状态 |")
        A("|---|---|")
        for a in arts:
            A("| 第 %s 条 | 未核验 |" % a)
        A("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", default="")
    ap.add_argument("--out", default="10_L2_争议焦点图谱.md")
    args = ap.parse_args()

    facts = load(args.facts)
    l2 = load(args.l2)
    l3res = load(args.l3) if args.l3 else None
    l2res = check_l2.run(facts, l2, l3res)
    md = render(facts, l2, l2res, l3res)
    Path(args.out).write_text(md, encoding="utf-8")
    print("写出 %s（%d 行）" % (args.out, md.count("\n") + 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
