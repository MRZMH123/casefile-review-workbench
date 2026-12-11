# -*- coding: utf-8 -*-
"""L2 命题层校验器。

校验项 C01–C19，定义见 SKILL.md 第 9 节。级别分两级：
    error  结构错误，退出码 1
    gap    案情缺口，不影响退出码，写进报告

全量配对是核心：分母由程序按 (subject, predicate) 铺开算，
不从 comparisons 也不从 issues 反推。

程序只判"两个值一不一样"，不判"为什么不一样"；后者写在 verdicts 里，必须留话。
"""

import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from l2_nodes import (  # noqa: E402
    ADM_NONE, ADMISSION_TRIGGERS, ADMISSIONS, AUTH_DISPUTED, AUTH_NA,
    AUTH_QUESTIONABLE, AUTH_STATUSES, BURDEN_ASSERTANT,
    BURDEN_BY_PREDICATE, BURDEN_COURT, BURDEN_COURT_ON, BURDEN_DEFENDANT,
    BURDEN_PLAINTIFF, BURDENS, DATE_TOLERANCE_DAYS, EXHAUST_MIN, FAIL_NA,
    FAIL_STRENGTHEN, FAIL_UNCLEAR, FAILURE_MODES, ISSUE_KINDS, KIND_PATHS,
    LEG_GROUNDS, LEG_GROUND_NONE, LEG_INADMISSIBLE, LEG_NA, LEG_QUESTIONABLE,
    LEG_STATUSES, PATHS, PREDICATE_MAP,
    PRESUMPTION_BASIS_MIN, PRESUMPTION_LEGAL, PRESUMPTIONS, PROCEDURAL_STATUS,
    PROCEDURAL_TYPES, OUT_OF_SCOPE_TERMS, REL_IRRELEVANT, REL_STATUSES,
    REL_UNCLEAR, SLOTS, STATUSES, STATUS_ADMITTED,
    STATUS_OPEN,
    SUBJECT_TYPES, VAGUE_DENIALS, VERDICT_EXPLAINED, VERDICT_MISGROUP,
    VERDICT_PARTIAL, VERDICT_REAL, VERDICT_SAME_SOURCE, VERDICTS,
)

REASON_MIN = 15


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def pad(s, n):
    s = str(s)
    width = sum(2 if ord(c) > 127 else 1 for c in s)
    return s + " " * max(0, n - width)


def to_num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = v.strip().replace(",", "").replace("，", "")
        for unit, mul in (("亿", 1e8), ("万", 1e4)):
            if t.endswith(unit):
                try:
                    return float(t[:-1]) * mul
                except ValueError:
                    return None
        try:
            return float(t)
        except ValueError:
            return None
    return None


def parse_date(v):
    if not isinstance(v, str):
        return None
    try:
        return date.fromisoformat(v.strip()[:10])
    except ValueError:
        return None


def issue(code, severity, where, why, fix):
    return {"code": code, "severity": severity, "where": where,
            "why": why, "fix": fix}


# --------------------------------------------------------------------------
# 事实层索引：合法的 subject 与 ref
# --------------------------------------------------------------------------
def build_index(facts):
    idx = {
        "loan": {r.get("loan_id") for r in facts.get("loans", []) or []
                 if r.get("loan_id")},
        "doc": {r.get("doc_id") for r in facts.get("documents", []) or []
                if r.get("doc_id")},
        "party": {r.get("party_id") for r in facts.get("parties", []) or []
                  if r.get("party_id")},
        "repayment": {r.get("repayment_id") for r in facts.get("repayments", []) or []
                      if r.get("repayment_id")},
        "case": {"case"},
        "refs": {r.get("ref_id") for r in facts.get("refs", []) or []
                 if r.get("ref_id")},
    }
    return idx


def split_subject(s):
    if not isinstance(s, str):
        return None, None
    if s.strip() == "case":
        return "case", None
    if "." in s:
        t, i = s.split(".", 1)
        return t, i
    return None, None


def subject_ok(s, idx):
    t, i = split_subject(s)
    if t is None:
        return False, "subject 须写成「类型.ID」，如 loan.L3、party.P4、case"
    if t not in SUBJECT_TYPES:
        return False, "subject 类型只能是 loan／doc／party／repayment／case"
    if t == "case":
        return True, ""
    if i not in idx[t]:
        return False, "L1 事实层里没有 %s 这个 ID" % s
    return True, ""


# --------------------------------------------------------------------------
# C01–C04 命题本身
# --------------------------------------------------------------------------
def check_props(props, idx):
    out = []
    seen = set()
    for p in props:
        pid = p.get("prop_id") or "(无编号)"
        if pid in seen:
            out.append(issue("C01", "error", pid, "命题编号重复",
                             "每条命题一个唯一编号，下游要按编号引用"))
        seen.add(pid)

        ok, why = subject_ok(p.get("subject"), idx)
        if not ok:
            out.append(issue("C01", "error", pid, why,
                             "subject 必须指向 L1 已建立的 ID，不许自造"))

        pred = PREDICATE_MAP.get(p.get("predicate"))
        if not pred:
            out.append(issue("C02", "error", pid,
                             "谓词「%s」不在 P 闭集" % p.get("predicate"),
                             "要加谓词，改 l2_nodes.py 并说明理由，不许现场造"))
            continue

        t, _ = split_subject(p.get("subject"))
        if t and t != pred["subject_type"]:
            out.append(issue("C01", "error", pid,
                             "谓词 %s 的主语类型是 %s，命题写成了 %s"
                             % (p.get("predicate"), pred["subject_type"], t),
                             "谓词与主语类型必须匹配，否则两条命题会被错配成一对"))

        v = p.get("value")
        vt = pred["value_type"]
        bad = None
        if vt in ("amount", "rate"):
            if to_num(v) is None:
                bad = "值是「%s」，不是可解析的数值" % (v,)
        elif vt == "date":
            if parse_date(v) is None:
                bad = "值是「%s」，不是 YYYY-MM-DD" % (v,)
        elif vt == "enum":
            if v not in pred.get("enum", []):
                bad = "取值「%s」不在闭集 %s" % (v, "／".join(pred.get("enum", [])))
        elif vt == "bool":
            if not isinstance(v, bool):
                bad = "值必须是 true／false，现在是「%s」" % (v,)
        if bad:
            out.append(issue("C03", "error", pid, bad,
                             "复合陈述必须拆成多条命题：一条只装一个值。"
                             "带括注说明的金额，程序比不了，也认不出部分自认"))

        if p.get("ref") not in idx["refs"]:
            out.append(issue("C04", "error", pid,
                             "出处「%s」在 refs 表里查不到" % (p.get("ref"),),
                             "每条命题必须有可回查的原文出处，编造的出处一律打回"))

        if not p.get("asserted_by"):
            out.append(issue("C04", "error", pid, "没有写主张方",
                             "谁说的与写在哪不是一回事，自认的效力取决于前者"))

        # C13 否认必须落到取值上，不能只表态
        if p.get("posture") == "deny":
            v = p.get("value")
            if isinstance(v, str) and any(w in v for w in VAGUE_DENIALS):
                out.append(issue("C13", "error", pid,
                                 "否认写成了表态（「%s」）" % v,
                                 "否认也要落到具体取值：金额写数、时间写日期、"
                                 "枚举写闭集里的值。只写「不予认可」，程序比不了，"
                                 "也判不出是真冲突还是口径差"))
    return out


