#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_coverage.py —— 规则覆盖校验器 v0

只做一件事：算出"这次审查一共该做多少项检查"，再去审查层里数"实际做了几项"，
差集就是漏检。

不做的事：不判断查得对不对、不评价结论、不重跑审查。
它回答的是"你有没有漏"，不是"你做得对不对"。

核心设计：
  应查清单由本脚本按规则从事实层数据算出来，模型看不见也改不了。
  模型只能产出"已查记录"，不能声明"我查过了"。

用法：
  python check_coverage.py --facts 事实层.json --audit 审查层.json [--json 结果.json]
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_targets import needs_carrier_review, GATES, CLOSURE_DOC_TYPES, settlement_targets, closure_statement, closure_types, delivery_receipts
# 闸门清单、结清文书类型、结清应查清单 —— 与第 6 步共用一份，不各写各的


# --------------------------------------------------------------------------
# target 规范化
# --------------------------------------------------------------------------

def norm_target(t):
    """审查层的 pointer 或字符串，统一成 'entity.id.path' 形式。"""
    if isinstance(t, str):
        return t
    if isinstance(t, dict):
        s = t.get("entity", "") or ""
        if t.get("id"):
            s += "." + str(t["id"])
        if t.get("path"):
            s += "." + str(t["path"])
        return s
    return str(t)


# --------------------------------------------------------------------------
# 每条义务 = 一个"应查清单生成器" + 一个"已查清单读取器"
# 两个都返回 target 字符串集合，差集即漏检
# --------------------------------------------------------------------------

def exp_names(f, a):
    """R1-5：每个出现过的称法，都要有一次同一性判断。"""
    return {"parties.%s.names[%d]" % (p["party_id"], i)
            for p in f.get("parties", [])
            for i, _ in enumerate(p.get("names", []))}


def cov_names(f, a):
    return {norm_target(r.get("target")) for r in a.get("identity_checks", [])}


def exp_evidence_mapping(f, a):
    """审查层映射：每份证据都要回答"证明什么"，没有映射就是没审。

    注意与独立 skill `evidence-mapping-l3` 区分：这里的 mappings 是粗映射
    （证据 → 证明对象／闸门），要件级映射在那一层，本 skill 不管。
    """
    return {"evidence_items.%s" % e["evidence_id"]
            for e in f.get("evidence_items", [])}


def cov_evidence_mapping(f, a):
    return {"evidence_items.%s" % r.get("evidence_id")
            for r in a.get("mappings", [])}


def exp_delivery_alloc(f, a):
    """R1-16：每笔交付必须归到某笔借款上，不能悬空。"""
    return {"deliveries.%s" % d["delivery_id"] for d in f.get("deliveries", [])}


def cov_delivery_alloc(f, a):
    loan_ids = {l["loan_id"] for l in f.get("loans", [])}
    by_delivery = defaultdict(list)
    for r in f.get("allocations", []):
        if r.get("delivery_id"):
            by_delivery[r["delivery_id"]].append(r)
    covered = set()
    for d in f.get("deliveries", []):
        rows = by_delivery[d["delivery_id"]]
        if (rows and all(r.get("loan_id") in loan_ids and isinstance(r.get("amount"),(int,float)) for r in rows)
                and isinstance(d.get("amount"),(int,float))
                and abs(sum(r["amount"] for r in rows)-d["amount"]) < 0.005):
            covered.add("deliveries."+d["delivery_id"])
    return covered


def exp_repay_alloc(f, a):
    return {"repayments.%s" % r["repayment_id"] for r in f.get("repayments", [])}


def cov_repay_alloc(f, a):
    done = {"repayments.%s" % r["repayment_id"]
            for r in f.get("allocations", []) if r.get("repayment_id")}
    stated = {"repayments.%s" % r["repayment_id"]
              for r in f.get("repayments", [])
              if r.get("allocation_status") == "未抵充"}
    return done | stated


def exp_same_amount(f, a):
    """R1-17：同一金额出现两次以上，必须查是不是同一笔。"""
    groups = defaultdict(list)
    for arr, idk in ((f.get("deliveries", []), "delivery_id"),
                     (f.get("repayments", []), "repayment_id")):
        for x in arr:
            if isinstance(x.get("amount"), (int, float)):
                groups[x["amount"]].append(x[idk])
    return {"same_amount.%s" % amt for amt, ids in groups.items() if len(ids) >= 2}


