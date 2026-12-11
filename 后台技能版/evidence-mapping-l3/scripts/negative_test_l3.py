# -*- coding: utf-8 -*-
"""L3 校验器的负例测试。

每一次都只改一处，然后看校验器有没有抓到。
抓不到的那一类必须如实标"放过"，并且写清为什么抓不到——
抓不到本身就说明"这条不能交给程序"。

构造器签名统一为 (l3, facts)：有的错在产物里，有的错在 facts 与产物对不上，
只给 l3 造不出来（比如"当事人表里没配偶，却给 F8 挂了映射"）。

跑法：
    python negative_test_l3.py --facts 06_facts.json --l3 07b_l3.json
"""

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_l3 as cl  # noqa: E402
from l3_nodes import ELEMENT_IDS  # noqa: E402


# --------------------------------------------------------------------------
# 构造器：每个函数改一处，返回改了什么
# --------------------------------------------------------------------------
def invent_element(l3, facts):
    """模型自创一个要件：把 F1 改成「借贷关系成立」。"""
    for m in l3["mappings"]:
        if m["element"] == "F1":
            m["element"] = "借贷关系成立"
            return "E%s 的要件改成自由文本「借贷关系成立」" % m["evidence_id"][1:]
    return None


def drop_bridge(l3, facts):
    """间接档把桥抽空。"""
    for m in l3["mappings"]:
        if m["grade"] == "间接":
            m["bridge"] = ""
            return "%s→%s 的桥抽空" % (m["evidence_id"], m["element"])
    return None


def banal_bridge(l3, facts):
    """桥写成空话。"""
    for m in l3["mappings"]:
        if m["grade"] == "间接":
            m["bridge"] = "综上，该证据足以证明。"
            return "桥改成「综上，该证据足以证明」"
    return None


def fake_ref(l3, facts):
    """要素出处编一个不存在的 ref。"""
    l3["keys"][0]["ref"] = "R999"
    return "第一条要素的出处改成 R999（不存在）"


def drop_classification(l3, facts):
    """有一份证据没归类。"""
    eid = l3["classifications"][0]["evidence_id"]
    l3["classifications"] = l3["classifications"][1:]
    return "%s 从证据种类表里删掉" % eid


def rule90_no_case(l3, facts):
    """判了「不能单独」却不写第 90 条哪一项。"""
    for a in l3["admissibility"]:
        if a["state"] == "corroboration_required":
            a["rule90_case"] = None
            return "%s 判了不能单独，事由清空" % a["evidence_id"]
    return None


def flip_against(l3, facts):
    """把反驳证据说成支撑证据 —— 这是最危险的一种错。"""
    for m in l3["mappings"]:
        if m.get("polarity") == "against" and m["evidence_id"] == "E16":
            m["polarity"] = "support"
            return "E16（结清收条）的方向从 against 改成 support"
    return None


def drop_conflict(l3, facts):
    """删掉一条要素，让金额冲突消失。"""
    before = len(l3["keys"])
    l3["keys"] = [k for k in l3["keys"]
                  if not (k["evidence_id"] == "E02" and k["k_id"] == "K1")]
    return "删掉 E02 的金额要素（%d → %d 条），L1 的 30 万/28.5 万冲突随之消失" % (
        before, len(l3["keys"]))


def drop_conditional_mapping(l3, facts):
    """当事人表里有配偶，却没人给她映射任何要件。

    这一例针对 scope 判据：F8 只在配偶被列为被告时才进分母。
    激活了却零映射，说明漏了——人都在庭上了，不可能"确实没证据"。
    """
    before = len(l3["mappings"])
    l3["mappings"] = [m for m in l3["mappings"] if m["element"] != "F8"]
    n = before - len(l3["mappings"])
    if n == 0:
        return None
    return "删掉 F8 的 %d 条映射（当事人表里的配偶仍是本诉被告）" % n