# --------------------------------------------------------------------------
# 全量配对：分母在这里产生
# --------------------------------------------------------------------------
def cmp_pair(a, b, cid):
    pred = PREDICATE_MAP[a["predicate"]]
    vt = pred["value_type"]
    va, vb = a.get("value"), b.get("value")
    same_source = bool(a.get("ref")) and a.get("ref") == b.get("ref")
    same_assertant = a.get("asserted_by") == b.get("asserted_by")
    row = {
        "cmp_id": cid,
        "subject": a["subject"],
        "predicate": a["predicate"],
        "predicate_name": pred["name"],
        "a": {"prop_id": a["prop_id"], "value": va,
              "by": a.get("asserted_by"), "posture": a.get("posture", "assert"),
              "ref": a.get("ref")},
        "b": {"prop_id": b["prop_id"], "value": vb,
              "by": b.get("asserted_by"), "posture": b.get("posture", "assert"),
              "ref": b.get("ref")},
        "same_source": same_source,
        "same_assertant": same_assertant,
        "result": "identical",
        "delta": None,
    }

    if vt in ("amount", "rate"):
        na, nb = to_num(va), to_num(vb)
        if na is None or nb is None:
            row["result"] = "unparsable"
            return row
        if abs(na - nb) < (1e-9 if vt == "rate" else 0.01):
            return row
        # 部分自认：一方认可的数落在对方主张之内，差额才是争议标的
        adm = [p for p in (a, b) if p.get("posture") == "admit"]
        if adm:
            v_adm = to_num(adm[0].get("value"))
            hi = max(na, nb)
            lo = min(na, nb)
            if v_adm is not None and abs(v_adm - lo) < 0.01 and hi > lo:
                row["result"] = "partial"
                row["delta"] = hi - lo
                row["admitted_part"] = lo
                return row
        row["result"] = "incompatible"
        row["delta"] = abs(na - nb)
        return row

    if vt == "date":
        da, db = parse_date(va), parse_date(vb)
        if not da or not db:
            row["result"] = "unparsable"
            return row
        diff = abs((da - db).days)
        row["delta"] = diff
        row["result"] = "compatible" if diff <= DATE_TOLERANCE_DAYS else "incompatible"
        return row

    # enum / bool：不同即不相容。没有中间态，不给容差。
    row["result"] = "identical" if va == vb else "incompatible"
    return row


def pair_all(props, idx):
    groups = defaultdict(list)
    for p in props:
        pred = PREDICATE_MAP.get(p.get("predicate"))
        if not pred:
            continue
        ok, _ = subject_ok(p.get("subject"), idx)
        if not ok:
            continue
        groups[(p.get("subject"), p.get("predicate"))].append(p)

    rows = []
    n = 0
    for key in sorted(groups, key=lambda k: (str(k[0]), str(k[1]))):
        g = groups[key]
        if len(g) < 2:
            continue
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                n += 1
                rows.append(cmp_pair(g[i], g[j], "CMP%03d" % n))
    return rows, groups


# --------------------------------------------------------------------------
# C05 裁定
# --------------------------------------------------------------------------
def check_verdicts(cmps, verdicts):
    out = []
    vmap = {}
    for v in verdicts:
        cid = v.get("cmp_id")
        if cid in vmap:
            out.append(issue("C05", "error", cid, "同一候选被裁定了两次",
                             "一个候选一个裁定，重复裁定说明有两条互相打架的结论"))
        vmap[cid] = v
        if v.get("verdict") not in VERDICTS:
            out.append(issue("C05", "error", cid,
                             "裁定「%s」不在闭集" % v.get("verdict"),
                             "只能是 %s" % "／".join(VERDICTS)))
        if len(str(v.get("reason", ""))) < REASON_MIN:
            out.append(issue("C05", "error", cid, "裁定理由少于 %d 字" % REASON_MIN,
                             "必须写清差额是怎么来的：预扣利息？换条？口径差？"))

    for c in cmps:
        if c["result"] != "incompatible":
            continue
        v = vmap.get(c["cmp_id"])
        if not v:
            out.append(issue("C05", "error", c["cmp_id"],
                             "%s 的两个值不相容，但没有裁定"
                             % c["predicate_name"],
                             "程序只负责撞出来，判性质是模型的事；不判就是漏"))
            continue
        if v.get("verdict") == VERDICT_SAME_SOURCE and not c["same_source"]:
            out.append(issue("C05", "error", c["cmp_id"],
                             "裁定为同源异读，但两条命题的出处不同",
                             "同源异读的前提是引同一份材料，出处不同就是真冲突"))
        if v.get("verdict") == VERDICT_MISGROUP and len(str(v.get("reason", ""))) < REASON_MIN:
            out.append(issue("C05", "error", c["cmp_id"],
                             "判为错配但没说清该怎么拆",
                             "写清两条命题各自该落到哪个谓词"))
    return out, vmap


