#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""derive.py —— 第 7 步：派生层（纯程序）

**算，不填。** 模型算加减会错，而且错了不告诉你。

每个派生值必须带 formula；写不出算式的标 uncomputable，不许给区间估算、不许默认成对某方有利的结论。

用法：
  python derive.py --facts 06_facts.json --out 08_derived.json
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

CERTIFIED, ASSERTED, DISPUTED = "有凭证", "仅主张", "有争议"

# 结清状态四态。**顺序就是就低原则的顺序**：一笔借款同时有多份文书时，
# 取最不确定的那一个作为总状态——存在一份没写金额的结清文书，
# 就不能因为另一份写了 60000 而宣布这笔债"已定量了结"。
CLOSURE_ORDER = ["unpriced", "unresolved", "refinanced", "priced", "partial", "open"]

CLOSURE_WHY = {
    "priced": "文书载明金额，可入平账",
    "unpriced": "文书称已了结，但没有载明金额——债确实了了，金额无从得知",
    "refinanced": "债务更新（换条），不是清偿：不计入已还，新债在 loans 中另立一笔并以其为准",
    "unresolved": "有结清类文书，但性质或范围未记，无法归入上三类",
    "partial": "文书仅记载部分清偿；金额与抵充范围按原文记录，余额另核",
    "open": "卷内无指向本笔的结清类文书",
}


def closure_of(loan_id, settlements):
    """按 settlements[] 算这笔借款的结清状态。

    不许硬编码。上一版的写法是 {"L1": "uncomputable"}——只对那一个案子对，
    换一份卷宗只会安静地给出错误答案。
    """
    docs = [s for s in settlements if loan_id in (s.get("settled_loan_ids") or [])]
    states, detail = [], []
    for s in docs:
        kind = s.get("settle_kind")
        amt = s.get("closed_amount")
        stated = s.get("amount_stated")
        if kind == "换条":
            st = "refinanced"
        elif kind == "部分清偿" or (kind == "结清" and s.get("settled_scope") == "利息"):
            st = "partial"
        elif stated is True and isinstance(amt, (int, float)):
            st = "priced"
        elif kind in ("结清", "部分清偿"):
            st = "unpriced"
        else:
            st = "unresolved"
        states.append(st)
        detail.append({
            "settlement_id": s.get("settlement_id"),
            "doc_id": s.get("doc_id"),
            "settle_kind": kind,
            "settled_scope": s.get("settled_scope"),
            "closed_amount": amt,
            "amount_stated": stated,
            "successor_loan_id": s.get("successor_loan_id"),
            "state": st,
            "ref": s.get("ref"),
        })

    overall = "open"
    for st in CLOSURE_ORDER:
        if st in states:
            overall = st
            break

    return {
        "state": overall,
        "why": CLOSURE_WHY[overall],
        "docs": [d["doc_id"] for d in detail],
        "detail": detail,
        "formula": ("settlements 中 settled_loan_ids 含 %s 的记录 %d 份，状态取最不确定者：%s"
                    % (loan_id, len(detail), "、".join(states) or "无")),
    }


def closure_crosscheck(closure, repaid):
    """结清金额 vs 已归属还款。

    两者相等，说明同一笔钱在两处都记了，派生层不许再加一遍；
    不等，差额必须说明——这在庭上是「还了多少」与「结了哪几笔」的对撞。
    """
    priced = [d for d in closure["detail"] if d["state"] in ("priced","partial") and d["amount_stated"] is True
              and isinstance(d["closed_amount"], (int,float))]
    total = sum(d["closed_amount"] for d in priced)
    if not priced:
        return {"v": None, "formula": "无载明金额的结清文书，不产生交叉核对"}
    diff = total - repaid
    return {
        "v": diff,
        "priced_sum": total,
        "repay_allocated": repaid,
        "formula": "%d − %d = %d" % (total, repaid, diff),
        "note": ("差额为 0：结清金额已全部出现在还款记录里，不得重复计入。"
                 if abs(diff) < 0.005 else
                 "差额非 0：结清文书写了 %d，而还款记录只归到 %d。"
                 "可能是该笔还款未入抵充，也可能是文书金额含未入账部分——须回卷核，不许默认其中之一"
                 % (total, repaid)),
    }