def cov_same_amount(f, a):
    out = set()
    for rec in a.get("duplicate_checks", []):
        if rec.get("same_amount") is not None:
            out.add("same_amount.%s" % rec["same_amount"])
    return out


def exp_gate(f, a):
    """八道闸门，一道都不许少。

    ⚠ 这里**不许**写成 `for g in a.get("gates", [])`。那是自指：
    模型少写一道 G6，应查清单就跟着少一项，分子分母同减，覆盖率照样 100%。
    闸门清单写死在 audit_targets.GATES 里，模型的产出只能往"已查"那一侧走，
    不能反向决定分母。
    """
    return {"gates.%s" % gid for gid, _ in GATES}


def cov_gate(f, a):
    return {"gates.%s" % g.get("gate_id") for g in a.get("gates", [])
            if g.get("status") and g.get("status") != "未审"}


def exp_conflict(f, a):
    """L2：同一格上出现两个不同的值，必须形成一个争点。"""
    by_target = defaultdict(set)
    for x in a.get("assertions", []):
        by_target[norm_target(x.get("target"))].add(
            json.dumps(x.get("value_stated"), ensure_ascii=False))
    return {t for t, vs in by_target.items() if len(vs) >= 2}


def cov_conflict(f, a):
    return {norm_target(r.get("target")) for r in a.get("conflicts", [])}


def exp_balance(f, a):
    """平账：约定金额与归属之和，核过才算核过。"""
    return {"loans.%s" % l["loan_id"] for l in f.get("loans", [])}


def cov_balance(f, a):
    agg = defaultdict(float)
    certified = {d["delivery_id"] for d in f.get("deliveries", []) if d.get("status")=="有凭证"}
    quotes = {r["ref_id"]:r.get("source_quote",r.get("quote","")) for r in f.get("refs",[])}
    for x in f.get("allocations", []):
        # 只累加"交付"类归属。还款也挂 loan_id，但拿它还去平"约定金额"是算错的
        if x.get("delivery_id") not in certified:
            continue
        agg[x.get("loan_id")] += x.get("amount") or 0
    out = set()
    for l in f.get("loans", []):
        agreed = l.get("agreed_amount")
        if not isinstance(agreed, (int, float)):
            continue
        gap = round(agreed - agg.get(l["loan_id"], 0), 2)
        sources = l.get("delta_sources") or []
        grounded = (l.get("delta_reason") and sources and all(
            s.get("by") and s.get("quote") and s["quote"] in quotes.get(s.get("ref"),"") for s in sources))
        if abs(gap) <= 0.005 or grounded:
            out.add("loans.%s" % l["loan_id"])
    return out


def exp_doc_carrier(f, a):
    return {"documents.%s" % d["doc_id"] for d in f.get("documents", [])}


def cov_doc_carrier(f, a):
    return {"documents.%s" % c.get("doc_id") for c in f.get("carriers", [])}


def exp_doc_ref(f, a):
    return {"documents.%s" % d["doc_id"] for d in f.get("documents", [])}


def cov_doc_ref(f, a):
    return {"documents.%s" % r.get("doc_id") for r in f.get("refs", [])}


def exp_delivery_status(f, a):
    """R1-16：每笔交付都要标凭证状态。

    不标，派生层就分不清"已交付"和"仅主张"，
    actual_received 会把原告一张嘴说出来的钱算成到手金额。
    """
    return {"deliveries.%s" % d["delivery_id"] for d in f.get("deliveries", [])}


def cov_delivery_status(f, a):
    return {"deliveries.%s" % d["delivery_id"] for d in f.get("deliveries", [])
            if d.get("status") in ("有凭证", "仅主张", "有争议")}


def exp_claim_ref(f, a):
    """R1-23：每项诉请都要指回卷宗某一页。"""
    return {"claims.%s" % c["claim_id"] for c in f.get("claims", [])}


def cov_claim_ref(f, a):
    return {"claims.%s" % c["claim_id"] for c in f.get("claims", []) if c.get("ref")}


def exp_carrier_review(f, a):
    """R1-14：每份非原件载体都要有一条可采性记录。

    记录里写「未核」也算核过这一项——它记的是"我看了，没核成"，是结论不是空缺。
    """
    return {"carriers.%s" % c["carrier_id"] for c in f.get("carriers", [])
            if needs_carrier_review(c)}


def cov_carrier_review(f, a):
    return {"carriers.%s" % r.get("carrier_id")
            for r in a.get("carrier_review", []) or [] if r.get("state")}