# --------------------------------------------------------------------------
# C06 / C07 / C09 / C10 争点
# --------------------------------------------------------------------------
def check_issues(issues_, cmps, props, vmap):
    out = []
    pmap = {p["prop_id"]: p for p in props}
    cmap = {c["cmp_id"]: c for c in cmps}
    seen_i = set()

    for it in issues_:
        iid = it.get("issue_id") or "(无编号)"
        if iid in seen_i:
            out.append(issue("C06", "error", iid, "争点编号重复", "一争点一个编号"))
        seen_i.add(iid)

        cids = it.get("cmp_ids") or []
        pids = it.get("prop_ids") or []

        if not cids:
            out.append(issue("C06", "error", iid,
                             "争点没有挂任何候选对",
                             "争点必须由冲突撞出来；挂不上的，是模板争点"))
        for cid in cids:
            if cid not in cmap:
                out.append(issue("C06", "error", iid,
                                 "引用了不存在的候选 %s" % cid,
                                 "候选由程序生成，编号在 comparisons 里查"))

        if len(set(pids)) < 2:
            out.append(issue("C06", "error", iid,
                             "只挂了一条命题（%d 条）" % len(set(pids)),
                             "争点至少两方各说一句；只有一条的是单方陈述，不是争点"))
        bys = {pmap[p].get("asserted_by") for p in pids if p in pmap}
        if len(bys) < 2 and not any(cmap.get(c, {}).get("same_assertant") for c in cids):
            out.append(issue("C06", "error", iid,
                             "两条命题的主张方相同（%s）" % "、".join(str(b) for b in bys),
                             "同一方自己前后不一致要单列为「陈述反复」，不许混成对方争点"))

        real = [c for c in cids if cmap.get(c, {}).get("result") == "incompatible"
                and vmap.get(c, {}).get("verdict") in (VERDICT_REAL, VERDICT_SAME_SOURCE)]
        if not real:
            out.append(issue("C06", "error", iid,
                             "没有挂到任何一个被判为「真冲突」的候选",
                             "要么这个争点已经被解释掉了（改状态 admitted），"
                             "要么它其实没有两边说法"))

        kind = it.get("kind")
        if kind not in ISSUE_KINDS:
            out.append(issue("C09", "error", iid,
                             "争点类型「%s」不在闭集" % kind,
                             "只能是 %s" % "／".join(ISSUE_KINDS)))

        path = it.get("resolution_path")
        if path not in PATHS:
            out.append(issue("C09", "error", iid,
                             "解决路径「%s」不在闭集" % path,
                             "只能是 %s" % "／".join(PATHS)))
        elif kind in KIND_PATHS and path not in KIND_PATHS[kind]:
            out.append(issue("C09", "error", iid,
                             "%s 类争点写成了「%s」解决" % (ISSUE_KINDS[kind], PATHS[path]),
                             "定性问题不能靠举证解决，真实性问题不能靠解释解决。"
                             "这一栏写错，报告会把解释问题报成举证不足"))

        if not it.get("element"):
            out.append(issue("C10", "error", iid, "没有挂要件",
                             "不挂要件的争点进不了要件支撑，图谱上是孤点"))
        if it.get("status") not in STATUSES:
            out.append(issue("C10", "error", iid,
                             "状态「%s」不在闭集" % it.get("status"),
                             "只能是 open／admitted／moot"))

        # C07 部分自认必须拆数
        parts = [c for c in cids if cmap.get(c, {}).get("result") == "partial"]
        if parts and it.get("status") == STATUS_OPEN:
            for cid in parts:
                c = cmap[cid]
                ap, dp = it.get("admitted_part"), it.get("disputed_part")
                if ap is None or dp is None:
                    out.append(issue("C07", "error", iid,
                                     "涉及部分自认（已认 %s，差额 %s），"
                                     "但没写已认部分／争议部分"
                                     % (int(c.get("admitted_part") or 0),
                                        int(c.get("delta") or 0)),
                                     "两个数必须分别写：已认部分退出争点，"
                                     "只有差额是争议标的。整条挂开，"
                                     "等于把对方已经承认的部分也当成了争点"))
                elif to_num(ap) is None or to_num(dp) is None:
                    out.append(issue("C07", "error", iid,
                                     "已认部分／争议部分不是数值", "写数字，不带单位"))

    # 反向：被判真冲突的候选必须有争点接住
    covered = set()
    for it in issues_:
        if it.get("status") == STATUS_OPEN:
            covered.update(it.get("cmp_ids") or [])
    for c in cmps:
        if c["result"] != "incompatible":
            continue
        if vmap.get(c["cmp_id"], {}).get("verdict") not in (VERDICT_REAL, VERDICT_SAME_SOURCE):
            continue
        if c["cmp_id"] not in covered:
            out.append(issue("C06", "gap", c["cmp_id"],
                             "%s 被判为真冲突，但没有开放的争点接住它"
                             % c["predicate_name"],
                             "真冲突不落争点，图谱上就少了这一处；"
                             "对账时会显示为漏"))
    return out


# --------------------------------------------------------------------------
# C08 与 L3 对账
# --------------------------------------------------------------------------
def check_cross(issues_, l3_res):
    out = []
    if not l3_res:
        return out
    floors = l3_res.get("floors") or {}
    open_f = defaultdict(list)
    for it in issues_:
        if it.get("status") == STATUS_OPEN and it.get("element"):
            open_f[it["element"]].append(it["issue_id"])

    for it in issues_:
        if it.get("status") != STATUS_OPEN:
            continue
        f = it.get("element")
        fl = floors.get(f)
        if not fl:
            continue
        if fl.get("floor") == "无需举证" and fl.get("origin") in (
                "not_asserted", "element_waiver"):
            o = issue("C08", "gap", it["issue_id"],
                      "本层认为「%s」是未决争点，证据层判该要件无需举证"
                      % (it.get("title", ""),),
                      "两层结论相反。多半是证据层读不到抗辩："
                      "L3 只读 facts 的 claims，不读本层的命题表。"
                      "先确认抗辩有没有进 facts，再决定改哪一层")
            o.update({"issue_id": it["issue_id"], "element": f,
                      "element_name": fl.get("name"), "title": it.get("title"),
                      "floor": fl.get("floor"), "origin": fl.get("origin"),
                      "layer_reason": fl.get("reason")})
            out.append(o)

    for f, fl in floors.items():
        if not fl.get("against"):
            continue
        if f == "F5":  # 否定式命题，反证是常态，不是争点信号
            continue
        if not open_f.get(f):
            o = issue("C08", "gap", f,
                      "证据层显示 %s 有 %d 份相反证据，本层没有对应争点"
                      % (f, len(fl.get("against") or [])),
                      "有反证却没有争点，要么漏抽命题，要么漏写争点")
            o.update({"element": f, "element_name": fl.get("name"),
                      "again": [a.get("evidence_id") for a in fl.get("against") or []]})
            out.append(o)
    return out


