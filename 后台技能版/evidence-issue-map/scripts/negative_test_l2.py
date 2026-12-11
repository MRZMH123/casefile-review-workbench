# -*- coding: utf-8 -*-
"""L2 校验器的负例测试。

目的不是测产物，是测校验器自己：二十六式已知失败，逐类构造，逐类必须被抓到。
有一类没抓到，说明那一项检查形同虚设——一个恒返回"通过"的检查器
比没有检查器更危险，它会让人以为查过了。

每类做法：拿基线产物深拷贝，只改一处，跑 run()，看对应编号有没有出现。

v2 改动：目标改为按语义定位，不再写死案例三的编号。
原版把 P13／CMP016／I04／I07／I08／I10 直接写进构造代码，换一份卷宗
（案例二就没有 I07／I10 这两个编号）会抛 AttributeError 直接崩，
负例测试整段跑不起来——校验器失去了唯一的证伪手段。
现在每式先找「符合该形态的目标」，找不到就记为「跳过」，并说明为什么跳过；
跳过的式数与没抓到分开报，避免把「构造不出来」混成「抓到了」。
"""

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_l2  # noqa: E402


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def codes(res):
    return [i["code"] for i in res["issues"]]


def first(seq, pred):
    for x in seq or []:
        if pred(x):
            return x
    return None


def num_props(l2):
    """金额／利率型命题：值是数字的，才谈得上「复合值」这一类错。"""
    out = []
    for p in l2["propositions"]:
        pred = check_l2.PREDICATE_MAP.get(p.get("predicate")) or {}
        if pred.get("value_type") in ("amount", "rate"):
            out.append(p)
    return out


def open_issue(l2):
    return first(l2["issues"], lambda i: i.get("status") == "open") or (
        l2["issues"][0] if l2["issues"] else None)