def exp_settlement(f, a):
    """R1-25：每份结清类文书都要有一条 settlement 记录。

    应查清单来自文书编目（doc_type／名称），不从 settlements 自己读——
    否则「模型一条都不记」就变成「本来就没有要记的」，覆盖率仍 100%。
    这和闸门那条是同一种错，同一套改法。
    """
    return {"settlements.%s" % s["doc_id"] for s in settlement_targets(f)}


def cov_settlement(f, a):
    return {"settlements.%s" % s.get("doc_id") for s in f.get("settlements", []) or []
            if s.get("doc_id")}


# 义务表：(编号, 依据, 名称, 期望, 实际, 承载字段)
OBLIGATIONS = [
    ("O01", "R1-5",  "每个称法都要有同一性判断", exp_names, cov_names, "identity_checks"),
    ("O02", "R1-4",  "每份文书至少要有一条出处",  exp_doc_ref, cov_doc_ref, "refs"),
    ("O03", "R1-14", "每份文书至少要挂一个载体",  exp_doc_carrier, cov_doc_carrier, "carriers"),
    ("O04", "R1-16", "每笔交付都要归到借款上",    exp_delivery_alloc, cov_delivery_alloc, "allocations"),
    ("O05", "R1-16", "每笔还款都要有抵充归属",    exp_repay_alloc, cov_repay_alloc, "allocations"),
    ("O06", "R1-17", "同额款项必须查重",          exp_same_amount, cov_same_amount, "duplicate_checks"),
    ("O07", "粗映射", "每份证据都要标证明什么", exp_evidence_mapping, cov_evidence_mapping, "mappings"),
    ("O08", "争点",  "同格异值必须形成争点",      exp_conflict, cov_conflict, "conflicts"),
    ("O09", "G1–G8", "八道闸门不得留「未审」",    exp_gate, cov_gate, "gates"),
    ("O10", "平账",  "差额必须核过",              exp_balance, cov_balance, "loans.delta_reason"),
    ("O11", "R1-16", "每笔交付都要标凭证状态",    exp_delivery_status, cov_delivery_status,
     "deliveries.status"),
    ("O12", "R1-23", "每项诉请都要有出处",        exp_claim_ref, cov_claim_ref, "claims.ref"),
    ("O13", "R1-14", "非原件载体要逐份核可采性",  exp_carrier_review, cov_carrier_review,
     "carrier_review"),
    ("O14", "R1-25", "每份结清类文书都要入档",    exp_settlement, cov_settlement,
     "settlements"),
]


# 条件必填：某些字段只有在某个取值下才必填，塞不进 REQUIRED 的固定清单
def check_consistency(facts):
    """结清记录的内部一致性。

    这些不是"漏填"，是"填了但自相矛盾"——比漏填更难发现，因为它看起来是满的。
    """
    bad = []
    for s in facts.get("settlements", []) or []:
        sid = s.get("settlement_id") or s.get("doc_id") or "?"
        stated, amt = s.get("amount_stated"), s.get("closed_amount")
        if stated is True and not isinstance(amt, (int, float)):
            bad.append((sid, "amount_stated=true，closed_amount 却是空的——说写了金额，却没摘出来"))
        if stated is False and isinstance(amt, (int, float)):
            bad.append((sid, "amount_stated=false，却给了 closed_amount——说没写金额，钱从哪来"))
        if s.get("settle_kind") == "换条" and not s.get("successor_loan_id"):
            bad.append((sid, "settle_kind=换条，但没写 successor_loan_id——旧债了了，新债是谁"))
        if s.get("settle_kind") and s.get("settle_kind") != "换条" and s.get("successor_loan_id"):
            bad.append((sid, "非换条，却挂了 successor_loan_id——新债会被多算一笔"))
    return bad


# 独立第二来源：全文扫结清字眼。settlements 的应查清单来自文书编目，
# 编目本身也是模型抄的——模型漏抄那份收条，应查清单里就没有它，覆盖率照样漂亮。
# 这一段不从任何模型产物出发，只读原文。
#
# 但它只能回答"卷里有没有在讲结清"，回答不了"哪一句没入档"：
# 入档的单位是文书，不是句子。同一份收条会被起诉状、证据清单、判决书反复复述，
# 每一句都要求"被 ref 原文覆盖"，报出来的全是复述，不是缺口。
# 所以失败条件只设一条：全文提到某类结清文书，settlements 里一份都没有。
CLOSURE_HINTS = ("结清", "两清", "了结", "清偿完毕", "已还清")