# --------------------------------------------------------------------------
# C11–C16 争点字段：举证责任、失败语义、自认例外、结论位、推定
# --------------------------------------------------------------------------
def resolve_party(name, facts):
    """把「被告一」「吴海涛」这类卷内写法解析到 party_id。解析不出返回 None。"""
    if not name:
        return None
    for p in facts.get("parties", []) or []:
        for n in p.get("names", []) or []:
            if n.get("value") == name:
                return p.get("party_id")
    return None


def parties_with_role(facts, kw):
    """按「本诉」身份取当事人。

    只按字面含「原告／被告」会出错：反诉原告同时是本诉被告，
    按字面会把它算成原告，举证责任跟着压错人。
    """
    out = set()
    for p in facts.get("parties", []) or []:
        roles = [str(r) for r in p.get("procedural_roles") or []]
        if kw == "原告":
            ok = any("本诉原告" in r for r in roles) or (
                any("原告" in r for r in roles) and not any("被告" in r for r in roles))
        else:
            ok = any("本诉被告" in r for r in roles) or (
                any("被告" in r for r in roles) and not any("原告" in r for r in roles))
        if ok:
            out.add(p.get("party_id"))
    return out


def check_fields(issues_, props, facts):
    out = []
    pmap = {p["prop_id"]: p for p in props}
    party_ids = {p.get("party_id") for p in facts.get("parties", []) or []}
    plaintiffs = parties_with_role(facts, "原告")
    defendants = parties_with_role(facts, "被告")

    for it in issues_:
        iid = it.get("issue_id") or "(无编号)"
        pids = [x for x in it.get("prop_ids") or [] if x in pmap]
        preds = {pmap[x].get("predicate") for x in pids}
        sem = {BURDEN_BY_PREDICATE.get(p, BURDEN_ASSERTANT) for p in preds}
        b = it.get("burden_on")

        # ---- C11 举证责任 ----
        if not b:
            out.append(issue("C11", "error", iid,
                             "没有写举证责任归属",
                             "争点必须写清由谁举证。不写，报告只能写"
                             "「证据不足」，写不出「谁没举到、后果归谁」"))
        elif b != BURDEN_COURT_ON and b not in party_ids:
            out.append(issue("C11", "error", iid,
                             "举证责任写成「%s」，L1 事实层里没有这个当事人" % b,
                             "写 party_id（P1、P2…），或写 court 表示法院依职权"))
        else:
            if BURDEN_COURT in sem and b != BURDEN_COURT_ON:
                out.append(issue("C11", "error", iid,
                                 "谓词属法院依职权认定（%s），却把举证责任压在当事人身上"
                                 % "／".join(sorted(p for p in preds
                                                    if BURDEN_BY_PREDICATE.get(p) == BURDEN_COURT)),
                                 "依职权认定的事项不分配举证责任；"
                                 "写成当事人举证，会得出「该方举证不能」的错误结论"))
            if len(sem - {BURDEN_COURT}) > 1:
                splits = it.get("burden_split") or []
                ok_split = isinstance(splits, list) and len(splits) > 0
                if ok_split:
                    for s in splits:
                        if s.get("party") not in party_ids or \
                                len(str(s.get("scope") or "").strip()) < 4:
                            ok_split = False
                if not ok_split:
                    out.append(issue("C11", "gap", iid,
                                     "同一争点里跨了两类举证责任（%s）"
                                     % "／".join(sorted(BURDENS[s] for s in sem - {BURDEN_COURT})),
                                     "一个争点只能有一个举证责任归属；跨两类要么拆争点，"
                                     "要么用 burden_split 写清「哪一段归谁」"))
            elif sem == {BURDEN_PLAINTIFF} and b not in plaintiffs:
                out.append(issue("C11", "error", iid,
                                 "该类事实依法由出借人／债权人举证，但归属写成了 %s" % b,
                                 "本案原告是 %s" % "、".join(sorted(plaintiffs))))
            if sem == {BURDEN_DEFENDANT} and b not in defendants:
                out.append(issue("C11", "error", iid,
                                 "抗辩事由应由主张抗辩的一方举证，但归属写成了 %s" % b,
                                 "本案被告是 %s" % "、".join(sorted(defendants))))
            if sem == {BURDEN_ASSERTANT}:
                assertants = {resolve_party(pmap[x].get("asserted_by"), facts)
                              for x in pids if pmap[x].get("posture", "assert") == "assert"}
                assertants.discard(None)
                if assertants and b not in assertants:
                    out.append(issue("C11", "error", iid,
                                     "该组事实属「谁主张谁举证」，但举证责任没落在主张方"
                                     "（主张方是 %s）" % "、".join(sorted(assertants)),
                                     "谁主张有利于自己的事实，谁举证"))

        # ---- C12 失败语义 ----
        fm = it.get("failure_mode")
        path = it.get("resolution_path")
        if fm not in FAILURE_MODES:
            out.append(issue("C12", "error", iid,
                             "失败语义「%s」不在闭集" % fm,
                             "只能是 %s" % "／".join(FAILURE_MODES)))
        else:
            if b == BURDEN_COURT_ON and fm != FAIL_NA:
                out.append(issue("C12", "error", iid,
                                 "法院依职权的争点写成了「%s」" % FAILURE_MODES[fm],
                                 "依职权认定不发生举证不能，只能是「不适用」"))
            if b and b != BURDEN_COURT_ON and path in ("evidence", "expert") \
                    and fm == FAIL_NA:
                out.append(issue("C12", "error", iid,
                                 "由当事人举证的争点写成了「不适用」",
                                 "举证路径的争点必须说明补得上（可补强）还是补不上（真伪不明），"
                                 "不许用「不适用」滑过去"))
            if fm == FAIL_UNCLEAR:
                note = str(it.get("exhaust_note") or "").strip()
                if len(note) < EXHAUST_MIN:
                    out.append(issue("C12", "error", iid,
                                     "判为「真伪不明」，但没说为什么补不上",
                                     "写清已经穷尽了什么（鉴定已做／无其他书面材料／"
                                     "证人不能出庭）"))
            if fm == FAIL_STRENGTHEN:
                note = str(it.get("strengthen_note") or "").strip()
                if len(note) < EXHAUST_MIN:
                    out.append(issue("C12", "error", iid,
                                     "判为「可补强」，但没写补什么",
                                     "写清补证方向（调什么、找谁、申请什么）；"
                                     "只说可补不给路径，等于把缺口留给读报告的人"))

        # ---- C14 自认的法定例外 ----
        adm = it.get("admission_exception")
        if adm not in ADMISSIONS:
            out.append(issue("C14", "error", iid,
                             "自认例外「%s」不在闭集" % adm,
                             "只能是 %s" % "／".join(ADMISSIONS)))
        else:
            blob = str(it.get("title") or "") + " " + " ".join(
                str(pmap[x].get("value_detail") or "") + " " + str(pmap[x].get("value"))
                for x in pids)
            hit = [k for k, kws in ADMISSION_TRIGGERS.items()
                   if any(w in blob for w in kws)]
            if hit and adm == ADM_NONE:
                out.append(issue("C14", "error", iid,
                                 "卷内出现 %s 信号，自认例外却写成「无」"
                                 % "／".join(ADMISSIONS[h][:6] for h in hit),
                                 "涉身份关系、公共利益、虚假诉讼嫌疑的，自认不生效（证据规定第 8 条），"
                                 "即使一方承认仍要审"))
            if adm != ADM_NONE and it.get("status") == STATUS_ADMITTED:
                out.append(issue("C14", "error", iid,
                                 "标了自认例外，状态却因自认关闭了",
                                 "第 8 条情形下自认不生效，争点不得关闭"))

        # ---- C15 结论位 ----
        slot = it.get("conclusion_slot")
        if slot not in SLOTS:
            out.append(issue("C15", "error", iid,
                             "结论位「%s」不在闭集" % slot,
                             "争点要落到判决的一个出口上：%s" % "／".join(SLOTS)))
        extra = it.get("conclusion_slot_extra") or []
        if not isinstance(extra, list):
            out.append(issue("C15", "error", iid, "结论位附加项不是数组", "写成 []"))
            extra = []
        for e in extra:
            if e not in SLOTS:
                out.append(issue("C15", "error", iid,
                                 "附加结论位「%s」不在闭集" % e, "只能是 %s" % "／".join(SLOTS)))
            elif e == slot:
                out.append(issue("C15", "error", iid,
                                 "附加结论位与主结论位重复（%s）" % e,
                                 "主位写一个，其余写进附加项；重复说明没想清主影响在哪"))

        # ---- C16 推定 ----
        pre = it.get("presumption")
        if pre not in PRESUMPTIONS:
            out.append(issue("C16", "error", iid,
                             "推定类型「%s」不在闭集" % pre,
                             "只能是 %s" % "／".join(PRESUMPTIONS)))
        elif pre == PRESUMPTION_LEGAL:
            basis = str(it.get("presumption_basis") or "").strip()
            if len(basis) < PRESUMPTION_BASIS_MIN:
                out.append(issue("C16", "error", iid,
                                 "标为法律推定，但没写依据",
                                 "法律推定必须写明推定规范（条文或约定条款），"
                                 "否则与事实推定混为一谈，反驳方的举证要求会写错"))
    return out


