#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_l4.py —— L4 处置层校验：分流覆盖率、门槛裁决、动作结构、双向对应。

用法：
  python check_l4.py --l2 07b_l2_props.json --l3 09_checks/l3.json \
                     --disposition 07d_l4.json --json 09_checks/l4.json \
                     [--facts 06_facts.json] [--case-type civil|criminal]

做什么：
  1. 从上游（L2 争点 + L2 程序事项 + L3 要件支撑）算出"缺口全集"和每个缺口的
     应当去向（查表，不读模型怎么写）。
  2. 算整体门槛（blocked / conditional / clear），并检查送达、开庭动作是否被正确拦截。
  3. 把模型产物（actions / risk_records / none_records）与缺口全集对账：每个缺口
     恰好一个处置，每个动作的 gap_ids 都指得回去。
  4. 校验动作五件套、类型与责任人闭集、空话黑名单。

铁律：分母（缺口全集）只从上游算，绝不从模型产物里数。
"""
import argparse
import json
import sys
from collections import OrderedDict

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import l4_nodes as N


# --------------------------------------------------------------------------
# 读文件
# --------------------------------------------------------------------------
def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------
# 缺口全集：从上游算，不从产物数
# --------------------------------------------------------------------------
def build_gaps(l2, l3, facts):
    gaps = OrderedDict()

    # 一、L2 争点（status=open）
    for it in l2.get("issues", []):
        if it.get("status") != "open":
            continue
        gid = it.get("issue_id")
        fm = it.get("failure_mode", "na")
        rp = it.get("resolution_path", "")
        if fm == "strengthen":
            expect = N.DISPOSITION_ACTION
            atype = N.ROUTING.get("strengthen", {}).get(rp)
            if atype is None:
                atype = "obtain_evidence"   # 缺路径时退到最保守的补证，交由人核
        elif fm == "unclear":
            expect = N.DISPOSITION_RISK
            atype = None
        else:  # na
            expect = N.DISPOSITION_NONE
            atype = None
        gaps[gid] = {
            "gap_id": gid, "kind": "issue", "element": it.get("element"),
            "expect": expect, "expect_type": atype,
            "severity": it.get("severity", ""),
            "failure_mode": fm, "resolution_path": rp,
        }

    # 二、L2 程序事项（status=todo）
    for m in l2.get("procedural_matters", []):
        if m.get("status") != "todo":
            continue
        gid = m.get("item_id")
        ptype = m.get("type", "other")
        atype = N.PROCEDURAL_ROUTING.get(ptype, "notify")
        gaps[gid] = {
            "gap_id": gid, "kind": "procedural", "element": None,
            "expect": N.DISPOSITION_ACTION, "expect_type": atype,
            "severity": "", "failure_mode": "", "resolution_path": ptype,
        }

    # 三、L3 要件支撑（支撑不足 / 不予采信）
    floors = l3.get("floors", {})
    if isinstance(floors, list):
        floors = {f.get("element"): f for f in floors}
    for el, fl in floors.items():
        state = fl.get("floor", "")
        if state not in (N.FLOOR_INSUFFICIENT, N.FLOOR_EXCLUDED):
            continue
        kind = fl.get("kind", "")
        if state == N.FLOOR_EXCLUDED:
            expect = N.DISPOSITION_ACTION
            atype = "obtain_evidence"        # 重新取证／补强载体
        elif kind == N.CLAIM_KIND:
            expect = N.DISPOSITION_ACTION
            atype = "obtain_evidence"
        else:
            # 抗辩／依职权要件支撑不足：举证方没做到位，记风险，不替原告补证
            expect = N.DISPOSITION_RISK
            atype = None
        gaps[el] = {
            "gap_id": el, "kind": "floor", "element": el,
            "expect": expect, "expect_type": atype,
            "severity": "", "failure_mode": state, "resolution_path": "",
            "floor": state, "fkind": kind,
        }

    return gaps


# --------------------------------------------------------------------------
# 门槛裁决
# --------------------------------------------------------------------------
def compute_gate(gaps, l3, actions):
    floors = l3.get("floors", {})
    if isinstance(floors, list):
        floors = {f.get("element"): f for f in floors}

    blocked_by = []
    allow_serve = True
    allow_schedule = True

    # R1：请求权要件真伪不明（unclear 且 element 是请求权要件）
    for g in gaps.values():
        if g["kind"] == "issue" and g["failure_mode"] == "unclear":
            el = g.get("element")
            if el and el in floors and floors[el].get("kind") == N.CLAIM_KIND:
                blocked_by.append(N.BLOCK_R1)
                allow_serve = False
                allow_schedule = False
                break

    # R3：证据被排除
    for g in gaps.values():
        if g["kind"] == "floor" and g.get("floor") == N.FLOOR_EXCLUDED:
            blocked_by.append(N.BLOCK_R3)
            break

    # R2：高严重度、可补证、补证未发出
    issued_ids = set()
    for a in actions:
        if a.get("status") == N.ACTION_STATUS_ISSUED:
            issued_ids.update(a.get("gap_ids", []))
    for g in gaps.values():
        if (g["kind"] == "issue" and g["failure_mode"] == "strengthen"
                and g["severity"] == "高" and g["gap_id"] not in issued_ids):
            blocked_by.append(N.BLOCK_R2)
            allow_schedule = False
            break

    if N.BLOCK_R1 in blocked_by or N.BLOCK_R3 in blocked_by:
        gate = N.GATE_BLOCKED
    elif blocked_by or gaps:
        gate = N.GATE_CONDITIONAL
    else:
        gate = N.GATE_CLEAR

    return {
        "gate": gate,
        "blocked_by": blocked_by,
        "allow_serve": allow_serve,
        "allow_schedule": allow_schedule,
    }


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------
def check(disposition, l2, l3, facts, case_type):
    gaps = build_gaps(l2, l3, facts)
    actions = disposition.get("actions", [])
    risks = disposition.get("risk_records", [])
    nones = disposition.get("none_records", [])
    targets = N.TARGETS_CRIMINAL if case_type == "criminal" else N.TARGETS_CIVIL

    errors = []      # 结构错误，退出码 1
    warnings = []    # 偏离期望，需人核，退出码 0

    gate = compute_gate(gaps, l3, actions)

    # ---- 处置记录归集：每个 gap 落到哪 ----
    covered = {}     # gap_id -> 处置种类
    for a in actions:
        for gid in a.get("gap_ids", []):
            if gid in covered:
                errors.append("D05 缺口 %s 被多个处置重复覆盖" % gid)
            covered[gid] = "action"
        if a.get("type") in ("serve", "schedule", "archive") and a.get("gap_ids"):
            errors.append("D06 %s 是送达/排期/归档类动作，gap_ids 必须为空（它不是缺口处置）" % a.get("action_id"))
    for r in risks:
        if r.get("gap_id") in covered:
            errors.append("D05 缺口 %s 被多个处置重复覆盖" % r["gap_id"])
        covered[r.get("gap_id")] = "risk"
    for n in nones:
        if n.get("gap_id") in covered:
            errors.append("D05 缺口 %s 被多个处置重复覆盖" % n["gap_id"])
        covered[n.get("gap_id")] = "none"

    # ---- D01 分流覆盖率：每个缺口恰好一个处置 ----
    for gid, g in gaps.items():
        if gid not in covered:
            errors.append("D01 缺口 %s（%s）未被处置" % (gid, g["kind"]))
            continue
        # ---- 分流方向是否与期望一致 ----
        disp = covered[gid]
        if g["expect"] == N.DISPOSITION_RISK and disp == "action":
            errors.append("D06 %s 期望为风险记录（补不上），却被写成了动作" % gid)
        elif g["expect"] == N.DISPOSITION_NONE and disp == "action":
            errors.append("D06 %s 期望为无需处理（不适用/无需举证/不靠举证），却被写成了动作" % gid)
        elif g["expect"] == N.DISPOSITION_ACTION and disp != "action":
            errors.append("D01 %s 期望生成动作，却落成了 %s" % (gid, disp))

    # ---- D05 孤儿：处置引用了不存在的缺口 ----
    for gid in covered:
        if gid not in gaps:
            errors.append("D05 处置引用了不存在的缺口 %s" % gid)

    # ---- D03/D04 动作结构校验 ----
    for a in actions:
        aid = a.get("action_id", "?")
        for f in N.ACTION_REQUIRED_FIELDS:
            if f not in a or a[f] in (None, "", []):
                errors.append("D03 动作 %s 缺字段 %s" % (aid, f))
        if a.get("type") not in N.ACTION_TYPES:
            errors.append("D03 动作 %s 类型越出闭集：%s" % (aid, a.get("type")))
        if a.get("target") not in targets:
            errors.append("D03 动作 %s 责任人越出闭集：%s" % (aid, a.get("target")))
        if a.get("status") not in N.ACTION_STATUSES:
            errors.append("D03 动作 %s 状态非法：%s" % (aid, a.get("status")))
        # 空话黑名单
        for field in ("what", "acceptance"):
            text = a.get(field, "") or ""
            for bad in N.EMPTY_PHRASES:
                if bad in text:
                    errors.append("D03 动作 %s 的 %s 含空话「%s」，等于没写" % (aid, field, bad))
                    break
        # 动作类型偏离期望 → 记 warning，不 fail
        for gid in a.get("gap_ids", []):
            g = gaps.get(gid)
            if g and g["expect_type"] and g["expect_type"] != a["type"]:
                warnings.append("W01 缺口 %s 期望动作类型 %s，模型写成 %s，需人核" % (gid, g["expect_type"], a["type"]))

    # ---- risk / none 结构校验 ----
    for r in risks:
        for f in N.RISK_REQUIRED_FIELDS:
            if f not in r or r[f] in (None, ""):
                errors.append("D03 风险记录缺字段 %s" % f)
    for n in nones:
        for f in N.NONE_REQUIRED_FIELDS:
            if f not in n or n[f] in (None, ""):
                errors.append("D03 无需处理记录缺字段 %s" % f)

    # ---- D02 门槛合规：被阻断的动作不得出现 ----
    for a in actions:
        t = a.get("type")
        if t == "serve" and not gate["allow_serve"]:
            errors.append("D02 门槛为 blocked，送达动作被禁止却出现在产物中")
        if t == "schedule" and not gate["allow_schedule"]:
            errors.append("D02 存在未闭环的阻断缺口，排期/开庭动作被禁止却出现在产物中")

    # ---- D04 页码锚定率 ----
    n_anchored = sum(1 for a in actions if a.get("ref"))
    anchor_rate = (n_anchored / len(actions)) if actions else 1.0

    # ---- 计数 ----
    counts = {
        "gaps_total": len(gaps),
        "gaps_by_kind": {"issue": sum(1 for g in gaps.values() if g["kind"] == "issue"),
                          "procedural": sum(1 for g in gaps.values() if g["kind"] == "procedural"),
                          "floor": sum(1 for g in gaps.values() if g["kind"] == "floor")},
        "gaps_by_expect": {"action": sum(1 for g in gaps.values() if g["expect"] == N.DISPOSITION_ACTION),
                            "risk": sum(1 for g in gaps.values() if g["expect"] == N.DISPOSITION_RISK),
                            "none": sum(1 for g in gaps.values() if g["expect"] == N.DISPOSITION_NONE)},
        "actions": len(actions),
        "risks": len(risks),
        "nones": len(nones),
        "anchored": n_anchored,
        "anchor_rate": round(anchor_rate, 3),
        "covered": len(covered),
    }

    routing = {
        "gate": gate,
        "per_gap": {gid: {"expect": g["expect"], "expect_type": g["expect_type"], "covered": covered.get(gid)}
                     for gid, g in gaps.items()},
    }

    result = OrderedDict([
        ("_meta", {"step": "08", "producer": "program", "case_type": case_type}),
        ("counts", counts),
        ("gate", gate),
        ("routing", routing),
        ("errors", errors),
        ("warnings", warnings),
    ])
    return result, errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--disposition", required=True)
    ap.add_argument("--facts", default=None)
    ap.add_argument("--case-type", default="civil", choices=["civil", "criminal"])
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    l2 = load(args.l2)
    l3 = load(args.l3)
    facts = load(args.facts) if args.facts else {}
    disposition = load(args.disposition)

    result, errors = check(disposition, l2, l3, facts, args.case_type)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

    print("缺口总数 %d（争点 %d / 程序事项 %d / 要件 %d）" % (
        result["counts"]["gaps_total"],
        result["counts"]["gaps_by_kind"]["issue"],
        result["counts"]["gaps_by_kind"]["procedural"],
        result["counts"]["gaps_by_kind"]["floor"]))
    print("去向：动作 %d / 风险 %d / 无需处理 %d" % (
        result["counts"]["gaps_by_expect"]["action"],
        result["counts"]["gaps_by_expect"]["risk"],
        result["counts"]["gaps_by_expect"]["none"]))
    print("门槛：%s（%s）" % (result["gate"]["gate"], "、".join(result["gate"]["blocked_by"]) or "无阻断"))
    print("动作 %d 条，页码锚定 %.0f%%" % (result["counts"]["actions"], result["counts"]["anchor_rate"] * 100))
    for e in errors:
        print("  ✗ " + e)
    for w in result["warnings"]:
        print("  △ " + w)
    if errors:
        print("校验不通过：%d 处结构错误" % len(errors))
        sys.exit(1)
    print("校验通过（%d 处需人核的偏离）" % len(result["warnings"]))
    sys.exit(0)


if __name__ == "__main__":
    main()
