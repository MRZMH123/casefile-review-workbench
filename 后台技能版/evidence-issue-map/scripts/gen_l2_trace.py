# -*- coding: utf-8 -*-
"""L2 三份过程文件：待核清单、逐条溯源、覆盖与定位。

三份各管一段：
    l2_targets.json   该核的有没有漏核（清单按命题全量铺）
    l2_trace.json     这条争点落在哪（一行一条，从原话到争点）
    l2_coverage.json  覆盖与分母对不对（配了多少对、多少页有落点）

每行都带页码与原文，可回卷宗逐条核对。
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from l2_nodes import (  # noqa: E402
    ISSUE_KINDS, PATHS, PREDICATE_MAP, STATUS_OPEN, VERDICTS,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_l2  # noqa: E402


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def ref_index(facts):
    """ref → 页码、原文、文书、证据号。报告与溯源都要用。"""
    docs = {d.get("doc_id"): d for d in facts.get("documents", []) or []}
    ev = defaultdict(list)
    for e in facts.get("evidence_items", []) or []:
        ev[e.get("doc_id")].append(e)
    out = {}
    for r in facts.get("refs", []) or []:
        rid = r.get("ref_id")
        if not rid:
            continue
        d = docs.get(r.get("doc_id")) or {}
        items = ev.get(r.get("doc_id")) or []
        out[rid] = {
            "ref_id": rid,
            "doc_id": r.get("doc_id"),
            "doc_type": d.get("doc_type"),
            "page": r.get("page"),
            "quote": r.get("quote", ""),
            "evidence_no": items[0].get("evidence_no") if items else None,
            "evidence_id": items[0].get("evidence_id") if items else None,
        }
    return out


def build_targets(props, cmps, issues, vmap, res):
    by_prop = defaultdict(list)
    for c in cmps:
        by_prop[c["a"]["prop_id"]].append(c["cmp_id"])
        by_prop[c["b"]["prop_id"]].append(c["cmp_id"])
    issue_of_cmp = {}
    for it in issues:
        for cid in it.get("cmp_ids") or []:
            issue_of_cmp[cid] = it["issue_id"]

    prop_rows = []
    for p in props:
        pid = p["prop_id"]
        pred = PREDICATE_MAP.get(p.get("predicate"), {})
        partners = []
        for cid in by_prop.get(pid, []):
            c = next(x for x in cmps if x["cmp_id"] == cid)
            other = c["b"]["prop_id"] if c["a"]["prop_id"] == pid else c["a"]["prop_id"]
            partners.append({"cmp_id": cid, "other": other,
                             "result": c["result"],
                             "issue": issue_of_cmp.get(cid)})
        prop_rows.append({
            "prop_id": pid,
            "question": "谓词合法／值可解析／出处可查／与谁配过对",
            "subject": p.get("subject"),
            "predicate": p.get("predicate"),
            "predicate_name": pred.get("name"),
            "value": p.get("value"),
            "asserted_by": p.get("asserted_by"),
            "ref": p.get("ref"),
            "checked": True,
            "paired": partners,
            "note": "未与任何命题配对：单方陈述，不构成争点；若以为有对立说法，是漏抽"
                    if not partners else "",
        })

    pair_rows = []
    for c in cmps:
        v = vmap.get(c["cmp_id"]) or {}
        pair_rows.append({
            "cmp_id": c["cmp_id"],
            "question": "两个取值是否相容；不相容的，是为什么",
            "subject": c["subject"],
            "predicate_name": c["predicate_name"],
            "a": c["a"], "b": c["b"],
            "result": c["result"],
            "delta": c.get("delta"),
            "same_source": c["same_source"],
            "verdict": v.get("verdict"),
            "mechanism": v.get("mechanism"),
            "issue": issue_of_cmp.get(c["cmp_id"]),
            "checked": c["result"] != "incompatible" or bool(v),
        })

    issue_rows = []
    for it in issues:
        issue_rows.append({
            "issue_id": it["issue_id"],
            "question": "争点是否成立（两方各说一句／挂到真冲突／连到要件）",
            "title": it.get("title"),
            "kind": it.get("kind"),
            "path": it.get("resolution_path"),
            "element": it.get("element"),
            "status": it.get("status"),
            "burden_on": it.get("burden_on"),
            "failure_mode": it.get("failure_mode"),
            "conclusion_slot": it.get("conclusion_slot"),
            "cmp_ids": it.get("cmp_ids"),
            "prop_ids": it.get("prop_ids"),
            "checked": bool(it.get("cmp_ids")) and len(set(it.get("prop_ids") or [])) >= 2,
        })

    return {
        "_meta": {"step": "07b", "producer": "program",
                  "generated_at": res.get("_now"), "note": "清单由程序按命题全量铺开"},
        "prop_targets": prop_rows,
        "pair_targets": pair_rows,
        "issue_targets": issue_rows,
        "summary": {
            "props": len(prop_rows),
            "props_unpaired": sum(1 for r in prop_rows if not r["paired"]),
            "pairs": len(pair_rows),
            "pairs_undecided": sum(1 for r in pair_rows if not r["checked"]),
            "issues": len(issue_rows),
            "issues_incomplete": sum(1 for r in issue_rows if not r["checked"]),
        },
    }


def build_trace(props, cmps, issues, vmap, refs, l3_res):
    pmap = {p["prop_id"]: p for p in props}
    cmap = {c["cmp_id"]: c for c in cmps}
    fname = {}
    if l3_res:
        for f, row in (l3_res.get("floors") or {}).items():
            fname[f] = row.get("name")

    rows = []
    for it in issues:
        sides = []
        for pid in it.get("prop_ids") or []:
            p = pmap.get(pid) or {}
            r = refs.get(p.get("ref")) or {}
            sides.append({
                "prop_id": pid,
                "by": p.get("asserted_by"),
                "value": p.get("value"),
                "posture": p.get("posture"),
                "page": r.get("page"),
                "doc_id": r.get("doc_id"),
                "evidence_no": r.get("evidence_no"),
                "quote": (r.get("quote") or "")[:60],
            })
        cs = []
        for cid in it.get("cmp_ids") or []:
            c = cmap.get(cid) or {}
            v = vmap.get(cid) or {}
            mechanism = v.get("mechanism")
            if c.get("result") == "partial" and not mechanism:
                mechanism = "差额由程序算出：已认 %s，争议 %s" % (
                    int(c.get("admitted_part") or 0), int(c.get("delta") or 0))
            cs.append({"cmp_id": cid, "result": c.get("result"),
                       "delta": c.get("delta"), "verdict": v.get("verdict"),
                       "mechanism": mechanism})
        rows.append({
            "issue_id": it["issue_id"],
            "title": it.get("title"),
            "kind": ISSUE_KINDS.get(it.get("kind")),
            "path": PATHS.get(it.get("resolution_path")),
            "element": it.get("element"),
            "element_name": fname.get(it.get("element")),
            "status": it.get("status"),
            "burden_on": it.get("burden_on"),
            "burden_split": it.get("burden_split") or [],
            "failure_mode": it.get("failure_mode"),
            "failure_note": it.get("strengthen_note") or it.get("exhaust_note"),
            "presumption": it.get("presumption"),
            "presumption_basis": it.get("presumption_basis"),
            "conclusion_slot": it.get("conclusion_slot"),
            "conclusion_slot_extra": it.get("conclusion_slot_extra") or [],
            "admission_exception": it.get("admission_exception"),
            "sides": sides,
            "comparisons": cs,
            "governed_by": ["C05 裁定", "C06 两方", "C09 路径", "C10 挂要件",
                            "C08 与证据层对账", "C11 举证责任", "C12 失败语义",
                            "C14 自认例外", "C15 结论位", "C16 推定"],
            "pages": sorted({s["page"] for s in sides if s.get("page")}),
        })
    return {"_meta": {"step": "07b", "producer": "program"},
            "rows": rows, "summary": {"issues": len(rows)}}


def build_coverage(props, cmps, issues, refs, res):
    by_pred = defaultdict(int)
    for p in props:
        by_pred[p.get("predicate")] += 1
    zero = [k for k in PREDICATE_MAP if k not in by_pred]

    pages = defaultdict(list)
    for p in props:
        r = refs.get(p.get("ref")) or {}
        if r.get("page"):
            pages[r["page"]].append(p["prop_id"])

    open_i = [i for i in issues if i.get("status") == STATUS_OPEN]
    undecided = [c["cmp_id"] for c in cmps
                 if c["result"] == "incompatible" and not (res.get("_vmap", {}).get(c["cmp_id"]))]
    return {
        "_meta": {"step": "07b", "producer": "program"},
        "props": {
            "total": len(props),
            "subjects": len({p.get("subject") for p in props}),
            "by_predicate": dict(sorted(by_pred.items(), key=lambda x: -x[1])),
            "predicates_zero": zero,
            "predicates_zero_note": "这些谓词本案零命题。可能是本案没这一项，"
                                    "也可能是漏抽——程序判不了，须人对着卷宗看",
        },
        "pairs": {
            "groups": len({(c["subject"], c["predicate"]) for c in cmps}),
            "total": len(cmps),
            "incompatible": sum(1 for c in cmps if c["result"] == "incompatible"),
            "undecided": undecided,
        },
        "issues": {
            "total": len(issues),
            "open": len(open_i),
            "by_kind": dict(sorted(
                ((k, sum(1 for i in open_i if i.get("kind") == k))
                 for k in ISSUE_KINDS), key=lambda x: -x[1])),
            "by_path": dict(sorted(
                ((k, sum(1 for i in open_i if i.get("resolution_path") == k))
                 for k in PATHS), key=lambda x: -x[1])),
            "by_burden": dict(sorted(
                ((k, sum(1 for i in open_i if (i.get("burden_on") or "未写") == k))
                 for k in {i.get("burden_on") or "未写" for i in open_i}),
                key=lambda x: -x[1])),
            "by_failure": dict(sorted(
                ((k, sum(1 for i in open_i if (i.get("failure_mode") or "未写") == k))
                 for k in {i.get("failure_mode") or "未写" for i in open_i}),
                key=lambda x: -x[1])),
            "by_slot": dict(sorted(
                ((k, sum(1 for i in open_i if (i.get("conclusion_slot") or "未写") == k))
                 for k in {i.get("conclusion_slot") or "未写" for i in open_i}),
                key=lambda x: -x[1])),
        },
        "corroborations": {
            "total": len(res.get("_corr") or []),
            "independent": sum(1 for c in (res.get("_corr") or []) if c.get("independent")),
        },
        "procedural": {
            "total": len(res.get("_pm") or []),
            "todo": sum(1 for r in (res.get("_pm") or []) if r.get("status") == "todo"),
        },
        "admissibility": res.get("admissibility") or {},
        "pages": [
            {"page": k, "props": v, "n": len(v)}
            for k, v in sorted(pages.items())
        ],
        "pages_covered": len(pages),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", default="")
    ap.add_argument("--out-dir", default="09_checks")
    args = ap.parse_args()

    facts = load(args.facts)
    l2 = load(args.l2)
    l3_res = load(args.l3) if args.l3 else None
    res = check_l2.run(facts, l2, l3_res)

    # 复用 check_l2 的配对结果
    idx = check_l2.build_index(facts)
    cmps, _ = check_l2.pair_all(l2.get("propositions") or [], idx)
    _, vmap = check_l2.check_verdicts(cmps, l2.get("verdicts") or [])
    res["_vmap"] = vmap
    res["_corr"] = l2.get("corroborations") or []
    res["_pm"] = l2.get("procedural_matters") or []

    props = l2.get("propositions") or []
    issues = l2.get("issues") or []
    refs = ref_index(facts)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    targets = build_targets(props, cmps, issues, vmap, res)
    trace = build_trace(props, cmps, issues, vmap, refs, l3_res)
    cover = build_coverage(props, cmps, issues, refs, res)

    for name, obj in (("l2_targets.json", targets),
                      ("l2_trace.json", trace),
                      ("l2_coverage.json", cover)):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        print("写出 %s" % (out / name))

    print("命题 %d 条（未配对 %d）；比较 %d 对（未裁定 %d）；争点 %d 个"
          % (targets["summary"]["props"], targets["summary"]["props_unpaired"],
             targets["summary"]["pairs"], targets["summary"]["pairs_undecided"],
             targets["summary"]["issues"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
