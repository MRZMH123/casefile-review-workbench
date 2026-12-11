#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_targets.py —— 第 6 步的程序部分：算出"该判哪些格"

模型负责填判断，但**不许自己决定判哪些格**。
模型自己指位置，会往宽松处指（指向 party 根而不是 names[2]），漏检就藏在这里。

输出 07a_audit_targets.json，是 07_audit.json 的作业清单。

用法：
  python audit_targets.py --facts 06_facts.json --out 07a_audit_targets.json
"""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

def needs_carrier_review(carrier):
    # 载体栏可以同时记载形式和核对情况，例如“打印件（当庭出示手机原始载体）”。
    description = str(carrier.get("carrier_type") or "")
    return any(form in description for form in ("复印件","打印件","照片","残片","扫描件","复印本"))


GATES = [
    ("G1", "证据能力"), ("G2", "法律关系定性"), ("G3", "借贷合意"), ("G4", "交付"),
    ("G5", "本金"), ("G6", "利息与费用"), ("G7", "阻却与抗辩"), ("G8", "虚假诉讼"),
]

# 结清类文书：纸张上写着"这笔债了了"的那一类。
# 主判据看 doc_type，辅判据看名称里的字眼——编目表给的类型名各家不一，
# 有的写"收条"，有的写"结清单"，有的干脆写"其他"但名字叫《结清证明》。
# 两个条件取并集，宁可多找一个（多找一个只是多一条要填的记录），
# 不许漏（漏了就没人知道这笔债已经了了，账上会一直挂着）。
CLOSURE_DOC_TYPES = ("收条", "结清单", "结算单", "结算借条", "对账单",
                     "结清证明", "还款证明", "收据")
CLOSURE_WORDS = ("结清", "两清", "了结", "清偿完毕", "已还清", "结算")

def closure_statement(text):
    """逐处识别结清表述；同一段也可能先确认旧债、再约定新债。"""
    text = "".join(text.split())
    for hit in re.finditer("结清|两清|了结|清偿完毕|已还清", text):
        before = re.split(r"[，。；：！？]", text[:hit.start()])[-1]
        after = text[hit.end():]
        if re.match(r"(?:之日)?(?:为止|止|之前|以后再)", after):
            continue
        if re.search(r"(?:未|没有|并非|不能|是否|拟|计划|承诺|待|将|应于|须于|预定|预计)[^，。；]{0,12}$", before):
            continue
        return True
    return False


def closure_types(document):
    kind = document.get("doc_type") or ""
    name = re.sub(r"^(?:(?:原告|被告)[一二三四五六七八九十\d]*方?)?证据[一二三四五六七八九十百\d]+[、：:.．-]*",
                  "", "".join((document.get("name") or "").split()))
    return {t for t in CLOSURE_DOC_TYPES if kind == t or name.startswith(t)
            or t in ("收据","收条") and re.match(r"(?:还款|收款|借款|利息)" + t, name)}


def receipt_direction(text):
    line = "".join(text.split())
    if closure_statement(line) or re.search(r"(?:收[到取]|实收|已收).{0,32}(?:归还|偿还|还款|本息|利息)", line):
        return "清偿"
    if re.search(r"(?:今收到|今收取|实收|已收到|收到).{0,24}(?:交来|交付|出借|借给|转来|转入)的?借款",line):
        return "交付"
    return None


def delivery_receipts(facts):
    directions = defaultdict(set)
    for r in facts.get("refs", []):
        directions[r.get("doc_id")].add(receipt_direction(r.get("source_quote",r.get("quote",""))))
    return {d["doc_id"] for d in facts.get("documents", [])
            if closure_types(d) & {"收条","收据"} and directions[d["doc_id"]] - {None} == {"交付"}}


def settlement_targets(f):
    """该有哪些结清记录 —— 由程序从文书编目算，模型不能自己决定。"""
    out = []
    incoming = delivery_receipts(f)
    endorsed = {r.get("doc_id") for r in f.get("refs", []) if closure_statement(r.get("source_quote", r.get("quote","")))}
    for d in f.get("documents", []):
        if d["doc_id"] in incoming:
            continue
        t = d.get("doc_type") or ""
        name = d.get("name") or ""
        if (closure_types(d) or closure_statement(name) or "结算" in name
                or (d["doc_id"] in endorsed and "借条" in t + name and not any(w in t + name for w in ("清单","目录","报告")))):
            out.append({"doc_id": d["doc_id"], "doc_type": t, "name": name})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    f = json.loads(Path(args.facts).read_text(encoding="utf-8"))

    identity = []
    for p in f.get("parties", []):
        for i, n in enumerate(p.get("names", [])):
            identity.append({
                "target": {"entity": "parties", "id": p["party_id"], "path": "names[%d]" % i},
                "name": n.get("value"), "ref": n.get("ref"),
                "tokens_available": len(p.get("identity_tokens", [])),
            })

    mapping = [{"evidence_id": e["evidence_id"], "evidence_no": e.get("evidence_no"),
                "doc_id": e.get("doc_id"), "page": e.get("page")}
               for e in f.get("evidence_items", [])]

    groups = defaultdict(list)
    for arr, key in ((f.get("deliveries", []), "delivery_id"),
                     (f.get("repayments", []), "repayment_id")):
        for x in arr:
            a = x.get("amount")
            if isinstance(a, (int, float)):
                groups[a].append({"id": x[key], "kind": "delivery" if key == "delivery_id" else "repayment"})

    settlements = [{"settlement_id": s.get("settlement_id"), "doc_id": s.get("doc_id"),
                    "settle_kind": s.get("settle_kind"),
                    "settled_loan_ids": s.get("settled_loan_ids") or []}
                   for s in f.get("settlements", [])]

    review_carriers = [{"carrier_id": c["carrier_id"], "doc_id": c["doc_id"],
                        "carrier_type": c.get("carrier_type")}
                       for c in f.get("carriers", [])
                       if needs_carrier_review(c)]

    out = {
        "identity_targets": identity,
        "mapping_targets": mapping,
        "duplicate_groups": [{"amount": a, "members": m} for a, m in sorted(groups.items()) if len(m) >= 2],
        "settlement_targets": settlement_targets(f),
        "settlement_recorded": settlements,
        "allocation_targets": {
            "deliveries": [d["delivery_id"] for d in f.get("deliveries", [])],
            "repayments": [r["repayment_id"] for r in f.get("repayments", [])],
        },
        "balance_targets": [l["loan_id"] for l in f.get("loans", [])],
        "gate_ids": [{"gate_id": g, "name": n} for g, n in GATES],
        "carrier_review_targets": review_carriers,
        "counts": {
            "identity": len(identity), "mapping": len(mapping),
            "duplicate_groups": len([1 for m in groups.values() if len(m) >= 2]),
            "settlement": len(settlement_targets(f)), "gates": len(GATES),
            "carrier_review": len(review_carriers),
        },
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("应判清单：称法 %d／证据映射 %d／同额组 %d／结清文书 %d／闸门 %d／非原件载体 %d"
          % (len(identity), len(mapping), out["counts"]["duplicate_groups"],
             out["counts"]["settlement"], len(GATES), len(review_carriers)))
    for s in out["settlement_targets"]:
        print("   结清待记 %s %s（%s）" % (s["doc_id"], s["name"], s["doc_type"]))


if __name__ == "__main__":
    main()