# 「提到某类结清文书」要分两种语境：卷里有，与卷里明说没有。
# 案例二的答辩状写「既无转账记录，也无收条」——提收条是为了说它不存在。
# 按字面算成「被提到却没入档」，等于把一句正确的不存在陈述判成缺口，
# 承办人会去找一份本来就没有的收条。否定词只看该类文书名前面 6 个字。
NEGATION_MARKS = ("无", "没有", "未", "缺乏", "欠缺", "不存在")


def mentioned_closure_types(md_text, norm):
    found = set()
    flat = norm(md_text)
    for t in CLOSURE_DOC_TYPES:
        start = 0
        while True:
            i = flat.find(t, start)
            if i < 0:
                break
            start = i + len(t)
            if any(m in flat[max(0, i - 6):i] for m in NEGATION_MARKS):
                continue
            found.add(t)
            break
    return found


def probe_closure(md_text, facts):
    def norm(s):
        return "".join(str(s).split())

    quotes = [norm(r.get("quote")) for r in facts.get("refs") or [] if r.get("quote")]
    hits, uncovered = 0, []
    for raw in md_text.splitlines():
        line = norm(raw)
        if not closure_statement(line):
            continue
        hits += 1
        if not any(q and (q in line or line in q) for q in quotes):
            uncovered.append(raw.strip())

    recorded_docs = {s.get("doc_id") for s in facts.get("settlements", []) or []}
    recorded_types = {t for d in facts.get("documents", []) if d.get("doc_id") in recorded_docs
                      for t in closure_types(d) | {d.get("doc_type")}}
    incoming = delivery_receipts(facts)
    neutral_titles = set()
    for d in facts.get("documents", []):
        if d["doc_id"] in incoming:
            neutral_titles.update(t for t in ("借款收据","收款收据","借款收条","收款收条") if t in norm(d["name"]))
    probe_lines = []
    receipt_headers = Counter(norm(r.get("source_quote",r.get("quote",""))) for r in facts.get("refs",[])
                              if r.get("doc_id") in incoming)
    for line in md_text.splitlines():
        if norm(line) in ("收据","收条") and receipt_headers[norm(line)]:
            receipt_headers[norm(line)] -= 1
            continue
        if neutral_titles and ("\t" in line or norm(line).startswith("证据名称")) and not any(w in line for w in ("还款","偿还","利息","结清")):
            for title in neutral_titles:
                line = line.replace(title,"交付凭证")
        if incoming and not any(w in line for w in ("归还","还款","偿还","利息","结清")):
            # 仅去掉借款到账人同时自述开具的收据，保留独立提及的其他凭证。
            line = re.sub(r"(收到[了啦][。！!，,]\s*)(收据|收条)(我按.{1,16}写的)",r"\1交付凭证\3",line)
        probe_lines.append(line)
    mentioned = set().union(*(mentioned_closure_types(line,norm) for line in probe_lines))
    return {
        "hits": hits,
        "delivery_receipt_docs": sorted(incoming),
        "uncovered": uncovered,
        "mentioned_types": sorted(mentioned),
        "recorded_types": sorted(t for t in recorded_types if t),
        "missing_types": sorted(mentioned - recorded_types),
        "verdict": ("通过" if not (hits and not recorded_docs) and not (mentioned - recorded_types)
                    else "缺口"),
    }

# 数量下限：管住"一条都不写"的情况
#
# 为什么单列而不塞进义务表：义务表比的是"某个格子核没核"，这里的对象是"这一节
# 整体写了多少条"，没有具体的格子可比。O08（同格异值）本身半自指——主张是模型自己
# 记的，它一条不记，就不会有同格异值，也就没有争点要查。下限拿事实层的 claims 兜底：
# 每条诉请在卷里都是一段明确主张，条数不可能少于诉请数。
MIN_COUNTS = [
    ("N01", "L2", "主张条数不得少于诉请条数", "assertions", "claims",
     "每条诉请本身就是一段主张，一条都不记，说明争点这一节根本没走"),
]


def check_min_counts(facts, audit):
    out = []
    for oid, rule, name, got_slot, need_slot, why in MIN_COUNTS:
        got = len(audit.get(got_slot, []) or [])
        need = len(facts.get(need_slot, []) or [])
        if got < need:
            out.append({"id": oid, "rule": rule, "name": name,
                        "detail": "%s %d 条 ＜ %s %d 条" % (got_slot, got, need_slot, need),
                        "why": why})
    return out


