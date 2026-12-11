#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_l4_trace.py —— L4 处置层三份过程文件。

用法：
  python gen_l4_trace.py --l2 07b_l2_props.json --l3 09_checks/l3.json \
      --disposition 07d_l4.json --out-dir 09_checks [--facts 06_facts.json] \
      [--case-type civil]

输出：
  l4_targets.json   该处置的有没有漏（每个缺口的期望去向与实际处置）
  l4_trace.json     每条动作从哪条缺口来、落到哪个验收判据
  l4_coverage.json  缺口分布、去向分布、门槛依据
"""
import argparse
import json
import sys
from collections import OrderedDict

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import check_l4
import l4_nodes as N


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--disposition", required=True)
    ap.add_argument("--facts", default=None)
    ap.add_argument("--case-type", default="civil")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()

    l2 = check_l4.load(args.l2)
    l3 = check_l4.load(args.l3)
    facts = check_l4.load(args.facts) if args.facts else {}
    disposition = check_l4.load(args.disposition)

    gaps = check_l4.build_gaps(l2, l3, facts)
    actions = disposition.get("actions", [])
    risks = disposition.get("risk_records", [])
    nones = disposition.get("none_records", [])
    gate = check_l4.compute_gate(gaps, l3, actions)

    # 处置归集
    covered = {}
    detail = {}
    for a in actions:
        for gid in a.get("gap_ids", []):
            covered[gid] = "action"
            detail[gid] = a["action_id"]
    for r in risks:
        covered[r.get("gap_id")] = "risk"
        detail[r.get("gap_id")] = "risk"
    for n in nones:
        covered[n.get("gap_id")] = "none"
        detail[n.get("gap_id")] = "none"

    # l4_targets：待核清单
    targets = []
    for gid, g in gaps.items():
        targets.append({
            "gap_id": gid,
            "kind": g["kind"],
            "element": g["element"],
            "expect": g["expect"],
            "expect_type": g["expect_type"],
            "covered": covered.get(gid, "(漏)"),
        })
    targets_json = OrderedDict([
        ("_meta", {"step": "08", "producer": "program"}),
        ("targets", targets),
        ("missed", [t for t in targets if t["covered"] == "(漏)"]),
    ])

    # l4_trace：逐条溯源
    trace_rows = []
    for a in actions:
        for gid in a.get("gap_ids", []):
            g = gaps.get(gid, {})
            trace_rows.append({
                "action_id": a.get("action_id"),
                "gap_id": gid,
                "gap_kind": g.get("kind"),
                "type": a.get("type"),
                "target": a.get("target"),
                "what": a.get("what"),
                "ref": a.get("ref"),
                "acceptance": a.get("acceptance"),
                "status": a.get("status"),
            })
    trace_json = OrderedDict([
        ("_meta", {"step": "08", "producer": "program"}),
        ("rows", trace_rows),
    ])

    # l4_coverage：覆盖与门槛
    coverage_json = OrderedDict([
        ("_meta", {"step": "08", "producer": "program"}),
        ("gaps_total", len(gaps)),
        ("gaps_by_kind", {"issue": sum(1 for g in gaps.values() if g["kind"] == "issue"),
                           "procedural": sum(1 for g in gaps.values() if g["kind"] == "procedural"),
                           "floor": sum(1 for g in gaps.values() if g["kind"] == "floor")}),
        ("gaps_by_expect", {"action": sum(1 for g in gaps.values() if g["expect"] == "action"),
                             "risk": sum(1 for g in gaps.values() if g["expect"] == "risk"),
                             "none": sum(1 for g in gaps.values() if g["expect"] == "none")}),
        ("gate", gate),
        ("actions", len(actions)),
        ("risks", len(risks)),
        ("nones", len(nones)),
    ])

    import os
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "l4_targets.json"), "w", encoding="utf-8") as f:
        json.dump(targets_json, f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.out_dir, "l4_trace.json"), "w", encoding="utf-8") as f:
        json.dump(trace_json, f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.out_dir, "l4_coverage.json"), "w", encoding="utf-8") as f:
        json.dump(coverage_json, f, ensure_ascii=False, indent=2)

    print("缺口 %d，动作 %d，风险 %d，无需处理 %d" % (len(gaps), len(actions), len(risks), len(nones)))
    print("门槛 %s，已写三份过程文件到 %s" % (gate["gate"], args.out_dir))


if __name__ == "__main__":
    main()
