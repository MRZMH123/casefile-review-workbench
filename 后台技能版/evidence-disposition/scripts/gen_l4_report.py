#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_l4_report.py —— L4 处置建议（补证提纲 + 风险记录 + 送达任务清单）。

用法：
  python gen_l4_report.py --l2 07b_l2_props.json --l3 09_checks/l3.json \
      --disposition 07d_l4.json --out 10_L4_处置建议.md \
      [--facts 06_facts.json] [--case-type civil] [--serve-out 11_L4_送达任务清单.md]

产物是给承办人读的草稿，不是给机器读的账本。四条硬要求：
  1. 不出现内部编号（I02、F2、A01）——换成卷宗称呼。
  2. 数字只有一个来源：从 check_l4 现算，不手抄。
  3. 每条补证建议都带"补到什么程度算补上"。
  4. 补侦提纲标注"AI 辅助生成，须承办人审核"，送达任务清单标注"演示，不产生送达效力"。
"""
import argparse
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import check_l4
import l4_nodes as N


def action_name(t):
    # 只取动作类型的短名，去掉括注里的案由说明
    return N.ACTION_TYPES.get(t, t).split("（")[0].split("：")[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--disposition", required=True)
    ap.add_argument("--facts", default=None)
    ap.add_argument("--case-type", default="civil")
    ap.add_argument("--out", required=True)
    ap.add_argument("--serve-out", default=None)
    args = ap.parse_args()

    l2 = check_l4.load(args.l2)
    l3 = check_l4.load(args.l3)
    facts = check_l4.load(args.facts) if args.facts else {}
    disposition = check_l4.load(args.disposition)

    result, _ = check_l4.check(disposition, l2, l3, facts, args.case_type)
    counts = result["counts"]
    gate = result["gate"]
    actions = disposition.get("actions", [])
    risks = disposition.get("risk_records", [])
    nones = disposition.get("none_records", [])

    is_criminal = args.case_type == "criminal"
    title = "补充侦查提纲（建议稿）" if is_criminal else "补充举证建议（草稿）"
    who = "公安机关" if is_criminal else "当事人"

    L = []
    L.append("# L4 处置建议")
    L.append("")
    L.append("> 本件为 AI 辅助生成，仅供承办人参考，**须承办人审核后方可作为办案参考**，不产生任何法律效力。")
    L.append("")

    # 一、汇总
    L.append("## 一、处置汇总")
    L.append("")
    L.append("| 项 | 数 |")
    L.append("|---|---|")
    L.append("| 待处置缺口 | %d（争点 %d、程序事项 %d、要件 %d） |" % (
        counts["gaps_total"], counts["gaps_by_kind"]["issue"],
        counts["gaps_by_kind"]["procedural"], counts["gaps_by_kind"]["floor"]))
    L.append("| 生成动作 | %d |" % counts["actions"])
    L.append("| 风险记录（补不上，归属不利后果） | %d |" % counts["risks"])
    L.append("| 无需处理 | %d |" % counts["nones"])
    L.append("")
    L.append("**当前门槛：%s。**" % {
        N.GATE_BLOCKED: "存在阻断级缺口，不得进入送达／开庭",
        N.GATE_CONDITIONAL: "存在非阻断缺口，可推进，但处置清单随案",
        N.GATE_CLEAR: "无缺口，可直接进入送达／排期",
    }[gate["gate"]])
    if gate["blocked_by"]:
        L.append("")
        L.append("阻断依据：")
        for b in gate["blocked_by"]:
            L.append("- %s" % N.BLOCK_DESCRIPTIONS.get(b, b))
    L.append("")

    # 二、补证提纲
    L.append("## 二、%s" % title)
    L.append("")
    if not actions:
        L.append("无。")
    else:
        for i, a in enumerate(actions, 1):
            if a.get("type") in ("serve", "schedule", "archive"):
                continue
            L.append("%d. **%s**（%s）" % (i, a.get("what"), action_name(a.get("type"))))
            L.append("   - 交给谁：%s" % a.get("target"))
            L.append("   - 为什么：%s" % a.get("why"))
            if a.get("ref"):
                L.append("   - 卷宗位置：%s" % a.get("ref"))
            if a.get("deadline"):
                L.append("   - 建议期限：%s" % a.get("deadline"))
            L.append("   - 补到什么程度算补上：%s" % a.get("acceptance"))
            L.append("")
    L.append("")

    # 三、风险记录
    L.append("## 三、风险记录（补不上，不利后果归属）")
    L.append("")
    if not risks:
        L.append("无。")
    else:
        for r in risks:
            L.append("- %s。%s" % (r.get("reason"), r.get("consequence")))
    L.append("")

    # 四、无需处理
    L.append("## 四、无需处理")
    L.append("")
    if not nones:
        L.append("无。")
    else:
        for n in nones:
            L.append("- %s" % n.get("reason"))
    L.append("")

    # 五、送达
    L.append("## 五、送达与排期")
    L.append("")
    if not gate["allow_serve"]:
        L.append("存在阻断级缺口，**暂不建议进入送达与排期**，先处理上文补证与风险项。")
    elif not gate["allow_schedule"]:
        # 送达与排期是两道闸，不能并成一句。R2（高严重度可补证、动作未发出）
        # 挡的是开庭，不挡送达；这里并成「可进入送达与排期」，读的人会以为
        # 明天就能排庭，而补证还没发出去。
        L.append("送达可先行；**排期（开庭）暂缓**——存在严重度为高的争点，"
                 "补证动作尚未发出。送达只生成任务清单（演示环境，不产生送达效力），"
                 "见《送达任务清单》。")
    else:
        L.append("可进入送达与排期。送达与排期只生成任务清单（演示环境，不产生送达效力），见《送达任务清单》。")
    L.append("")

    # 六、边界
    L.append("## 六、本件边界")
    L.append("")
    L.append("本件只回答“卷内缺口该做什么、补到什么程度”，不判断输赢、不预测裁判结果；")
    L.append("补证能否实现、风险是否成立，取决于承办人结合全案的判断；")
    L.append("本件引用的法条与期限未经本系统核验，落笔前须核对现行有效版本。")

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("已写 %s" % args.out)

    # 送达任务清单
    if args.serve_out:
        S = []
        S.append("# 送达任务清单")
        S.append("")
        S.append("> **演示环境，不产生送达效力。** 本清单仅供流程演练，不生成送达回证，不替代任何法定送达程序。")
        S.append("")
        if not gate["allow_serve"]:
            S.append("当前存在阻断级缺口，**不生成送达任务**。")
        else:
            S.append("| 序号 | 文书 | 受送达人 | 方式 | 状态 |")
            S.append("|---|---|---|---|---|")
            docs = (["起诉书副本", "权利义务告知书", "开庭传票"] if is_criminal
                    else ["起诉状副本", "举证通知书", "开庭传票"])
            for i, d in enumerate(docs, 1):
                S.append("| %d | %s | 待指定 | 模拟 | simulated |" % (i, d))
            S.append("")
            S.append("以上条目均为演练占位，不产生实际送达效果。")
        with open(args.serve_out, "w", encoding="utf-8") as f:
            f.write("\n".join(S) + "\n")
        print("已写 %s" % args.serve_out)


if __name__ == "__main__":
    main()