# --------------------------------------------------------------------------
# C17 程序事项：不进图谱，单列
# --------------------------------------------------------------------------
def check_procedural(l2, issues_):
    out = []
    rows = l2.get("procedural_matters") or []
    seen = set()
    if not isinstance(rows, list):
        return [issue("C17", "error", "procedural_matters",
                      "程序事项不是数组", "写成 []，没有就留空数组")]
    for r in rows:
        iid = r.get("item_id") or "(无编号)"
        if not r.get("item_id"):
            out.append(issue("C17", "error", iid, "程序事项没有编号",
                             "一项一个编号，便于当庭逐项核对"))
        if iid in seen:
            out.append(issue("C17", "error", iid, "程序事项编号重复", "一事项一编号"))
        seen.add(iid)
        if r.get("type") not in PROCEDURAL_TYPES:
            out.append(issue("C17", "error", iid,
                             "类型「%s」不在闭集" % r.get("type"),
                             "只能是 %s" % "／".join(PROCEDURAL_TYPES)))
        if r.get("status") not in PROCEDURAL_STATUS:
            out.append(issue("C17", "error", iid,
                             "状态「%s」不在闭集" % r.get("status"),
                             "只能是 %s" % "／".join(PROCEDURAL_STATUS)))
        if not r.get("ref") and len(str(r.get("why") or "").strip()) < 10:
            out.append(issue("C17", "error", iid,
                             "程序事项既没有出处，也没有写理由",
                             "给页／段出处，或写清为什么列为待处理"))
        hit = [w for w in OUT_OF_SCOPE_TERMS
               if w in str(r.get("why") or "") or w in str(r.get("type") or "")]
        if hit:
            out.append(issue("C17", "error", iid,
                             "写了本层范围外的事项（%s）" % "、".join(hit),
                             "本层只审证据卷宗，到庭、送达、释明、合并审理"
                             "属审理信息，不在输入里。删掉这一项，"
                             "不要用「卷内未载」把它变成一条待办——"
                             "那会让人以为卷宗缺页"))

    if any(it.get("resolution_path") == "expert" for it in issues_) \
            and not any(r.get("type") == "expert" for r in rows):
        out.append(issue("C17", "gap", "procedural_matters",
                         "有争点要靠鉴定解决，但程序事项里没有鉴定一项",
                         "鉴定事项、检材、举证责任方须单列，否则争点写了「需鉴定」"
                         "却没人知道鉴什么"))
    if any(it.get("kind") == "procedure" for it in issues_):
        out.append(issue("C17", "error", "issues",
                         "有争点写成了「程序事项」类型",
                         "管辖、追加当事人、鉴定、举证期限不进争点图谱，"
                         "改放 procedural_matters"))
    return out


# --------------------------------------------------------------------------
# C18 印证：同一条命题有几种独立来源
# --------------------------------------------------------------------------
STATEMENT_DOC_TYPES = ("诉讼文书",)   # 起诉状／答辩状／代理词：双方陈述，不算独立来源


