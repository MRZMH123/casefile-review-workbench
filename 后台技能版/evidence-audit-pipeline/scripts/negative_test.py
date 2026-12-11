#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""negative_test.py —— 负例测试：故意把审查层改坏，看校验器报不报

校验器最怕的不是判错，是"永远通过"。一个恒返回 100% 的检查器，
比没有检查器更危险——它会让人以为查过了。

所以每次改完校验器，跑一遍这个脚本：十类已知失败，每一类都必须被抓到。
哪一类没抓到，说明那一项检查形同虚设。

只在内存里改，不写产物。

用法：
  python negative_test.py --facts 06_facts.json --audit 07_audit.json [--json out.json]
"""

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_coverage as cc


# --------------------------------------------------------------------------
# 十类已知失败：构造方法 + 应该在哪儿被抓住
# 前六类是归一／交付／载体／争点，后四类是结清与独立扫描
# --------------------------------------------------------------------------

def drop_gates(f, a):
    drop = {g["gate_id"] for g in a.get("gates", [])[:2]}
    a["gates"] = [g for g in a.get("gates", []) if g["gate_id"] not in drop]
    return len(drop)


def strip_delivery_status(f, a):
    n = 0
    for d in f.get("deliveries", []):
        if d.pop("status", None) is not None:
            n += 1
    return n


def coarsen_pointer(f, a):
    """把第一个 name 的 target 抬到 party 根 —— 典型的"看着核了其实没核到具体格子"。"""
    for r in a.get("identity_checks", []):
        t = r.get("target")
        if isinstance(t, dict) and "[" in str(t.get("path", "")):
            r["target"] = {"entity": t["entity"], "id": t["id"]}
            return 1
    return 0


def blank_state(f, a):
    for r in a.get("identity_checks", []):
        if r.get("state") == "confirmed_same":
            r["state"] = ""
            return 1
    return 0


def drop_carrier_review(f, a):
    targets = cc.exp_carrier_review(f, a)
    records = a.get("carrier_review", []) or []
    a["carrier_review"] = [r for r in records if "carriers.%s" % r.get("carrier_id") not in targets]
    return len(records) - len(a["carrier_review"])


def empty_assertions(f, a):
    n = len(a.get("assertions", []) or [])
    a["assertions"] = []
    return n


def drop_settlements(f, a):
    """结清类文书一条都不记 —— 账上这笔债永远挂着。"""
    n = len(f.get("settlements", []) or [])
    f["settlements"] = []
    return n


def lie_amount_stated(f, a):
    """说文书写了金额，却没摘出来。"""
    for s in f.get("settlements", []) or []:
        if s.get("amount_stated") is True:
            s["closed_amount"] = None
            return 1
    return 0


def refinance_without_successor(f, a):
    """换条却不写新债是谁 —— 旧债了了，新债无处找。"""
    for s in f.get("settlements", []) or []:
        if s.get("settle_kind") == "换条":
            s["successor_loan_id"] = None
            return 1
    return 0


CASES = [
    # (编号, 名称, 构造, 抓它的义务, 抓法, 说明)
    ("C1", "漏检：闸门少写两道", drop_gates, "O09", "missing",
     "应查清单写死在程序里，模型少写不能反向缩小分母"),
    ("C2", "漏检：交付不标凭证状态", strip_delivery_status, "O11", "missing",
     "不标状态，派生层就分不清「已到手」与「仅主张」"),
    ("C3", "指针过粗：称法只指到当事人根", coarsen_pointer, "O01", "drift",
     "指向 parties.P1 而不指 names[0]，看着核了，具体称法没核"),
    ("C4", "空壳：有记录但 state 为空", blank_state, "O01", "shell",
     "有记录没结论，比没记录更隐蔽"),
    ("C5", "无落点：非原件载体无记录", drop_carrier_review, "O13", "missing",
     "五份复印件共用一句「证据能力已核」，等于没核"),
    ("C6", "数量不足：主张一条不记", empty_assertions, "N01", "min_count",
     "O08 半自指，靠 claims 兜底：诉请几条，主张至少几条"),
    ("C7", "漏检：结清文书一条不记", drop_settlements, "O14", "missing",
     "收条躺在卷里，settlements 空着——账上这笔债会一直挂着"),
    ("C8", "自相矛盾：写了金额却没摘", lie_amount_stated, "consistency", "consistency",
     "amount_stated=true 而 closed_amount 为空，看似填满，实则空转"),
    ("C9", "自相矛盾：换条未写新债", refinance_without_successor, "consistency", "consistency",
     "旧债了了、新债无名，平账时要么漏计要么重计"),
    ("C10", "独立扫描：settlements 清空但全文有结清", drop_settlements, "probe", "probe",
     "只读原文，不看任何模型产物——这是防「应查清单自指」的第二来源"),
]


def evaluate(rows, mc, gaps, cons, probe, slot, how):
    """返回 (命中条数, 证据)。"""
    if how == "min_count":
        hit = [x for x in mc if x["id"] == slot]
        return len(hit), [x["detail"] for x in hit]
    if how == "slot_gap":
        hit = [g for g in gaps if g["rule"]]
        return len(hit), [g["name"] for g in hit]
    if how == "consistency":
        return len(cons or []), [w for _, w in (cons or [])][:2]
    if how == "probe":
        if not probe:
            return 0, ["未提供 --md，独立扫描没跑"]
        bad = len(probe["missing_types"]) + (1 if probe["hits"] and not probe["recorded_types"] else 0)
        return bad, ["全文含结清字眼 %d 处；已入档类型 0" % probe["hits"]] if bad else []
    row = next((r for r in rows if r["id"] == slot), None)
    if row is None:
        return 0, ["找不到义务 %s" % slot]
    if how == "missing":
        return len(row["missing"]), row["missing"][:3]
    if how == "drift":
        return len(row["drift"]), ["%s ← %s" % (t, w) for t, w in row["drift"][:2]]
    if how == "shell":
        return len(row["shell"]), ["%s ← %s" % (t, w) for t, w in row["shell"][:2]]
    return 0, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--audit", required=True)
    ap.add_argument("--json", default="")
    ap.add_argument("--md", default="", help="卷宗全文。给了才能测「独立扫描」那一例")
    args = ap.parse_args()

    base_f = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    base_a = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    md_text = Path(args.md).read_text(encoding="utf-8") if args.md and Path(args.md).exists() else ""

    results = []
    for cid, name, mut, slot, how, why in CASES:
        f, a = copy.deepcopy(base_f), copy.deepcopy(base_a)
        n_mut = mut(f, a)
        if n_mut == 0:
            results.append({"id": cid, "name": name, "status": "skip",
                            "caught_by": slot,
                            "detail": "构造失败：当前数据里没有可改的目标", "why": why})
            continue
        if how == "probe" and not md_text:
            results.append({"id": cid, "name": name, "status": "skip",
                            "caught_by": slot,
                            "detail": "未提供 --md，无法做独立扫描", "why": why})
            continue
        rows = cc.run(f, a)
        mc = cc.check_min_counts(f, a)
        gaps = cc.slot_gaps(f, a)
        cons = cc.check_consistency(f)
        probe = cc.probe_closure(md_text, f) if md_text else None
        n_hit, ev = evaluate(rows, mc, gaps, cons, probe, slot, how)
        results.append({
            "id": cid, "name": name, "mutated": n_mut,
            "caught_by": slot, "status": "pass" if n_hit else "MISS",
            "evidence": ev, "why": why,
        })

    print("负例测试：每一类失败都必须被抓到")
    print("-" * 78)
    for r in results:
        mark = {"pass": "抓到", "MISS": "放过", "skip": "跳过"}[r["status"]]
        # 跳过的那几例没有结论位，用 get 兜底——旧写法在这里会 KeyError，
        # 而不带 --md 的调用是最常见的用法，等于一进门就崩。
        print("%-4s %-28s %s（%s）" % (r["id"], r["name"], mark,
                                       r.get("caught_by", "—")))
        if r.get("evidence"):
            print("       %s" % "；".join(str(x) for x in r["evidence"][:2]))

    miss = [r for r in results if r["status"] == "MISS"]
    skip = [r for r in results if r["status"] == "skip"]
    print("-" * 78)
    print("共 %d 例：抓到 %d，放过 %d，跳过 %d"
          % (len(results), len(results) - len(miss) - len(skip), len(miss), len(skip)))
    if miss:
        print("\n有检查形同虚设：")
        for r in miss:
            print("  %s %s —— 本该由 %s 抓住，没有" % (r["id"], r["name"], r["caught_by"]))

    if args.json:
        Path(args.json).write_text(
            json.dumps({"cases": results}, ensure_ascii=False, indent=2), encoding="utf-8")

    sys.exit(1 if miss else 0)


if __name__ == "__main__":
    main()