# 空壳检测：有记录但关键字段为空，比没记录更隐蔽
REQUIRED = {
    "identity_checks": ["state", "reason"],
    "duplicate_checks": ["verdict", "reason"],
    "mappings": ["grade", "bridge"],
    "conflicts": ["type", "severity", "note"],
}


def check_shell(audit, slot):
    bad = []
    for rec in audit.get(slot, []) or []:
        need = list(REQUIRED.get(slot, []))
        # 桥只在"间接"档必填：直接支撑不需要桥，仅相关也不该逼模型编一句桥
        if slot == "mappings" and rec.get("grade") != "间接" and "bridge" in need:
            need.remove("bridge")
        miss = [k for k in need
                if not str(rec.get(k, "") or "").strip()]
        if miss:
            if slot == "duplicate_checks":
                ident = "same_amount.%s" % rec.get("same_amount")
            elif slot == "mappings":
                ident = "evidence_items.%s" % rec.get("evidence_id")
            else:
                ident = norm_target(rec.get("target"))
            bad.append((ident, "缺 " + "/".join(miss)))
    return bad


def check_drift(audit, slot, expected):
    """指向祖先节点（只指 party 根，不指到具体称法）—— 算没覆盖。"""
    if slot not in ("identity_checks", "conflicts"):
        return []
    got = {norm_target(r.get("target")) for r in audit.get(slot, []) or []}
    out = []
    for t in expected:
        if t in got:
            continue
        for g in got:
            if not g:
                continue
            # 祖先指针可能是 names 或 names[0]，两种写法都要认：
            # "parties.P1.names[1]".startswith("parties.P1.names") 成立，但下一字符是 "["
            if t.startswith(g) and len(t) > len(g) and t[len(g)] in ".[":
                out.append((t, "记录指向 %s，粒度不足" % g))
                break
    return out


# 规则要求做、但审查层根本没有字段可写 —— 这一类必须单独报，
# 因为它不是"模型漏了"，是"设计漏了"，补数据的办法对它无效。
# 判据是"有没有这一条记录"，不是"有没有核成"：state 写「未核」也是有效记录。
SLOT_GAPS = [
    ("R1-14", "复制件/照片载体要逐份核可采性",
     lambda f, a: [c["carrier_id"] for c in f.get("carriers", [])
                   if needs_carrier_review(c)
                   and c["carrier_id"] not in {r.get("carrier_id")
                                               for r in a.get("carrier_review", []) or []}],
     "非原件载体缺逐份的可采性记录；G1 只有一个总状态，管不到「哪一份载体没核」"),
]


def slot_gaps(facts, audit):
    out = []
    for rule, name, fn, why in SLOT_GAPS:
        items = fn(facts, audit)
        if items:
            out.append({"rule": rule, "name": name, "items": items, "why": why})
    return out


def expand_array(cov, exp):
    """放宽档：把挂在数组上的记录（parties.P1.names）展开到每个元素。
    这是"阈值"，改它会直接改变覆盖率——用来验证约束是不是真的在起作用。"""
    out = set(cov)
    for g in cov:
        for t in exp:
            if t.startswith(g + "["):
                out.add(t)
    return out


def run(facts, audit, allow_array=False):
    rows = []
    for oid, rule, name, exp_fn, cov_fn, slot in OBLIGATIONS:
        exp = exp_fn(facts, audit)
        cov = cov_fn(facts, audit)
        if allow_array:
            cov = expand_array(cov, exp)
        hit, miss = exp & cov, exp - cov
        drift = check_drift(audit, slot, exp)
        if allow_array:
            drift = []
        drift_t = {d[0] for d in drift}
        miss = miss - drift_t
        shell = check_shell(audit, slot)
        # 空壳记录不算已查：有了记录但没写结论，等于没查
        hit = hit - {s[0] for s in shell}

        rows.append({
            "id": oid, "rule": rule, "name": name,
            "expected": sorted(exp), "covered": sorted(hit),
            "missing": sorted(miss), "drift": drift, "shell": shell,
            "status": "pass" if not miss and not drift and not shell else "fail",
        })
    return rows


def wlen(s):
    return sum(2 if ord(c) > 127 else 1 for c in str(s))


