#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L3 过程文件生成器。

校验器（check_l3.py）回答"产物对不对"；这个脚本回答另一个问题：
**报告里每一句话是从哪来的，别人能不能自己核一遍。**

产出三份，默认写进 09_checks/：

  l3_targets.json    待核清单。先把"该核什么"按闭集列全（26 份证据、21 项要件、
                     弃映射），再逐条填"查了没、查到什么"。清单由程序按 l3_nodes
                     生成，不是模型回忆出来的——漏查就空在那儿，看得见。
  l3_trace.json      逐条溯源。一条映射一行：哪份证据（证据号、文书、页码、载体、
                     卷内原载的证明对象）→ 指向哪个要件 → 档位、方向、理由 →
                     这一行触发了哪些校验规则、结论是什么。
  l3_coverage.json   覆盖与定位。卷宗哪些页有证据落点、哪些没有；26 份证据各归什么
                     种类、能不能单独用；21 项要件各是什么结论；九个 scope 为什么开
                     为什么关；以及页码三处（证据条目／载体／出处）对不上的清单。

三份都带 _meta（含输入 sha256）。上游改一个字这里就对不上——时间戳只证明什么时候
写的，哈希能证明依据哪一版写的，跟 stamp.py 同一套口径。

为什么页码要三处对照：卷里同一条证据有三个页码来源——证据清单条目写一页、载体登记
写一页、正文引用（refs）落在某一页。三者不一致时，报告里"第 17 页"这句话就可能指错
地方。程序不替人裁决哪个对，只把三处并排列出来，落在 coverage 的 location 段。

用法：
  python gen_l3_trace.py --facts 06_facts.json --l3 07b_l3.json --out-dir 09_checks
