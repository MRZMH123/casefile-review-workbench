#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""negative_test_l4.py —— L4 校验器的证伪：十类已知失败，逐类必须被抓到。

一个恒返回"通过"的检查器比没有检查器更危险。改完 check_l4.py 要重跑本脚本。
"""
import copy
import json
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import check_l4

# --------------------------------------------------------------------------
# 最小样本：5 个缺口（2 争点 + 1 na 争点 + 2 要件）
# --------------------------------------------------------------------------
L2 = {
    "issues": [
        {"issue_id": "I01", "element": "F1", "status": "open",
         "failure_mode": "unclear", "resolution_path": "expert", "severity": "高"},
        {"issue_id": "I02", "element": "F2", "status": "open",
         "failure_mode": "strengthen", "resolution_path": "evidence", "severity": "高"},
        {"issue_id": "I03", "element": "F3", "status": "open",
         "failure_mode": "na", "resolution_path": "court", "severity": "低"},
    ],
    "procedural_matters": [],
}
L3 = {
    "floors": {
        "F1": {"element": "F1", "kind": "claim", "floor": "支撑不足"},
        "F2": {"element": "F2", "kind": "claim", "floor": "支撑不足"},
        "F3": {"element": "F3", "kind": "claim", "floor": "已获充分支撑"},
    }
}
FACTS = {}

def baseline():
    return {
        "case_type": "civil",
        "actions": [
            {"action_id": "A1", "gap_ids": ["I02", "F1", "F2"], "type": "obtain_evidence",
             "target": "原告", "what": "调取同期银行取现记录", "why": "现金交付争点，被告否认",
             "ref": "R70", "deadline": "15 日",
             "acceptance": "取现记录覆盖 15 万且时间吻合", "blocking": False, "status": "draft"},
        ],
        "risk_records": [
            {"gap_id": "I01", "reason": "鉴定结论为倾向性认定，无同期样本可补",
             "consequence": "签名真伪不明，不利后果归举证方"},
        ],
        "none_records": [
            {"gap_id": "I03", "reason": "法律适用争点，法院依职权，无需处理"},
        ],
    }


def run(disp):
    result, errors = check_l4.check(disp, L2, L3, FACTS, "civil")
    return result, errors


# --------------------------------------------------------------------------
# 十类负例
# --------------------------------------------------------------------------
FAILURES = []

def add_failure(name, mutate, expect_code):
    FAILURES.append((name, mutate, expect_code))


# 1. unclear 被写成动作
def m1(d):
    d = copy.deepcopy(d)
    d["risk_records"] = []
    d["actions"].append({"action_id": "A1b", "gap_ids": ["I01"], "type": "obtain_evidence",
                         "target": "原告", "what": "调取", "why": "x", "acceptance": "x", "status": "draft"})
    return d
add_failure("unclear 被写成动作", m1, "D06")

# 2. na 被写成动作
def m2(d):
    d = copy.deepcopy(d)
    d["none_records"] = []
    d["actions"].append({"action_id": "A2", "gap_ids": ["I03"], "type": "obtain_evidence",
                         "target": "原告", "what": "调取", "why": "x", "acceptance": "x", "status": "draft"})
    return d
add_failure("na 被写成动作", m2, "D06")

# 3. 孤儿动作
def m3(d):
    d = copy.deepcopy(d)
    d["actions"][0]["gap_ids"] = ["I02", "F1", "F2", "I99"]
    return d
add_failure("孤儿动作", m3, "D05")

# 4. 未覆盖缺口
def m4(d):
    d = copy.deepcopy(d)
    d["actions"][0]["gap_ids"] = ["I02", "F1"]
    return d
add_failure("未覆盖缺口", m4, "D01")

# 5. 缺五件套
def m5(d):
    d = copy.deepcopy(d)
    del d["actions"][0]["acceptance"]
    return d
add_failure("缺 acceptance", m5, "D03")

# 6. 类型越闭集
def m6(d):
    d = copy.deepcopy(d)
    d["actions"][0]["type"] = "审判"
    return d
add_failure("类型越闭集", m6, "D03")

# 7. 空话
def m7(d):
    d = copy.deepcopy(d)
    d["actions"][0]["what"] = "进一步查清事实"
    return d
add_failure("空话", m7, "D03")

# 8. blocked 时出现 serve
def m8(d):
    d = copy.deepcopy(d)
    d["actions"].append({"action_id": "A8", "gap_ids": [], "type": "serve",
                         "target": "法院", "what": "送达起诉状副本", "why": "x",
                         "acceptance": "x", "status": "draft"})
    return d
add_failure("blocked 时出现 serve", m8, "D02")

# 9. serve 带 gap_ids
def m9(d):
    d = copy.deepcopy(d)
    d["actions"].append({"action_id": "A9", "gap_ids": ["I02"], "type": "serve",
                         "target": "法院", "what": "送达", "why": "x",
                         "acceptance": "x", "status": "draft"})
    return d
add_failure("serve 带 gap_ids", m9, "D06")

# 10. 风险记录缺 consequence
def m10(d):
    d = copy.deepcopy(d)
    d["risk_records"][0] = {"gap_id": "I01", "reason": "补不上"}
    return d
add_failure("风险记录缺 consequence", m10, "D03")


def main():
    # 基线必须先干净通过
    base_result, base_errors = run(baseline())
    if base_errors:
        print("✗ 基线本身不该有错，却报：%s" % base_errors)
        sys.exit(1)
    print("基线通过（缺口 %d）" % base_result["counts"]["gaps_total"])

    caught = 0
    for name, mutate, code in FAILURES:
        result, errors = run(mutate(baseline()))
        hit = any(code in e for e in errors)
        if hit:
            caught += 1
            print("  ✓ %-24s → 抓到 %s" % (name, code))
        else:
            print("  ✗ %-24s → 该报 %s 却没报（实际错误：%s）" % (name, code, errors))
    print("抓到 %d / %d 类" % (caught, len(FAILURES)))
    if caught != len(FAILURES):
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