def status_of(d):
    """交付的凭证状态。

    三态已写进表二（R1-16 delivery_status），这里只认 status。
    兼容旧产物：早期没有 status，模型自行造了 asserted_only 布尔 —— 那种字段
    不在任何契约里，换一个模型名字就变了，读到就该报警而不是当常态。
    """
    s = d.get("status")
    if s in (CERTIFIED, ASSERTED, DISPUTED):
        return s, False
    if d.get("asserted_only") is True:
        return (DISPUTED if d.get("denied_by") else ASSERTED), True
    return CERTIFIED, True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    f = json.loads(Path(args.facts).read_text(encoding="utf-8"))

    # 交付归属按借款聚合；同时按凭证状态分桶
    delivered = defaultdict(list)
    repaid = defaultdict(list)
    state = {}
    unlabeled = []
    for d in f.get("deliveries", []):
        st, guessed = status_of(d)
        state[d["delivery_id"]] = st
        if guessed:
            unlabeled.append(d["delivery_id"])
    for a in f.get("allocations", []):
        if a.get("delivery_id"):
            delivered[a["loan_id"]].append((a["delivery_id"], a.get("amount") or 0))
        if a.get("repayment_id"):
            repaid[a["loan_id"]].append((a["repayment_id"], a.get("amount") or 0))

    loans_out = []
    for l in f.get("loans", []):
        lid = l["loan_id"]
        ds = delivered.get(lid, [])
        evidenced = [(i,a) for i,a in ds if state.get(i)==CERTIFIED]
        got = sum(a for _,a in evidenced)
        agreed = l.get("agreed_amount")

        if evidenced:
            f_actual = " + ".join("%s %s" % (i, a) for i, a in evidenced) + " = %s" % got
        else:
            f_actual = "本笔尚无已核交付凭证，实际到手金额待核"

        gap = None
        f_gap = None
        if isinstance(agreed, (int, float)):
            gap = agreed - got
            f_gap = "%d − %d = %d" % (agreed, got, gap)

        loans_out.append({
            "loan_id": lid,
            "agreed_amount": agreed,
            "actual_received": {"v": got if evidenced else None, "formula": f_actual},
            "certified_sum": got,
            "asserted_only_sum": sum(a for i,a in ds if state.get(i)==ASSERTED),
            "disputed_sum": sum(a for i,a in ds if state.get(i)==DISPUTED),
            "gap": {"v": gap, "formula": f_gap},
            "gap_reason": l.get("delta_reason"),
            "gap_sources": l.get("delta_sources",[]),
            "gap_explained": bool(l.get("delta_reason")) or (gap == 0),
            "repaid_allocated": {"v": sum(x[1] for x in repaid.get(lid, [])),
                                 "formula": " + ".join("%s %d" % (i, a) for i, a in repaid.get(lid, [])) or "无"},
        })

    # 诉请合计
    items = [c for c in f.get("claims", []) if c.get("kind") == "本诉" and isinstance(c.get("amount"), (int, float))]
    claim_total = sum(c["amount"] for c in items)
    claim_formula = " + ".join("%s %d" % (c["claim_id"], c["amount"]) for c in items)

    # 反诉合计
    ritems = [c for c in f.get("claims", []) if c.get("kind") == "反诉" and isinstance(c.get("amount"), (int, float))]
    r_total = sum(c["amount"] for c in ritems)

    # 平账总表
    # 换条后的新债（successor_loan_id 指向的 loan）不计入约定总额，避免与旧债重复计
    successors = {s.get("successor_loan_id") for s in (f.get("settlements") or [])
                  if s.get("successor_loan_id")}
    agreed_loans = [l for l in f.get("loans", [])
                    if isinstance(l.get("agreed_amount"), (int, float)) and l["loan_id"] not in successors]
    t_agreed = sum(l["agreed_amount"] for l in agreed_loans)
    f_agreed = " + ".join("%s %d" % (l["loan_id"], l["agreed_amount"]) for l in agreed_loans)
    t_delivered = sum(sum(x[1] for x in v) for k, v in delivered.items())
    flat = [(i, a) for v in delivered.values() for i, a in v]
    t_certified = sum(a for i, a in flat if state.get(i) == CERTIFIED)
    only_asserted = [(i, a) for i, a in flat if state.get(i) == ASSERTED]
    only_disputed = [(i, a) for i, a in flat if state.get(i) == DISPUTED]
    t_asserted = sum(a for _, a in only_asserted)
    t_disputed = sum(a for _, a in only_disputed)
    t_unproven = t_asserted + t_disputed

    f_delivered = " + ".join("%s %d" % (i, a) for i, a in flat)
    f_certified = (" + ".join("%s %d" % (i, a) for i, a in flat if state.get(i) == CERTIFIED)
                   or "0")
    f_asserted = (" + ".join("%s %d" % (i, a) for i, a in only_asserted) or "无")
    f_disputed = (" + ".join("%s %d" % (i, a) for i, a in only_disputed) or "无")

    # 结清：按 settlements 算，不硬编码
    settlements = f.get("settlements", []) or []
    closure = {}
    for l in f.get("loans", []) + f.get("historical_loans", []):
        lid = l["loan_id"]
        c = closure_of(lid, settlements)
        c["crosscheck"] = closure_crosscheck(c, sum(x[1] for x in repaid.get(lid, [])))
        closure[lid] = c
    tally = {}
    for c in closure.values():
        tally[c["state"]] = tally.get(c["state"], 0) + 1
    closure_summary = {
        "counts": tally,
        "settlements_recorded": len(settlements),
        "note": ("unpriced 与 uncomputable 不是一回事：前者是「债已了结、金额未载」，"
                 "后者是「有算式但缺参数」。若把前者报成后者，"
                 "等于告诉承办人「不知道结没结」——而卷里那份结清文书明明写了「已结清」"),
        "warning": ("" if settlements else
                    "事实层没有 settlements[]。若卷内存在收条／结清单／结算借条，"
                    "说明漏抽了：结清状态此时一律按 open 报，是假阴性，不是结论"),
    }

    unattributed = [r for r in f.get("repayments", []) if r.get("allocation_status") == "未抵充"]
    unattributed_sum = sum(r.get("amount") or 0 for r in unattributed)

    out = {
        "loans": loans_out,
        "balance_total": {
            "agreed_sum": {"v": t_agreed, "formula": f_agreed},
            "delivered_sum": {"v": t_delivered, "formula": f_delivered},
            "certified_sum": {"v": t_certified, "formula": f_certified + "（仅计状态为「有凭证」的交付）"},
            "asserted_only_sum": {"v": t_asserted, "formula": f_asserted + "（仅主张、对方未否认）"},
            "disputed_sum": {"v": t_disputed, "formula": f_disputed + "（无凭证且对方明确否认）"},
            "unproven_sum": {"v": t_unproven,
                             "formula": "%d + %d = %d（口径差要扣的就是这一块）" % (t_asserted, t_disputed, t_unproven)},
            "gap_book": {"v": t_agreed - t_delivered, "formula": "%d − %d" % (t_agreed, t_delivered)},
            "gap_evidenced": {"v": t_agreed - t_certified,
                              "formula": "%d − %d = %d" % (t_agreed, t_certified, t_agreed - t_certified)},
            "explained": ("账面差 %d；按凭证口径差 %d，两者之差 %d 为无凭证交付（仅主张 %d、有争议 %d）"
                          % (t_agreed - t_delivered, t_agreed - t_certified,
                             t_unproven, t_asserted, t_disputed)),
            "verdict": "逐笔差额已有说明" if all(l["gap_explained"] for l in loans_out) else "仍有逐笔差额待核",
        },
        "claim_total": {"v": claim_total, "formula": claim_formula},
        "counterclaim_total": {"v": r_total,
                               "formula": " + ".join("%s %d" % (c["claim_id"], c["amount"]) for c in ritems)},
        "cap": {
            "v": "cap_uncomputable",
            "reason": "卷内无合同成立时的 LPR，无法计算四倍上限",
            "forbidden": "不许默认「未超上限」——那等于把缺证据变成对出借人有利的结论",
        },
        "allocation_result": {
            "v": "partial" if unattributed else "clear",
            "computable": [
                {"loan_id": l["loan_id"],
                 "formula": "%d（交付足额）" % l["agreed_amount"],
                 "note": "交付与约定金额一致，无未指定还款涉及本笔"}
                for l in f.get("loans", [])
                if isinstance(l.get("agreed_amount"), (int, float))
                and abs(l["agreed_amount"] - sum(a.get("amount") or 0
                                                  for a in f.get("allocations", [])
                                                  if a.get("loan_id") == l["loan_id"] and state.get(a.get("delivery_id"))==CERTIFIED)) <= 0.005
            ],
            "uncomputable": ([
                {"loan_id": "还款归属",
                 "reason": "已还 %d 元未指定抵充顺序，按 561 条先息后本需逐日计息，"
                           "而利率上限不可算（缺 LPR），故抵充结果不可算" % unattributed_sum}
            ] if unattributed_sum else []),
        },
        "closure": closure,
        "closure_summary": closure_summary,
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print("借款 %d 笔；约定 %d，有凭证交付 %d，主张未证 %d（未否认 %d／已否认 %d）"
          % (len(loans_out), t_agreed, t_certified, t_unproven, t_asserted, t_disputed))
    if unlabeled:
        print("注意：以下交付没有 status 字段，已按「有凭证」处理（旧产物兼容）——%s"
              % "、".join(unlabeled))
        print("      新产物必须写 status（有凭证／仅主张／有争议），否则口径差会静默消失。")
    print("诉请合计 %s = %d" % (claim_formula, claim_total))
    print("利率上限：cap_uncomputable（缺 LPR）")
    print("抵充：可算 %d 笔，不可算 %d 笔"
          % (len(out["allocation_result"]["computable"]), len(out["allocation_result"]["uncomputable"])))
    print("结清：%s（settlements %d 条）"
          % ("／".join("%s %d 笔" % (k, v) for k, v in sorted(tally.items()))
             or "无记录", len(settlements)))
    for lid, c in closure.items():
        if c["state"] != "open":
            print("   %s %s ← %s｜%s" % (lid, c["state"], "、".join(c["docs"]) or "无文书", c["why"]))


if __name__ == "__main__":
    main()