"""

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from l3_nodes import (  # noqa: E402
    ELEMENT_IDS, ELEMENT_MAP, GRADES, SCOPE_LABEL, TYPE_MAP,
)
import check_l3 as C  # noqa: E402


# --------------------------------------------------------------------------
# 基础
# --------------------------------------------------------------------------
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _meta(facts_path, l3_path, note=""):
    m = {
        "generator": "gen_l3_trace.py",
        "producer": "program",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inputs": [
            {"path": Path(facts_path).name, "sha256": sha256(facts_path)},
            {"path": Path(l3_path).name, "sha256": sha256(l3_path)},
        ],
        "closed_set_source": "scripts/l3_nodes.py",
        "rule_version": "L3-R3",
    }
    if note:
        m["note"] = note
    return m


def _doc_name(facts):
    return {d.get("doc_id"): d.get("name") or d.get("doc_type") or "" for d in facts.get("documents", []) or []}


def _carrier_by_doc(facts):
    out = {}
    for c in facts.get("carriers", []) or []:
        out.setdefault(c.get("doc_id"), c)
    return out


def _ref_pages(facts):
    """每份文书在正文里被引用到的页码。用来核证据条目的页码有没有落点。"""
    out = defaultdict(set)
    for r in facts.get("refs", []) or []:
        if r.get("doc_id") and r.get("page"):
            out[r["doc_id"]].add(int(r["page"]))
    return out


def _evidence_meta(facts):
    docs = _doc_name(facts)
    cars = _carrier_by_doc(facts)
    rp = _ref_pages(facts)
    out = {}
    for e in facts.get("evidence_items", []) or []:
        did = e.get("doc_id")
        car = cars.get(did) or {}
        out[e.get("evidence_id")] = {
            "evidence_no": e.get("evidence_no") or "",
            "doc_id": did,
            "doc_name": docs.get(did, ""),
            "page": e.get("page"),
            "carrier_page": car.get("page"),
            "carrier_type": car.get("carrier_type") or "",
            "ref_pages": sorted(rp.get(did, [])),
            "prove_object_stated": e.get("prove_object_stated") or "",
            "note": e.get("note") or "",
        }
    return out


# --------------------------------------------------------------------------
# 页码定位核验：证据条目页 / 载体页 / 出处页 三处对照
# --------------------------------------------------------------------------
def locate(meta):
    """判"能不能核"，不是判"三个数字必须相等"。

    一份两页的鉴定意见，证据条目记第 33 页、载体记第 32 页、正文引用落在 32、33——
    三个数字不同，但都在该文书实际占的页里，这就是一致。真正要抓的是：
    **证据条目写的页码，在这份文书的正文里找不到任何落点。** 那种情况下报告里
    写「见第 30 页」就指不到东西，人翻到那一页只会看见别的内容。
    """
    page, cpage, refs = meta["page"], meta["carrier_page"], meta["ref_pages"]
    if cpage is None and not refs:
        return "无从核对", "该文书无载体登记、也无正文引用，页码无法互相印证"

    def ok(p):
        return p is None or not refs or p in refs

    if ok(page) and ok(cpage):
        if page == cpage:
            return "一致", "证据条目、载体、出处同为第 %s 页" % page
        return "一致", "该文书占第 %s 页，证据条目与载体分别落在其中的第 %s、%s 页" % (
            "、".join(str(x) for x in refs) or page, page, cpage)

    # 说清是哪一处掉队，别把三个数字一起倒出来——读的人要自己找哪个不一样
    ref_txt = "、".join(str(x) for x in refs)
    if page == cpage and not ok(page):
        return "待核", ("证据条目与载体同记第 %s 页，正文引用落在第 %s 页"
                        "（需核对是跨页登记，还是页数记错）" % (page, ref_txt))
    bad = []
    if not ok(page):
        bad.append("证据条目记第 %s 页，正文引用落在第 %s 页" % (page, ref_txt))
    if not ok(cpage):
        bad.append("载体记第 %s 页，正文引用落在第 %s 页" % (cpage, ref_txt))
    return "待核", "；".join(bad) + "（需核对是跨页登记，还是页数记错）"


def location_rows(facts):
    em = _evidence_meta(facts)
    rows = []
    for eid in [e.get("evidence_id") for e in facts.get("evidence_items", []) or []]:
        m = em[eid]
        status, detail = locate(m)
        rows.append({
            "evidence_id": eid,
            "evidence_no": m["evidence_no"],
            "doc_id": m["doc_id"],
            "doc_name": m["doc_name"],
            "evidence_page": m["page"],
            "carrier_page": m["carrier_page"],
            "ref_pages": m["ref_pages"],
            "status": status,
            "detail": detail,
        })
    return rows


# --------------------------------------------------------------------------
# 一、待核清单
# --------------------------------------------------------------------------
def build_targets(facts, l3, res):
    em = _evidence_meta(facts)
    cls = {c.get("evidence_id"): c for c in l3.get("classifications", []) or []}
    adm = {a.get("evidence_id"): a for a in l3.get("admissibility", []) or []}
    maps = l3.get("mappings", []) or []
    waivers = l3.get("mapping_waivers", []) or []

    by_ev = defaultdict(list)
    for m in maps:
        by_ev[m.get("evidence_id")].append(m.get("element"))
    waived_ev = {w.get("evidence_id") for w in waivers if w.get("evidence_id")}

    # 证据侧的清单：每份证据要回答两个问题——归哪一类、能不能单独用
    ev_targets = []
    for eid, m in em.items():
        c = cls.get(eid)
        a = adm.get(eid) or {}
        tname = TYPE_MAP.get(c.get("type"), {}).get("name") if c else None
        if not c:
            status, answer = "未答", "没有归类"
        else:
            status = "已答"
            answer = "%s（%s）" % (tname, c.get("type")) if tname else c.get("type")
            if c.get("sub"):
                answer += "·%s" % c["sub"]
        ev_targets.append({
            "key": eid,
            "kind": "evidence",
            "question": "%s（%s，第 %s 页）归入哪一种法定证据种类？能不能单独认定？"
                        % (m["evidence_no"] or eid, m["doc_name"] or m["doc_id"],
                           m["page"] if m["page"] is not None else "?"),
            "status": status,
            "answer": answer,
            "admissibility": a.get("state") or "未判",
            "rule90_case": a.get("rule90_case"),
            "mapped_to": sorted(set(by_ev.get(eid, []))),
            "waived": eid in waived_ev,
        })

    # 要件侧的清单：21 项全列，不因为"不适用"就不写——不写就看不出来它被想过
    issues_by = defaultdict(list)
    for it in res["issues"]:
        issues_by[it["where"]].append(it)

    floor = res["floors"]
    elem_targets = []
    for f in ELEMENT_IDS:
        rec = floor[f]
        meta = ELEMENT_MAP[f]
        elem_targets.append({
            "key": f,
            "kind": "element",
            "question": "「%s」——谁举证？卷里有没有？能不能单独认定？" % meta["name"],
            "in_scope": bool(rec["applicable"]),
            "scope": meta.get("scope"),
            "scope_label": SCOPE_LABEL.get(meta.get("scope"), ""),
            "burden": meta["burden"],
            "standard": meta.get("standard") or "—",
            "status": rec["floor"],
            "origin": rec["origin"],
            "n_support": sum(1 for x in maps
                             if x.get("element") == f and (x.get("polarity") or "support") == "support"),
            "n_against": len(rec["against"]),
            "answer": rec["reason"],
            "answered_by": "compute_floor",
            "checks_fired": sorted({i["code"] for i in issues_by.get(f, [])}),
        })

    waiver_targets = []
    for i, w in enumerate(waivers, 1):
        waiver_targets.append({
            "key": "W%02d" % i,
            "kind": "waiver",
            "question": "第 %d 条弃映射指向谁？理由够不够长？" % i,
            "evidence_id": w.get("evidence_id"),
            "element": w.get("element"),
            "reason_len": len(str(w.get("reason") or "")),
            "status": "已登记",
        })

    return {
        "_meta": _meta(facts["_path"], l3["_path"],
                       "待核清单。程序按闭集生成应核项，再逐条填结果；"
                       "空着的就是没查。"),
        "evidence_targets": ev_targets,
        "element_targets": elem_targets,
        "waiver_targets": waiver_targets,
        "summary": {
            "evidence": {
                "total": len(ev_targets),
                "answered": sum(1 for x in ev_targets if x["status"] == "已答"),
                "unanswered": [x["key"] for x in ev_targets if x["status"] != "已答"],
            },
            "element": {
                "total": len(elem_targets),
                "in_scope": sum(1 for x in elem_targets if x["in_scope"]),
                "not_in_scope": sum(1 for x in elem_targets if not x["in_scope"]),
                # 支撑不足 ≠ 缺口。F5／F6 命里是否定式命题，"支撑不足"是口径问题，
                # 不是原告没举证。两个名单分开列，免得读的人把口径当缺口。
                "not_sufficient": [x["key"] for x in elem_targets
                                   if x["status"] == "支撑不足" and x["in_scope"]],
                "no_evidence": [x["key"] for x in elem_targets
                                if x["origin"] == "empty" and x["in_scope"]],
            },
            "waiver": len(waiver_targets),
        },
    }


# --------------------------------------------------------------------------
# 二、逐条溯源
# --------------------------------------------------------------------------
def build_trace(facts, l3, res):
    em = _evidence_meta(facts)
    cls = {c.get("evidence_id"): c for c in l3.get("classifications", []) or []}
    adm = {a.get("evidence_id"): a for a in l3.get("admissibility", []) or []}
    loc = {r["evidence_id"]: r["status"] for r in location_rows(facts)}

    issues_by = defaultdict(list)
    for it in res["issues"]:
        issues_by[it["where"]].append(it)

    # 管着这一行的校验编号。写全了才叫"可核"：改哪一处会影响哪一行，一眼能对上。
    # L02 要件在闭集内；L07 档位／方向合法、间接必写桥、反驳必写理由；
    # L08 这份证据的能力状态合法（它决定这一行算不算进支撑）。
    RULES_FOR_MAPPING = ["L02", "L07", "L08"]

    rows = []
    for i, m in enumerate(l3.get("mappings", []) or [], 1):
        eid, f = m.get("evidence_id"), m.get("element")
        meta = em.get(eid) or {}
        key = "%s→%s" % (eid, f)
        c = cls.get(eid) or {}
        a = adm.get(eid) or {}
        rows.append({
            "trace_id": "M%02d" % i,
            "evidence_id": eid,
            "evidence_no": meta.get("evidence_no"),
            "doc_id": meta.get("doc_id"),
            "doc_name": meta.get("doc_name"),
            "page": meta.get("page"),
            "carrier_type": meta.get("carrier_type"),
            "prove_object_stated": meta.get("prove_object_stated"),
            "type": c.get("type"),
            "type_name": TYPE_MAP.get(c.get("type"), {}).get("name"),
            "admissibility": a.get("state"),
            "rule90_case": a.get("rule90_case"),
            "element": f,
            "element_name": ELEMENT_MAP.get(f, {}).get("name"),
            "grade": m.get("grade"),
            "polarity": m.get("polarity") or "support",
            "bridge": m.get("bridge") or "",
            "reason": m.get("reason") or "",
            "location": loc.get(eid, "无从核对"),
            "rules": RULES_FOR_MAPPING,
            "issues": [{"code": x["code"], "why": x["why"]} for x in issues_by.get(key, [])],
        })

    waivers = []
    for w in l3.get("mapping_waivers", []) or []:
        eid, f = w.get("evidence_id"), w.get("element")
        waivers.append({
            "target": eid or f,
            "level": "证据级" if eid else "要件级",
            "evidence_id": eid,
            "element": f,
            "element_name": ELEMENT_MAP.get(f, {}).get("name") if f else None,
            "reason": w.get("reason") or "",
            "reason_len": len(str(w.get("reason") or "")),
            "checked_by": "L05" if eid else "L12",
            "issues": [{"code": x["code"], "why": x["why"]}
                       for x in issues_by.get(eid or f, [])],
        })

    return {
        "_meta": _meta(facts["_path"], l3["_path"],
                       "逐条溯源。每一行都能回到卷宗某一页，也能看出哪条规则管着它。"
                       "rules 里的编号对应 SKILL.md 第 6 节的义务表。"),
        "rows": rows,
        "waivers": waivers,
        "summary": {
            "mappings": len(rows),
            "by_polarity": dict(Counter(r["polarity"] for r in rows)),
            "by_grade": dict(Counter(r["grade"] for r in rows)),
            "by_element": dict(Counter(r["element"] for r in rows)),
            "evidence_covered": len({r["evidence_id"] for r in rows}),
            "with_issues": [r["trace_id"] for r in rows if r["issues"]],
        },
    }


# --------------------------------------------------------------------------
# 三、覆盖与定位
# --------------------------------------------------------------------------
def build_coverage(facts, l3, res):
    case = facts.get("case", {}) or {}
    total_pages = int(case.get("page_total") or 0)
    meta_ev = _evidence_meta(facts)

    pages = Counter()
    for m in meta_ev.values():
        if isinstance(m["page"], int):
            pages[m["page"]] += 1
    covered = sorted(pages)
    without = [p for p in range(1, total_pages + 1) if p not in pages] if total_pages else []

    # 文书侧：哪些文书没有对应的证据条目。程序性文书（传票、送达回证）本来就不进证据
    # 清单，所以这里是"列出来给人看"，不是错误。
    ev_docs = {m["doc_id"] for m in meta_ev.values()}
    docs = facts.get("documents", []) or []
    doc_without = [{"doc_id": d.get("doc_id"), "name": d.get("name"),
                    "doc_type": d.get("doc_type")}
                   for d in docs if d.get("doc_id") not in ev_docs]

    cls = l3.get("classifications", []) or []
    adm = {a.get("evidence_id"): a.get("state") for a in l3.get("admissibility", []) or []}
    mapped = {m.get("evidence_id") for m in l3.get("mappings", []) or []}
    waived = {w.get("evidence_id") for w in l3.get("mapping_waivers", []) or [] if w.get("evidence_id")}
    all_ev = set(meta_ev)

    floor = res["floors"]
    elem = {
        "total": len(ELEMENT_IDS),
        "in_scope": sum(1 for f in ELEMENT_IDS if floor[f]["applicable"]),
        "sufficient": sum(1 for f in ELEMENT_IDS if floor[f]["floor"] == "已获充分支撑"),
        "weak": sum(1 for f in ELEMENT_IDS if floor[f]["floor"] == "支撑不足"),
        "no_burden": sum(1 for f in ELEMENT_IDS if floor[f]["floor"] == "无需举证"),
        "na": sum(1 for f in ELEMENT_IDS if floor[f]["floor"] == "不适用"),
        "inadmissible": sum(1 for f in ELEMENT_IDS if floor[f]["floor"] == "不予采信"),
        "by_origin": dict(Counter(floor[f]["origin"] for f in ELEMENT_IDS)),
    }

    loc = location_rows(facts)
    cnt = Counter(r["status"] for r in loc)

    issues = res["issues"]
    sev = Counter(C.severity(i) for i in issues)

    return {
        "_meta": _meta(facts["_path"], l3["_path"],
                       "覆盖与定位。缺页、缺类、页码对不上，都在这份里；"
                       "它不判断对错，只把三处页码并排列出来。"),
        "pages": {
            "total": total_pages,
            "with_evidence": covered,
            "without_evidence": without,
            "density": {str(k): v for k, v in sorted(pages.items())},
            "note": ("没有证据落点的页，可能是目录、送达回证、庭审笔录这类程序性材料，"
                     "也可能是漏抽。程序分不出这两种，需人工看一遍。"),
        },
        "documents": {
            "total": len(docs),
            "with_evidence": len(docs) - len(doc_without),
            "without_evidence": doc_without,
            "note": "没有证据条目的文书不一定是漏——程序性文书本来就不进证据清单。",
        },
        "evidence": {
            "total": len(all_ev),
            "classified": len({c.get("evidence_id") for c in cls}),
            "unclassified": sorted(all_ev - {c.get("evidence_id") for c in cls}),
            "admissible": sum(1 for v in adm.values() if v == "admissible"),
            "corroboration_required": sum(1 for v in adm.values() if v == "corroboration_required"),
            "excluded": sum(1 for v in adm.values() if v == "excluded"),
            "mapped": len(mapped & all_ev),
            "waived_only": len((waived & all_ev) - mapped),
            "neither": sorted(all_ev - mapped - waived),
        },
        "elements": elem,
        "scope_activation": {k: {"on": v["on"], "why": v["why"]}
                             for k, v in res["activation"].items()},
        "location": {
            "total": len(loc),
            "by_status": dict(cnt),
            "items": [r for r in loc if r["status"] != "一致"],
            "note": ("同一份证据有三个页码来源：证据清单条目、载体登记、正文引用。"
                     "三处对不上时，报告里写「第 X 页」就可能指错地方。"
                     "程序不裁决哪个对，也不改上游数据，只把需要人看一眼的列出来。"),
        },
        "issues": {
            "structure": sev.get("error", 0),
            "gap": sev.get("gap", 0),
            "by_code": dict(Counter(i["code"] for i in issues)),
        },
        "conflicts": {
            "groups": len(res["conflicts"]),
            "items": res["conflicts"],
        },
    }


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l3", required=True)
    ap.add_argument("--out-dir", default="09_checks")
    args = ap.parse_args()

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    l3 = json.loads(Path(args.l3).read_text(encoding="utf-8"))
    # 两个文件路径要传给 _meta 算哈希，塞在内存对象里最省事，写盘前会剔掉
    facts["_path"], l3["_path"] = args.facts, args.l3

    res = C.run(facts, l3)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    packs = {
        "l3_targets.json": build_targets(facts, l3, res),
        "l3_trace.json": build_trace(facts, l3, res),
        "l3_coverage.json": build_coverage(facts, l3, res),
    }
    for name, data in packs.items():
        (out_dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding="utf-8")

    t = packs["l3_targets.json"]["summary"]
    c = packs["l3_coverage.json"]
    tr = packs["l3_trace.json"]["summary"]
    print("已写 %s/：l3_targets.json／l3_trace.json／l3_coverage.json" % out_dir)
    print("  待核：证据 %d 份（未归类 %d）｜要件 %d 项（适用 %d，无证据 %d）｜弃映射 %d 条"
          % (t["evidence"]["total"], len(t["evidence"]["unanswered"]),
             t["element"]["total"], t["element"]["in_scope"],
             len(t["element"]["no_evidence"]), t["waiver"]))
    print("  溯源：映射 %d 条，覆盖证据 %d 份；档位 %s；方向 %s"
          % (tr["mappings"], tr["evidence_covered"],
             _fmt(tr["by_grade"]), _fmt(tr["by_polarity"])))
    print("  覆盖：卷宗 %d 页，有落点 %d 页，无落点 %d 页"
          % (c["pages"]["total"], len(c["pages"]["with_evidence"]),
             len(c["pages"]["without_evidence"])))
    print("  定位：%s" % _fmt(c["location"]["by_status"]))
    for r in c["location"]["items"]:
        print("    %-6s %s" % (r["evidence_id"], r["detail"]))


def _fmt(d):
    return "／".join("%s %s" % (k, v) for k, v in d.items())


if __name__ == "__main__":
    main()