def pad(s, n):
    s = str(s)
    return s + " " * max(0, n - wlen(s))


def render(rows, gaps=None, counts=None, consistency=None, probe=None):
    print(pad("编号", 6) + pad("依据", 8) + pad("应查", 6) + pad("已查", 6) +
          pad("状态", 8) + "义务")
    print("-" * 90)
    for r in rows:
        label = "通过" if r["status"] == "pass" else "有漏"
        print(pad(r["id"], 6) + pad(r["rule"], 8) + pad(len(r["expected"]), 6) +
              pad(len(r["covered"]), 6) + pad(label, 8) + r["name"])

    total = sum(len(r["expected"]) for r in rows)
    done = sum(len(r["covered"]) for r in rows)
    bad = [r for r in rows if r["status"] != "pass"]

    print("-" * 90)
    print("应查 %d 项，已查 %d 项，覆盖率 %.1f%%；有漏的义务 %d 条"
          % (total, done, 100.0 * done / total if total else 0, len(bad)))

    for r in bad:
        print("\n[%s] %s（依据 %s）" % (r["id"], r["name"], r["rule"]))
        for t in r["missing"]:
            print("    漏检     %s" % t)
        for t, why in r["drift"]:
            print("    指针过粗 %s ← %s" % (t, why))
        for t, why in r["shell"]:
            print("    空壳     %s ← %s" % (t, why))

    for c in counts or []:
        print("\n[%s] %s（依据 %s）" % (c["id"], c["name"], c["rule"]))
        print("    数量不足 %s" % c["detail"])
        print("    原因     %s" % c["why"])

    for g in gaps or []:
        print("\n[无落点] %s（依据 %s）" % (g["name"], g["rule"]))
        print("    涉及     %s" % "、".join(g["items"]))
        print("    原因     %s" % g["why"])

    for sid, why in consistency or []:
        print("\n[自相矛盾] %s" % sid)
        print("    问题     %s" % why)

    if probe:
        print("\n[结清线索独立扫描] 全文含结清字眼的段落 %d 处；卷中提到 %d 类结清文书，已入档 %d 类 —— %s"
              % (probe["hits"], len(probe["mentioned_types"]),
                 len(probe["recorded_types"]), probe["verdict"]))
        if probe["missing_types"]:
            print("    在卷中被提到、但没有对应记录   %s" % "、".join(probe["missing_types"]))
        if probe["uncovered"]:
            print("    提示（不作失败项）：以下 %d 句含结清字眼，未被任何 ref 直接引到原文。"
                  % len(probe["uncovered"]))
            print("    入档的单位是文书不是句子，同一份收条会被起诉状、证据清单、判决书反复复述，")
            print("    这里只列出来供人扫一眼，不据此判定漏检：")
            for line in probe["uncovered"][:4]:
                print("      %s" % line[:60])

    probe_bad = 0
    if probe:
        probe_bad = len(probe["missing_types"])
        if probe["hits"] and not probe["recorded_types"]:
            probe_bad += 1

    return (len(bad) + len(gaps or []) + len(counts or []) + len(consistency or []) + probe_bad)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True, help="事实层数据（json）")
    ap.add_argument("--audit", required=True, help="审查层数据（json）")
    ap.add_argument("--json", default="", help="结果另存为 json（可选）")
    ap.add_argument("--allow-array-pointer", action="store_true",
                    help="放宽档：允许记录挂在数组上（如 names）而不是具体元素")
    ap.add_argument("--md", default="", help="卷宗全文（可选）。给了就独立扫结清字眼，做第二来源交叉核对")
    args = ap.parse_args()

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    audit = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    rows = run(facts, audit, allow_array=args.allow_array_pointer)
    gaps = slot_gaps(facts, audit)
    counts = check_min_counts(facts, audit)
    consistency = check_consistency(facts)
    probe = None
    if args.md:
        mp = Path(args.md)
        if mp.exists():
            probe = probe_closure(mp.read_text(encoding="utf-8"), facts)
        else:
            print("警告：--md 指向的文件不存在，跳过独立扫描：%s" % mp)
    bad = render(rows, gaps, counts, consistency, probe)

    if args.json:
        Path(args.json).write_text(
            json.dumps({"obligations": rows, "slot_gaps": gaps, "min_counts": counts,
                        "consistency": [{"id": i, "why": w} for i, w in consistency],
                        "closure_probe": probe},
                       ensure_ascii=False, indent=2), encoding="utf-8")

    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