def map_without_scope(l3, facts):
    """当事人表里没有配偶，映射却挂着 —— 等于替原告加了一项诉请。

    这一例只有同时改 facts 才造得出来：光删映射没用，得让激活条件不成立。
    """
    n = len([m for m in l3["mappings"] if m["element"] == "F8"])
    if n == 0:
        return None
    facts["parties"] = [p for p in facts.get("parties", [])
                        if "配偶" not in str(p.get("substantive_role") or "")]
    for c in facts.get("claims", []):
        if "共同债务" in str(c.get("item") or ""):
            c["item"] = "借款本金"
    return "配偶从当事人表里删掉，映射里仍有 %d 条指向 F8" % n


def map_joint_without_claim(l3, facts):
    """原告没要「连带」，却给 F11 挂了映射 —— 越界。

    这一例同时改两边才造得出来：光加映射不够，得让激活条件不成立。
    joint_guarantee_claimed 只看诉请文本里有没有「连带」，
    所以把诉请里的这个词删掉，两项保证要件就退出分母。
    """
    if not any(m["element"] == "F11" for m in l3["mappings"]):
        l3["mappings"].append({"evidence_id": "E05", "element": "F11", "grade": "直接",
                               "polarity": "support", "bridge": "",
                               "reason": "（负例构造）声称借条约定了连带责任保证"})
    for c in facts.get("claims", []):
        item = str(c.get("item") or "")
        if "连带" in item:
            c["item"] = item.replace("连带责任", "责任").replace("连带", "")
    return "诉请里删掉「连带」，映射里仍给 F11 挂了一条"


def mortgage_as_guarantee(l3, facts):
    """把抵押当成保证 —— 保证这一路应整体退出分母。

    判据若写成 `bool(secs)`，担保清单非空就激活保证责任与保证期间。
    卷里出现一笔抵押，F9–F12 就凭空进了分母。这一例就是把 S1 改成抵押。
    """
    for s in facts.get("securities", []):
        s["type"] = "抵押"
    for p in facts.get("parties", []):
        if "保证" in str(p.get("substantive_role") or ""):
            p["substantive_role"] = "抵押人"
    return "担保方式改成抵押、保证人改成抵押人"


# ── 五类负例 ────────────────────────────────────────────────────────────
def revocation_unmapped(l3, facts):
    """被告提了撤销抗辩，F14／F15 却一条映射都没有。

    这是新 scope 最容易失效的方向：撤销抗辩写在答辩状里，而 facts 的
    当事人表和诉请都不一定体现。程序只能靠 defenses／证明对象里的
    「欺诈／胁迫／撤销」去认。认出来了却不给它映射，就是漏。
    """
    facts.setdefault("defenses", []).append(
        {"defense_id": "D1", "item": "主张受欺诈，请求撤销该笔借款合同"})
    n = len([m for m in l3["mappings"] if m["element"] in ("F14", "F15")])
    l3["mappings"] = [m for m in l3["mappings"] if m["element"] not in ("F14", "F15")]
    l3["mapping_waivers"] = [w for w in l3.get("mapping_waivers", [])
                            if w.get("element") not in ("F14", "F15")]
    return "答辩里加入撤销抗辩；F14／F15 映射 %d 条，全删" % n


def map_revocation_without_claim(l3, facts):
    """没人主张撤销，却给 F14 挂了映射 —— 越界。

    撤销是形成权，必须当事人主张。卷里没有撤销抗辩，映射里却有
    「不存在可撤销事由」，等于替被告提起了一个他没提的抗辩。
    """
    facts.pop("defenses", None)
    if any(m["element"] == "F14" for m in l3["mappings"]):
        return None
    l3["mappings"].append({"evidence_id": "E05", "element": "F14", "grade": "直接",
                           "polarity": "support", "bridge": "",
                           "reason": "（负例构造）声称已审查不存在可撤销事由"})
    return "无人主张撤销，映射里仍给 F14 挂了一条"