def check_corroborations(l2, props, cmps, facts):
    out = []
    corr = l2.get("corroborations") or []
    pmap = {p["prop_id"]: p for p in props}
    docs = {d.get("doc_id"): d for d in facts.get("documents", []) or []}
    refs = {r.get("ref_id"): r for r in facts.get("refs", []) or [] if r.get("ref_id")}
    groups = []

    for k, c in enumerate(corr, 1):
        tag = "印证%02d" % k
        pids = [x for x in (c.get("prop_ids") or []) if x in pmap]
        if len(set(pids)) < 2:
            out.append(issue("C18", "error", tag,
                             "印证组只有 %d 条命题" % len(set(pids)),
                             "印证说的是同一条事实被两处以上指向；一条不构成印证"))
            continue
        keys = {(pmap[x].get("subject"), pmap[x].get("predicate")) for x in pids}
        if len(keys) > 1:
            out.append(issue("C18", "error", tag,
                             "印证组里的命题不是同一个对象、同一个谓词",
                             "不同谓词之间是同向支持，不是印证；混在一起会把"
                             "「两条不同的好消息」算成「一条事实有两处印证」"))
            continue
        groups.append(set(pids))

        dids = {refs.get(s, {}).get("doc_id") for s in (c.get("sources") or [])}
        dids.discard(None)
        # 自认不产生新的证据：一方主张、对方承认，仍是同一个来源
        has_admit = any(pmap[x].get("posture") == "admit" for x in pids)
        indep = (not has_admit) and len(dids) > 1 and any(
            (docs.get(d) or {}).get("doc_type") not in STATEMENT_DOC_TYPES for d in dids)
        if bool(c.get("independent")) != bool(indep):
            out.append(issue("C18", "error", tag,
                             "独立性标为「%s」，按出处算应为「%s」"
                             % ("独立" if c.get("independent") else "非独立",
                                "独立" if indep else "非独立"),
                             "独立性由程序按两条算：来源不能全是起诉状、答辩状"
                             "（那是双方陈述），且不能有一方是自认"
                             "（自认只是承认对方主张，不产生第二个证据）"))
        if not str(c.get("note") or "").strip():
            out.append(issue("C18", "error", tag, "没有写印证说明",
                             "写清这组是同向支持还是当事人陈述一致"))

    for c in cmps:
        if c["result"] != "identical":
            continue
        a, b = c["a"]["prop_id"], c["b"]["prop_id"]
        if not any(a in g and b in g for g in groups):
            out.append(issue("C18", "gap", c["cmp_id"],
                             "%s 有两条取值相同的命题，但没有进印证表"
                             % c["predicate_name"],
                             "取值相同就是印证；不进印证表等于把这处支持关系丢了"))
    return out


# --------------------------------------------------------------------------
# C19 证据三性审查：真实性、合法性、关联性
# --------------------------------------------------------------------------
def check_admissibility(l2, facts, issues_):
    out = []
    ev_items = facts.get("evidence_items") or []
    review = l2.get("admissibility_review") or []

    if not isinstance(review, list):
        return [issue("C19", "error", "admissibility_review",
                      "三性审查不是数组", "写成 []，没有就留空数组")]

    ev_ids = {e.get("evidence_id") for e in ev_items if e.get("evidence_id")}
    rev_seen = set()
    issue_by_id = {i.get("issue_id"): i for i in issues_}

    for r in review:
        eid = r.get("evidence_id")
        tag = eid or "(无编号)"
        if not eid:
            out.append(issue("C19", "error", tag,
                             "三性审查没有写 evidence_id",
                             "每条三性记录必须指向证据编目里的一份证据"))
            continue
        if eid in rev_seen:
            out.append(issue("C19", "error", eid, "同一份证据的三性审查写了两遍",
                             "一份证据一条三性记录"))
        rev_seen.add(eid)
        if eid not in ev_ids:
            out.append(issue("C19", "error", eid,
                             "evidence_id 不在证据编目里",
                             "三性审查只能针对 evidence_items 里的证据，不许自造"))

        # ---- 真实性 ----
        au = r.get("authenticity") or {}
        ast = au.get("status")
        if ast not in AUTH_STATUSES:
            out.append(issue("C19", "error", tag,
                             "真实性状态「%s」不在闭集" % ast,
                             "只能是 %s" % "／".join(AUTH_STATUSES)))
        elif ast in (AUTH_DISPUTED, AUTH_QUESTIONABLE):
            iid = au.get("issue_id")
            if iid:
                it = issue_by_id.get(iid)
                if not it:
                    out.append(issue("C19", "error", tag,
                                     "真实性有争议，但引用的争点 %s 不存在" % iid,
                                     "挂一个真实存在的争点号"))
                elif it.get("kind") != "authenticity":
                    out.append(issue("C19", "error", tag,
                                     "真实性有争议，但挂的争点 %s 不是真实性争点" % iid,
                                     "真实性争议只能挂 authenticity 类争点"))
            elif len(str(au.get("note") or "").strip()) < 6:
                out.append(issue("C19", "error", tag,
                                 "真实性有争议／存疑，但既没挂争点也没说明",
                                 "要么挂 authenticity 争点，要么写清为何不构成争点"
                                 "（如已由鉴定解决、已补正）"))

        # ---- 合法性 ----
        lg = r.get("legality") or {}
        lgs = lg.get("status")
        if lgs not in LEG_STATUSES:
            out.append(issue("C19", "error", tag,
                             "合法性状态「%s」不在闭集" % lgs,
                             "只能是 %s" % "／".join(LEG_STATUSES)))
        elif lgs in (LEG_QUESTIONABLE, LEG_INADMISSIBLE):
            ground = lg.get("ground")
            if ground not in LEG_GROUNDS:
                out.append(issue("C19", "error", tag,
                                 "合法性存疑／应排除，但事由「%s」不在闭集" % ground,
                                 "只能是 %s" % "／".join(LEG_GROUNDS)))
            elif ground == LEG_GROUND_NONE:
                out.append(issue("C19", "error", tag,
                                 "合法性存疑／应排除，但事由写成「无」",
                                 "写清具体事由：非法取证／形式不合／无法核对原件／其他"))
            if len(str(lg.get("note") or "").strip()) < 6:
                out.append(issue("C19", "error", tag,
                                 "合法性存疑／应排除，但没写说明",
                                 "写清问题在哪、影响是什么"))

        # ---- 关联性 ----
        rl = r.get("relevance") or {}
        rls = rl.get("status")
        if rls not in REL_STATUSES:
            out.append(issue("C19", "error", tag,
                             "关联性状态「%s」不在闭集" % rls,
                             "只能是 %s" % "／".join(REL_STATUSES)))
        elif rls in (REL_IRRELEVANT, REL_UNCLEAR):
            if len(str(rl.get("note") or "").strip()) < 6:
                out.append(issue("C19", "error", tag,
                                 "关联性存疑／无关，但没写说明",
                                 "写清为什么与待证事实无关或关联不明"))

    # ---- 全覆盖：每份证据都要过三性这道门槛 ----
    missing = ev_ids - rev_seen
    if missing:
        out.append(issue("C19", "error", "admissibility_review",
                         "有 %d 份证据没有三性审查（%s）"
                         % (len(missing), "、".join(sorted(missing))),
                         "每份证据都要过三性这道门槛，漏一份等于放它直接采信"))
    return out