def cases(base_l2, base_res, facts, l3):
    out = []

    def add(cid, name, obj, expect):
        """obj 为 None 表示本卷没有该类目标，记跳过，不塞一条假负例。"""
        out.append((cid, name, obj, expect))

    cmps = base_res.get("comparisons") or []
    vmap = {v.get("cmp_id"): v for v in (base_l2.get("verdicts") or [])}

    # N01 复合值：金额里带括注，程序比不了
    d = copy.deepcopy(base_l2)
    p = first(d["propositions"], lambda x: x in num_props(d))
    if p is not None:
        p["value"] = "%s（现金）" % p["value"]
    add("N01", "金额写成复合陈述", d if p is not None else None, "C03")

    # N02 谓词越界
    d = copy.deepcopy(base_l2)
    if d["propositions"]:
        d["propositions"][0]["predicate"] = "loan.relationship"
    add("N02", "谓词不在 P 闭集", d if d["propositions"] else None, "C02")

    # N03 主语自造
    d = copy.deepcopy(base_l2)
    if d["propositions"]:
        d["propositions"][0]["subject"] = "loan.L99"
    add("N03", "引用不存在的借款编号", d if d["propositions"] else None, "C01")

    # N04 出处编造
    d = copy.deepcopy(base_l2)
    if d["propositions"]:
        d["propositions"][0]["ref"] = "R999"
    add("N04", "出处查不到", d if d["propositions"] else None, "C04")

    # N05 不相容未裁定
    c = first(cmps, lambda x: x.get("result") == "incompatible")
    d = copy.deepcopy(base_l2)
    if c is not None:
        d["verdicts"] = [v for v in d["verdicts"] if v.get("cmp_id") != c["cmp_id"]]
    add("N05", "真冲突没有裁定", d if c is not None else None, "C05")

    # N06 真冲突没有争点接住
    real_cids = {cid for cid, v in vmap.items()
                 if v.get("verdict") in (check_l2.VERDICT_REAL,
                                         check_l2.VERDICT_SAME_SOURCE)}
    hit_issue = first(base_l2["issues"],
                      lambda i: i.get("status") == "open"
                      and set(i.get("cmp_ids") or []) & real_cids)
    d = copy.deepcopy(base_l2)
    if hit_issue is not None:
        d["issues"] = [i for i in d["issues"]
                       if i.get("issue_id") != hit_issue.get("issue_id")]
    add("N06", "真冲突未落争点", d if hit_issue is not None else None, "C06")

    # N07 单方命题当争点
    it0 = open_issue(base_l2)
    d = copy.deepcopy(base_l2)
    if it0 is not None:
        t = first(d["issues"], lambda i: i.get("issue_id") == it0.get("issue_id"))
        t["prop_ids"] = (t.get("prop_ids") or [])[:1]
    add("N07", "争点只挂一条命题", d if it0 is not None else None, "C06")

    # N08 定性问题写成举证问题
    ch = first(base_l2["issues"], lambda i: i.get("kind") == "characterization"
               and i.get("resolution_path") != "evidence")
    d = copy.deepcopy(base_l2)
    if ch is not None:
        first(d["issues"], lambda i: i.get("issue_id") == ch["issue_id"])[
            "resolution_path"] = "evidence"
    add("N08", "定性争点标成举证解决", d if ch is not None else None, "C09")

    # N09 部分自认整条挂开
    part_cids = {c["cmp_id"] for c in cmps if c.get("result") == "partial"}
    pa = first(base_l2["issues"],
               lambda i: i.get("status") == "open"
               and set(i.get("cmp_ids") or []) & part_cids)
    d = copy.deepcopy(base_l2)
    if pa is not None:
        t = first(d["issues"], lambda i: i.get("issue_id") == pa["issue_id"])
        t.pop("admitted_part", None)
        t.pop("disputed_part", None)
    add("N09", "部分自认未拆已认与争议", d if pa is not None else None, "C07")

    # N10 同源异读误标：出处不同却写同源
    diff_src = first(cmps, lambda x: x.get("result") == "incompatible"
                     and not x.get("same_source")
                     and (vmap.get(x.get("cmp_id")) or {}).get("verdict")
                     == check_l2.VERDICT_REAL)
    d = copy.deepcopy(base_l2)
    if diff_src is not None:
        for v in d["verdicts"]:
            if v.get("cmp_id") == diff_src["cmp_id"]:
                v["verdict"] = check_l2.VERDICT_SAME_SOURCE
    add("N10", "出处不同却判同源异读", d if diff_src is not None else None, "C05")

    # N11 争点未挂要件
    it0 = open_issue(base_l2)
    d = copy.deepcopy(base_l2)
    if it0 is not None:
        first(d["issues"], lambda i: i.get("issue_id") == it0["issue_id"]).pop("element", None)
    add("N11", "争点没有挂要件", d if it0 is not None else None, "C10")

    # N12 跨层不一致：把一个争点挂到证据层已判「无需举证」的要件上。
    # 目标要件由 L3 的 floors 现算：只有 floor=无需举证且 origin 是
    # not_asserted／element_waiver 的，挂上去才会与本层结论对不上。
    waive_f = None
    for f, fl in (l3 or {}).get("floors", {}).items():
        if fl.get("floor") == "无需举证" and fl.get("origin") in (
                "not_asserted", "element_waiver"):
            waive_f = f
            break
    it0 = open_issue(base_l2)
    d = copy.deepcopy(base_l2)
    if it0 is not None and waive_f:
        first(d["issues"], lambda i: i.get("issue_id") == it0["issue_id"])["element"] = waive_f
    add("N12", "争点挂到无需举证的待证事实", d if (it0 and waive_f) else None, "C08")

    # N13 举证责任缺失
    it0 = open_issue(base_l2)
    d = copy.deepcopy(base_l2)
    if it0 is not None:
        first(d["issues"], lambda i: i.get("issue_id") == it0["issue_id"]).pop("burden_on", None)
    add("N13", "争点没有写谁举证", d if it0 is not None else None, "C11")

    # N14 举证责任压错人：找一条依法归出借人（plaintiff）的争点，压给被告
    dft = first(facts.get("parties") or [],
                lambda x: any("被告" in str(r) for r in (x.get("procedural_roles") or [])))
    pmap = {p.get("prop_id"): p.get("predicate") for p in base_l2["propositions"]}
    pl_by_pred = first(base_l2["issues"],
                       lambda i: any(check_l2.BURDEN_BY_PREDICATE.get(
                           pmap.get(pid) or "", "") == check_l2.BURDEN_PLAINTIFF
                           for pid in (i.get("prop_ids") or [])))
    d = copy.deepcopy(base_l2)
    if pl_by_pred is not None and dft is not None:
        first(d["issues"], lambda i: i.get("issue_id") == pl_by_pred["issue_id"])[
            "burden_on"] = dft["party_id"]
    add("N14", "交付事实的举证责任压给被告",
        d if (pl_by_pred is not None and dft is not None) else None, "C11")

    # N15 失败语义与举证责任矛盾：法院依职权却判「可补证」
    court_it = first(base_l2["issues"], lambda i: i.get("burden_on") == check_l2.BURDEN_COURT_ON)
    d = copy.deepcopy(base_l2)
    if court_it is not None:
        t = first(d["issues"], lambda i: i.get("issue_id") == court_it["issue_id"])
        t["failure_mode"] = "strengthen"
        t["strengthen_note"] = "补交抵充约定的书面材料"
    add("N15", "法院依职权却写了可补证", d if court_it is not None else None, "C12")

    # N16 判「补不上」却不说为什么补不上
    unc = first(base_l2["issues"], lambda i: i.get("failure_mode") == "unclear")
    d = copy.deepcopy(base_l2)
    if unc is not None:
        first(d["issues"], lambda i: i.get("issue_id") == unc["issue_id"]).pop("exhaust_note", None)
    add("N16", "真伪不明不写穷尽理由", d if unc is not None else None, "C12")

    # N17 否认只表态，不落到取值
    dn = first(d["propositions"], lambda x: x.get("posture") == "deny")
    d = copy.deepcopy(base_l2)
    if dn is not None:
        first(d["propositions"], lambda x: x.get("prop_id") == dn["prop_id"])["value"] = "不予认可"
    add("N17", "否认写成「不予认可」", d if dn is not None else None, "C13")

    # N18 涉身份关系却按普通自认处理
    adm_it = first(base_l2["issues"],
                   lambda i: i.get("admission_exception") not in (None, "none"))
    d = copy.deepcopy(base_l2)
    if adm_it is not None:
        first(d["issues"], lambda i: i.get("issue_id") == adm_it["issue_id"])[
            "admission_exception"] = "none"
    add("N18", "夫妻共同债务未标自认例外", d if adm_it is not None else None, "C14")

    # N19 结论位越出闭集
    it0 = open_issue(base_l2)
    d = copy.deepcopy(base_l2)
    if it0 is not None:
        first(d["issues"], lambda i: i.get("issue_id") == it0["issue_id"])[
            "conclusion_slot"] = "damages"
    add("N19", "结论位不在闭集", d if it0 is not None else None, "C15")

    # N20 法律推定没有依据
    legal = first(base_l2["issues"], lambda i: i.get("presumption") == "legal")
    d = copy.deepcopy(base_l2)
    if legal is not None:
        first(d["issues"], lambda i: i.get("issue_id") == legal["issue_id"]).pop(
            "presumption_basis", None)
    add("N20", "法律推定不写依据", d if legal is not None else None, "C16")

    # N21 程序事项类型越界
    d = copy.deepcopy(base_l2)
    has_pm = bool(d.get("procedural_matters"))
    if has_pm:
        d["procedural_matters"][0]["type"] = "retrial"
    add("N21", "程序事项类型不在闭集", d if has_pm else None, "C17")

    # N22 印证独立性标错：一方自认不能算独立来源
    corr = first(base_l2.get("corroborations") or [],
                 lambda c: not c.get("independent"))
    d = copy.deepcopy(base_l2)
    if corr is not None:
        idx = d["corroborations"].index(corr)
        d["corroborations"][idx]["independent"] = True
    add("N22", "把自认标成独立印证", d if corr is not None else None, "C18")

    # N23 写出审查范围：把「到庭情况」当成程序事项
    d = copy.deepcopy(base_l2)
    d.setdefault("procedural_matters", []).append(
        {"item_id": "M99", "type": "other", "status": "todo", "ref": None,
         "why": "卷内无庭审笔录，各当事人是否到庭、有无缺席未载，须核"})
    add("N23", "程序事项写到庭情况", d, "C17")

    # N24 三性审查漏了一份证据
    d = copy.deepcopy(base_l2)
    has_rev = bool(d.get("admissibility_review"))
    if has_rev:
        first_e = d["admissibility_review"][0]["evidence_id"]
        d["admissibility_review"] = [r for r in d["admissibility_review"]
                                     if r["evidence_id"] != first_e]
    add("N24", "漏一份证据的三性审查", d if has_rev else None, "C19")

    # N25 真实性有争议却没挂争点也没说明
    d = copy.deepcopy(base_l2)
    if has_rev:
        d["admissibility_review"][0]["authenticity"] = {"status": "disputed"}
    add("N25", "真实性有争议未挂争点", d if has_rev else None, "C19")

    # N26 合法性标应排除却事由为无
    d = copy.deepcopy(base_l2)
    if has_rev:
        d["admissibility_review"][0]["legality"] = {"status": "inadmissible",
                                                    "ground": "none"}
    add("N26", "合法性应排除却事由为无", d if has_rev else None, "C19")

    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", default="")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    facts = load(args.facts)
    l2 = load(args.l2)
    l3 = load(args.l3) if args.l3 else None
    base_res = check_l2.run(facts, l2, l3)
    base_codes = codes(base_res)

    rows, skipped = [], []
    n_ok = 0
    for cid, name, mutated, expect in cases(l2, base_res, facts, l3):
        if mutated is None:
            skipped.append((cid, name, expect))
            continue
        res = check_l2.run(facts, mutated, l3)
        got = codes(res)
        before = base_codes.count(expect)
        after = got.count(expect)
        hit = after > before
        if hit:
            n_ok += 1
        rows.append({"case": cid, "name": name, "expect": expect,
                     "before": before, "after": after, "caught": hit})

    print("%-5s %-26s %-5s %-6s %-6s %s"
          % ("编号", "构造的错", "该抓", "改前", "改后", "结果"))
    print("-" * 78)
    for r in rows:
        print("%-5s %-26s %-5s %-6d %-6d %s"
              % (r["case"], r["name"], r["expect"], r["before"], r["after"],
                 "抓到" if r["caught"] else "**漏了**"))
    print("-" * 78)
    print("%d/%d 类被抓到" % (n_ok, len(rows)))
    if skipped:
        print("跳过 %d 类（本卷没有该类目标，构造不出来，不算漏抓）：" % len(skipped))
        for cid, name, expect in skipped:
            print("    %s %s（缺 %s 类形态）" % (cid, name, expect))
    if n_ok < len(rows):
        print("有类别没抓到：那一项检查等于没有，改完校验器要重跑本测试。")
    else:
        print("全部抓到。校验器自身可证伪。")

    if args.json:
        Path(args.json).write_text(json.dumps(
            {"cases": rows, "caught": n_ok, "total": len(rows),
             "skipped": [{"case": c, "name": n, "expect": e} for c, n, e in skipped]},
            ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if n_ok == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