def multi_guarantor_unmapped(l3, facts):
    """同一笔借款有两个保证人，F20 却零映射。

    699 条的前提是"同一债务两个以上保证人"。多一个人，就多一层
    「份额怎么约定」的问题——没约定时债权人可以找任一个要全额，
    这也是原告要举证的事实（有几个人、有没有约定份额）。
    """
    secs = facts.get("securities", [])
    if not secs:
        return None
    secs.append({"sec_id": "S2", "loan_id": secs[0].get("loan_id"), "type": "保证",
                 "guarantor_party_id": "P5", "mode_stated": None,
                 "period_stated": None, "note": "（负例构造）第二个保证人",
                 "ref": secs[0].get("ref")})
    l3["mappings"] = [m for m in l3["mappings"] if m["element"] != "F20"]
    return "同一笔借款加第二个保证人；F20 零映射"


def thin_waiver(l3, facts):
    """把要件级弃映射的理由改成一句空话。

    要件级弃映射开了口子，防线的第一道就是理由不能是空话。
    这一例把 F19 的理由换成「本案无需举证」——若不报，任何人都能用一句话
    把任意要件从分母里摘掉，支撑率立刻好看。
    """
    for w in l3.get("mapping_waivers", []):
        if w.get("element") == "F19":
            old = w.get("reason") or ""
            w["reason"] = "本案无需举证"
            return "%s 的弃映射理由从 %d 字改成「本案无需举证」" % (
                w["element"], len(old))
    return None


def joinder_unmapped(l3, facts):
    """原告主张第三人加入债务，F16 却零映射。

    债务加入与保证在实务里极难分。担保解释 36 条第 3 款把推定方向定在
    保证一侧，所以原告要主张"加入"，必须拿出明确的意思表示——拿不出，
    就只能按保证处理，责任范围窄得多。这一项零映射是原告真正的缺口。
    """
    facts.setdefault("claims", []).append(
        {"claim_id": "C9", "by": "原告", "kind": "本诉", "amount": None,
         "item": "被告四加入债务，应与借款人共同偿还 40 万项下本息",
         "calc": None, "ref": None, "stated_in": None})
    l3["mappings"] = [m for m in l3["mappings"] if m["element"] != "F16"]
    return "诉请加入「第三人加入债务、共同偿还」；F16 零映射"


CASES = [
    # (编号, 名称, 构造, 预期结果说明)
    ("N1", "自创要件节点", invent_element, "L02 必须抓到；且下游 floor 应整体失准"),
    ("N2", "间接档不写桥", drop_bridge, "L07 必须抓到"),
    ("N3", "桥写成空话", banal_bridge, "L07 必须抓到"),
    ("N4", "要素出处编造", fake_ref, "L06 必须抓到"),
    ("N5", "证据未归类", drop_classification, "L04 必须抓到"),
    ("N6", "第 90 条无事由", rule90_no_case, "L08 必须抓到"),
    ("N7", "反驳当支撑", flip_against, "形式查不出——但 F5 的下限必须变"),
    ("N8", "要素漏抽", drop_conflict, "冲突组数必须减少"),
    ("N9", "激活了却零映射", drop_conditional_mapping, "L11 必须抓到（另带 L05／L09）"),
    ("N10", "越界映射", map_without_scope, "L11 必须抓到；F8 应转为「不适用」"),
    ("N11", "没主张连带却映射", map_joint_without_claim,
     "L11 必须抓到；F11／F12 应转为「不适用」"),
    ("N12", "抵押当成保证", mortgage_as_guarantee,
     "适用范围应变（保证四要件退出分母）——判据修复靠这一例守住"),
    ("N13", "撤销抗辩零映射", revocation_unmapped,
     "L11 必须抓到；F14／F15 应被激活且报缺口"),
    ("N14", "没主张撤销却映射", map_revocation_without_claim,
     "L11 必须抓到；F14 应转为「不适用」"),
    ("N15", "共同保证零映射", multi_guarantor_unmapped,
     "L11 必须抓到；F20 应被激活且报缺口"),
    ("N16", "弃映射写空话", thin_waiver,
     "L12 必须抓到——这是要件级弃映射的唯一防线"),
    ("N17", "债务加入零映射", joinder_unmapped,
     "L11 必须抓到；F16 应被激活且报缺口"),
]