# --------------------------------------------------------------------------
# 图谱
# --------------------------------------------------------------------------
def build_graph(props, cmps, issues_, vmap):
    nodes, edges = [], []
    pmap = {p["prop_id"]: p for p in props}
    used_p = set()
    used_f = set()

    for it in issues_:
        nodes.append({"id": it["issue_id"], "type": "issue",
                      "label": it.get("title", ""),
                      "kind": it.get("kind"), "status": it.get("status"),
                      "path": it.get("resolution_path")})
        if it.get("element"):
            used_f.add(it["element"])
            edges.append({"from": it["issue_id"], "to": it["element"],
                          "rel": "belongs_to"})
        for pid in it.get("prop_ids") or []:
            if pid in pmap:
                used_p.add(pid)
                edges.append({"from": pid, "to": it["issue_id"], "rel": "raises"})

    for pid in sorted(used_p):
        p = pmap[pid]
        # 谓词可能在闭集外（那本身就是 C02 要报的错），取名字时不能假定一定查得到，
        # 否则校验器会在报错之前先崩，C02 永远出不来。
        _pred = PREDICATE_MAP.get(p.get("predicate")) or {}
        nodes.append({"id": pid, "type": "prop", "label": _pred.get("name") or str(p.get("predicate")),
                      "value": p.get("value"), "by": p.get("asserted_by"),
                      "subject": p.get("subject"), "ref": p.get("ref")})
    for f in sorted(used_f):
        nodes.append({"id": f, "type": "element", "label": f})

    for c in cmps:
        if vmap.get(c["cmp_id"], {}).get("verdict") not in (VERDICT_REAL, VERDICT_SAME_SOURCE):
            continue
        edges.append({"from": c["a"]["prop_id"], "to": c["b"]["prop_id"],
                      "rel": "conflicts_with", "cmp_id": c["cmp_id"],
                      "delta": c.get("delta")})
    return {"nodes": nodes, "edges": edges,
            "n_nodes": len(nodes), "n_edges": len(edges)}


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def run(facts, l2, l3_res=None):
    idx = build_index(facts)
    props = l2.get("propositions") or []
    verdicts = l2.get("verdicts") or []
    issues_ = l2.get("issues") or []
    corr = l2.get("corroborations") or []

    out = []
    out += check_props(props, idx)
    cmps, groups = pair_all(props, idx)
    v_issues, vmap = check_verdicts(cmps, verdicts)
    out += v_issues
    out += check_issues(issues_, cmps, props, vmap)
    out += check_cross(issues_, l3_res)
    out += check_fields(issues_, props, facts)
    out += check_procedural(l2, issues_)
    out += check_corroborations(l2, props, cmps, facts)
    out += check_admissibility(l2, facts, issues_)

    # C13 反向：有答辩必有否认。全案一条否认都没有，多半是把答辩整段吞了
    has_pleading = any((d.get("doc_type") or "") in ("诉讼文书",)
                       for d in facts.get("documents", []) or [])
    if props and has_pleading and not any(p.get("posture") == "deny" for p in props):
        out.append(issue("C13", "gap", "propositions",
                         "卷内有答辩文书，但一条否认型命题都没有",
                         "答辩最常见的内容就是否认；一条都没抽出来，"
                         "说明只读了诉请没读答辩，争点会系统性偏少"))

    for o in out:
        if "severity" not in o:
            o["severity"] = "error"
    n_err = sum(1 for o in out if o["severity"] == "error")

    res = {
        "issues": out,
        "counts": {"error": n_err, "gap": len(out) - n_err},
        "props": {
            "n": len(props),
            "by_predicate": {},
            "subjects": len({p.get("subject") for p in props}),
            "assertants": sorted({p.get("asserted_by") for p in props if p.get("asserted_by")}),
        },
        "pairs": {
            "total": len(cmps),
            "identical": sum(1 for c in cmps if c["result"] == "identical"),
            "compatible": sum(1 for c in cmps if c["result"] == "compatible"),
            "partial": sum(1 for c in cmps if c["result"] == "partial"),
            "incompatible": sum(1 for c in cmps if c["result"] == "incompatible"),
            "unparsable": sum(1 for c in cmps if c["result"] == "unparsable"),
            "groups": len(groups),
            "unpaired": [k[0] + " · " + k[1] for k, v in groups.items() if len(v) < 2],
        },
        "verdicts": {k: sum(1 for v in vmap.values() if v.get("verdict") == k)
                     for k in VERDICTS},
        "comparisons": cmps,
        "corroborations": corr,
        "corroborations_independent": sum(1 for c in corr if c.get("independent")),
        "procedural": {
            "total": len(l2.get("procedural_matters") or []),
            "by_status": {k: sum(1 for r in (l2.get("procedural_matters") or [])
                                 if r.get("status") == k)
                          for k in PROCEDURAL_STATUS},
        },
        "admissibility": {
            "evidence_total": len(facts.get("evidence_items") or []),
            "reviewed": len(l2.get("admissibility_review") or []),
            "authenticity": {k: sum(1 for r in (l2.get("admissibility_review") or [])
                                    if (r.get("authenticity") or {}).get("status") == k)
                             for k in AUTH_STATUSES},
            "legality": {k: sum(1 for r in (l2.get("admissibility_review") or [])
                               if (r.get("legality") or {}).get("status") == k)
                         for k in LEG_STATUSES},
            "relevance": {k: sum(1 for r in (l2.get("admissibility_review") or [])
                                if (r.get("relevance") or {}).get("status") == k)
                          for k in REL_STATUSES},
        },
        "burden": {k: sum(1 for i in issues_ if i.get("status") == STATUS_OPEN
                          and (i.get("burden_on") or "未写") == k)
                   for k in sorted({i.get("burden_on") or "未写" for i in issues_})},
        "graph": build_graph(props, cmps, issues_, vmap),
        "issues_out": [it for it in issues_],
    }
    # 按谓词计数（单独算，避免上面那段多余表达式）
    cnt = defaultdict(int)
    for p in props:
        cnt[p.get("predicate")] += 1
    res["props"]["by_predicate"] = dict(sorted(cnt.items(), key=lambda x: -x[1]))
    return res