def issue_sig(i):
    """一条问题的签名。只比 code 不够：基线里可能已经有同一个 code。

    基线上本来就挂着 F11／F12 的缺口（L09／L11），
    若只比"出现了哪些 code"，N9／N10 造出来的 L11 会被当成旧问题，
    于是显示"形式没报错"，把校验器实际抓住的东西藏掉。
    """
    return (i.get("code"), str(i.get("where")), str(i.get("value")))


def summarize(res):
    return {
        "issues": len(res["issues"]),
        "counts": res.get("counts", {}),
        "codes": sorted({i["code"] for i in res["issues"]}),
        "sigs": {issue_sig(i) for i in res["issues"]},
        "conflicts": len(res["conflicts"]),
        "floors": {f: res["floors"][f]["floor"] for f in ELEMENT_IDS},
        "scopes": res.get("scopes", {}),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    base = json.loads(Path(args.l3).read_text(encoding="utf-8"))
    b = summarize(cl.run(facts, base))

    print("基线：结构错误 %d 处、案情缺口 %d 处，候选争点 %d 组"
          % (b["counts"].get("error", 0), b["counts"].get("gap", 0), b["conflicts"]))
    print()
    print("%-4s %-16s %-8s %s" % ("编号", "构造", "结果", "说明"))
    print("-" * 84)

    rows = []
    for cid, name, mut, expect in CASES:
        l3 = copy.deepcopy(base)
        # facts 也要单独复制：改 facts 的构造器（N10）会污染后面几例
        f = copy.deepcopy(facts)
        what = mut(l3, f)
        if not what:
            rows.append({"id": cid, "name": name, "status": "skip",
                         "detail": "当前数据里没有可改的目标"})
            print("%-4s %-16s %-8s %s" % (cid, name, "跳过", "无可改目标"))
            continue

        res = cl.run(f, l3)
        r = summarize(res)
        new_issues = [i for i in res["issues"] if issue_sig(i) not in b["sigs"]]
        new_codes = sorted({i["code"] for i in new_issues})
        changed_floor = [fid for fid in ELEMENT_IDS if r["floors"][fid] != b["floors"][fid]]
        changed_conf = r["conflicts"] != b["conflicts"]
        changed_scope = r["scopes"] != b["scopes"]

        if new_codes:
            status = "抓到"
            detail = "新增 %s；%s" % ("/".join(new_codes), what)
        elif changed_floor:
            status = "抓住（间接）"
            detail = "形式没报错，但 %s 的下限变了；%s" % ("、".join(changed_floor), what)
        elif changed_conf:
            status = "抓住（间接）"
            detail = "冲突组数 %d → %d；%s" % (b["conflicts"], r["conflicts"], what)
        elif changed_scope:
            status = "抓住（间接）"
            detail = "适用范围变了（%s）；%s" % (changed_scope, what)
        else:
            status = "放过"
            detail = "形式与结论都没变；%s" % what

        rows.append({"id": cid, "name": name, "status": status,
                     "detail": detail, "expect": expect})
        print("%-4s %-16s %-8s %s" % (cid, name, status, detail[:58]))

    n_direct = sum(1 for r in rows if r["status"] == "抓到")
    n_indirect = sum(1 for r in rows if r["status"].startswith("抓住"))
    n_pass = sum(1 for r in rows if r["status"] == "放过")
    print("-" * 84)
    # 注意：间接抓住也算抓到。旧写法只数以"抓到"开头的，会把间接那几例漏掉——
    # 于是出现"共 8 例抓到 6"这种对不上的汇总，恰好掩盖了校验器的有效部分。
    print("共 %d 例：抓住 %d（形式报错 %d／仅结论变化 %d），放过 %d，跳过 %d"
          % (len(rows), n_direct + n_indirect, n_direct, n_indirect, n_pass,
             sum(1 for r in rows if r["status"] == "skip")))

    if n_pass:
        print("\n放过的那几例，说明这条判据程序判不了，只能靠人：")
        for r in rows:
            if r["status"] == "放过":
                print("   %s %s —— %s" % (r["id"], r["name"], r["detail"]))

    if args.json:
        payload = {"baseline": dict(b, sigs=sorted(list(b["sigs"]))), "cases": rows}
        Path(args.json).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