def render(res):
    p = res["pairs"]
    pr = res["props"]
    print(pad("编号", 6) + pad("性质", 6) + pad("结果", 6) + "说明")
    print("-" * 88)
    names = {
        "C01": "命题主语不合法或重复",
        "C02": "谓词越出闭集",
        "C03": "值类型与谓词不匹配",
        "C04": "缺出处或出处查不到",
        "C05": "不相容候选未裁定或裁定不合法",
        "C06": "争点不成立（无候选／单方／无真冲突）",
        "C07": "部分自认未拆出已认与争议",
        "C08": "与证据层对账不一致",
        "C09": "争点类型与解决路径矛盾",
        "C10": "争点未挂要件或状态不合法",
        "C11": "举证责任缺失、越权或落错方",
        "C12": "失败语义缺失或与举证责任矛盾",
        "C13": "否认只表态、没落到具体取值",
        "C14": "自认的法定例外未处理",
        "C15": "结论位缺失或越出闭集",
        "C16": "推定类型缺失或法律推定无依据",
        "C17": "程序事项未单列或不合规",
        "C18": "印证结构未建立或独立性标错",
        "C19": "三性审查漏证据或状态不合规",
    }
    by = defaultdict(list)
    for o in res["issues"]:
        by[o["code"]].append(o)
    sev_name = {"error": "结构", "gap": "缺口"}
    for code in sorted(names):
        rows = by.get(code, [])
        sev = sev_name.get(rows[0]["severity"], "—") if rows else "—"
        print(pad(code, 6) + pad(sev, 6) + pad("通过" if not rows else "有漏", 6)
              + "%s（%d 处）" % (names[code], len(rows)))
    for code in sorted(by):
        rows = by[code]
        print("\n[%s·%s] %s" % (code, sev_name.get(rows[0]["severity"], "—"), names[code]))
        for r in rows[:10]:
            print("    %-14s %s" % (r["where"], r["why"]))
            print("    %-14s → %s" % ("", r["fix"]))
        if len(rows) > 10:
            print("    ……另有 %d 处" % (len(rows) - 10))

    print("\n" + "=" * 88)
    print("分母（由程序按 subject × 谓词 全量铺开，不从裁定或争点反推）")
    print("-" * 88)
    print("命题 %d 条，涉及 %d 个对象、%d 个主张方"
          % (pr["n"], pr["subjects"], len(pr["assertants"])))
    print("可配对组 %d 个，实际比较 %d 对：相同 %d／相容 %d／部分自认 %d／"
          "不相容 %d／无法比较 %d"
          % (p["groups"], p["total"], p["identical"], p["compatible"],
             p["partial"], p["incompatible"], p["unparsable"]))
    if p["unpaired"]:
        print("只有一条命题、无从比较的对象 %d 个（单方陈述，不构成争点）："
              % len(p["unpaired"]))
        for u in p["unpaired"][:8]:
            print("    " + u)
    v = res["verdicts"]
    print("裁定：真冲突 %d／可解释 %d／部分自认 %d／同源异读 %d／错配 %d"
          % (v[VERDICT_REAL], v[VERDICT_EXPLAINED], v[VERDICT_PARTIAL],
             v[VERDICT_SAME_SOURCE], v[VERDICT_MISGROUP]))

    g = res["graph"]
    print("\n图谱：%d 个节点、%d 条边" % (g["n_nodes"], g["n_edges"]))
    for it in res["issues_out"]:
        if it.get("status") != STATUS_OPEN:
            continue
        print("   %s %s ｜%s｜%s｜举证 %s｜%s → %s"
              % (it["issue_id"], it.get("title", "")[:24],
                 ISSUE_KINDS.get(it.get("kind"), "?"),
                 PATHS.get(it.get("resolution_path"), "?"),
                 it.get("burden_on") or "未写",
                 FAILURE_MODES.get(it.get("failure_mode"), "未写"),
                 it.get("element")))

    corr = res.get("corroborations") or []
    if corr:
        n_ind = sum(1 for c in corr if c.get("independent"))
        print("\n印证：%d 组，其中独立来源 %d 组" % (len(corr), n_ind))
        if n_ind == 0:
            print("   全部为非独立来源（当事人陈述一致）：本案没有一处事实被两份以上"
                  "不同种类的证据指向")

    adm = res.get("admissibility") or {}
    if adm:
        au = adm.get("authenticity") or {}
        lg = adm.get("legality") or {}
        rl = adm.get("relevance") or {}
        print("\n三性审查：%d 份证据已审（共 %d 份）"
              % (adm.get("reviewed", 0), adm.get("evidence_total", 0)))
        print("   真实性：无争议 %d／有争议 %d／存疑 %d"
              % (au.get("undisputed", 0), au.get("disputed", 0),
                 au.get("questionable", 0)))
        print("   合法性：合法 %d／存疑 %d／应排除 %d"
              % (lg.get("ok", 0), lg.get("questionable", 0),
                 lg.get("inadmissible", 0)))
        print("   关联性：有关 %d／无关 %d／存疑 %d"
              % (rl.get("relevant", 0), rl.get("irrelevant", 0),
                 rl.get("unclear", 0)))

    n_err = res["counts"]["error"]
    if n_err:
        print("\n结构错误 %d 处（产物要返工）；对账缺口 %d 处（写进报告，不改产物）"
              % (n_err, res["counts"]["gap"]))
    else:
        print("\n结构错误 0 处；对账缺口 %d 处（写进报告，不改产物）"
              % res["counts"]["gap"])
    if res["counts"]["gap"]:
        print("对账缺口不是校验失败——它记的是两层结论对不上，要人判改哪一层。")
    return n_err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--l2", required=True)
    ap.add_argument("--l3", default="", help="L3 校验结果 09_checks/l3.json，用于对账")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    l2 = json.loads(Path(args.l2).read_text(encoding="utf-8"))
    l3_res = json.loads(Path(args.l3).read_text(encoding="utf-8")) if args.l3 else None
    res = run(facts, l2, l3_res)
    bad = render(res)
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
