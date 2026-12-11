#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_field_guide.py —— 《字段对照说明》的装配工 v1

这份产物是给**不懂代码的法官**读的。它的难点不在翻译英文，在说清容易混的地方。
所以真正值钱的是"每个字段在卷宗里对应什么、本案是什么值"，那部分由人写；
本脚本只做三件机械活，做完这三件，人写的部分就不容易错：

  1. **索引**：从 field-glossary.json 生成第九节。索引必须程序生成——
     手写的索引会与字段清单脱节，脱节的索引比没有索引更糟：它让人以为查过了。
  2. **速查**：把本案的关键值从三层 JSON 里捞出来，列成一张表。
     填模板时不用再翻三个文件，也不会把 1400000 抄成 140000。
  3. **覆盖自检**：三层 JSON 里出现的字段，索引里有没有；索引里写了的，数据里有没有。
     两个方向都要查，只查一面会漏掉"索引写了但字段已改名"这种。

四条检查：

  G01  数据里有、索引里没有        → 索引缺项，读者查到一半断线
  G02  索引里有、数据里没有        → 字段改名或从未实现，索引在骗人
  G03  正文还留着 ‹…› 占位         → 没填完就交付
  G04  正文缺 <!-- FIELD_INDEX -->  → 无处插入索引

用法：

  # 只做自检，不写文件
  python gen_field_guide.py --facts 06_facts.json --audit 07_audit.json \\
      --derived 08_derived.json --guide 11_字段对照说明.md

  # 生成索引并写回正文锚点
  python gen_field_guide.py ... --merge

  # 顺便把本案速查表落成文件，填模板时对着抄
  python gen_field_guide.py ... --merge --summary-out 11_summary.md
"""

import argparse
import json
import re
import sys
from pathlib import Path

# 这些不是字段名，是实例编号（closure 以借款号为键，sum_check.groups 里以序号为准）。
# 索引里逐个列出没有意义，自检时直接跳过。
ID_KEY_RE = re.compile(r"^(L\d+X?|D\d+|RP\d+|P\d+|E\d+|G\d+|S\d+|C\d+|A\d+|IA\d+|"
                       r"DOC\d+|CAR\d+|R\d+)$")

PLACEHOLDER_RE = re.compile(r"‹[^›]*›")
ANCHOR = "<!-- FIELD_INDEX -->"
ANCHOR_END = "<!-- /FIELD_INDEX -->"
# 成对标记之间是索引的容身之处。反复 --merge 只换中间，不会越插越多。
BLOCK_RE = re.compile(re.escape(ANCHOR) + r".*?" + re.escape(ANCHOR_END), re.S)


# --------------------------------------------------------------------------
# 读
# --------------------------------------------------------------------------
def collect_keys(obj, out=None, path=""):
    """递归收字段名。跳过 _meta（元数据，不是业务字段）。"""
    if out is None:
        out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "_meta":
                continue
            here = "%s.%s" % (path, k) if path else k
            out.setdefault(k, set()).add(path or "$")
            collect_keys(v, out, here)
    elif isinstance(obj, list):
        for v in obj:
            collect_keys(v, out, path + "[]")
    return out


def load_layers(args):
    layers = {}
    for name, p in (("facts", args.facts), ("audit", args.audit), ("derived", args.derived)):
        if p:
            layers[name] = json.loads(Path(p).read_text(encoding="utf-8"))
    return layers


def load_glossary(path):
    g = json.loads(Path(path).read_text(encoding="utf-8"))
    index = {}
    for grp in g.get("groups", []):
        for f in grp.get("fields", []):
            index[f] = grp
    optional = set((g.get("optional_fields") or {}).get("fields") or [])
    return g, index, optional


# --------------------------------------------------------------------------
# 一、索引
# --------------------------------------------------------------------------
def render_index(gloss, data_keys):
    """按 glossary 的 group 顺序出表。数据里没有的字段也照列——
    索引是给查的，不是给统计的；缺了反而让人以为这个字段不存在。"""
    lines = [
        "| 字段 | 中文 | 节 |",
        "|---|---|---|",
    ]
    for grp in gloss.get("groups", []):
        fields = grp.get("fields", [])
        if not fields:
            continue
        miss = [f for f in fields if f not in data_keys]
        cell = " / ".join("`%s`" % f for f in fields)
        if miss:
            # 只在整组都没有时标注，避免一行里挂一串脚注
            if len(miss) == len(fields):
                cell += "  ← 本案无此栏"
        lines.append("| %s | %s | %s |" % (cell, grp.get("cn", ""), grp.get("section", "")))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# 二、速查
# --------------------------------------------------------------------------
def count_of(obj, key):
    v = obj.get(key) if isinstance(obj, dict) else None
    return len(v) if isinstance(v, (list, dict)) else None


def dig(obj, path):
    """按 a.b[0].c 取值；取不到返回 None，不抛。"""
    cur = obj
    for seg in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if seg.startswith("["):
            i = int(seg[1:-1])
            if not isinstance(cur, list) or i >= len(cur):
                return None
            cur = cur[i]
        elif isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        else:
            return None
    return cur


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def render_summary(layers):
    facts = layers.get("facts") or {}
    audit = layers.get("audit") or {}
    derived = layers.get("derived") or {}
    out = ["## 本案速查（程序生成，供填模板时对照）", ""]

    case = facts.get("case") or {}
    if case:
        out += ["### 案件登记", "", "| 字段 | 值 |", "|---|---|"]
        for k in ("docket_no", "cause", "court", "filed_at", "page_total"):
            if k in case:
                out.append("| `%s` | %s |" % (k, fmt(case[k])))
        out.append("")

    # 条数：模板里满篇 ‹n›，全从这里取
    out += ["### 各表条数", "", "| 集合 | 条数 | 集合 | 条数 |", "|---|---|---|---|"]
    pairs = []
    for src, keys in ((facts, ["documents", "carriers", "refs", "parties", "claims",
                               "loans", "deliveries", "repayments", "allocations",
                               "interest_agreements", "securities", "settlements",
                               "evidence_items", "open_items"]),
                      (audit, ["identity_checks", "mappings", "assertions", "conflicts",
                               "gates", "carrier_review", "date_issues", "unresolved_alias",
                               "duplicate_checks", "sum_check"])):
        for k in keys:
            n = count_of(src, k)
            if n is not None:
                pairs.append((k, n))
    for i in range(0, len(pairs), 2):
        a = pairs[i]
        b = pairs[i + 1] if i + 1 < len(pairs) else ("", "")
        left = "| `%s` | %d " % (a[0], a[1]) if a[0] else "|  |  "
        right = "| `%s` | %d |" % (b[0], b[1]) if b[0] else "|  |  |"
        out.append(left + right)
    out.append("")

    bt = derived.get("balance_total") or {}
    if bt:
        out += ["### 合计", "", "| 字段 | 值 | 算式 |", "|---|---|---|"]
        for k, v in bt.items():
            if isinstance(v, dict):
                out.append("| `%s` | %s | %s |" % (k, fmt(v.get("v")), fmt(v.get("formula"))))
            else:
                out.append("| `%s` | %s |  |" % (k, fmt(v)))
        out.append("")

    cs = derived.get("closure_summary") or {}
    if cs:
        out += ["### 结清五态", "", "| 项 | 值 |", "|---|---|"]
        for k, v in cs.items():
            out.append("| `%s` | %s |" % (k, fmt(v)))
        out.append("")

    # 逐笔三数，模板"逐笔三数"一节要抄。
    # 值在 derived.loans 里（不在 facts.loans），且 gap_reason 是字符串不是 {v}。
    dloans = derived.get("loans") or []
    if dloans:
        out += ["### 逐笔", "",
                "| 借款 | 借条额 | 实到 | 差额 | 差额理由 | 已归还款 | 差额解释通 |",
                "|---|---|---|---|---|---|---|"]
        for l in dloans:
            def num(k):
                v = l.get(k)
                return fmt(v.get("v")) if isinstance(v, dict) else fmt(v)
            out.append("| `%s` | %s | %s | %s | %s | %s | %s |" % (
                l.get("loan_id"), fmt(l.get("agreed_amount")),
                num("actual_received"), num("gap"), num("gap_reason"),
                num("repaid_allocated"), fmt(l.get("gap_explained"))))
        out.append("")

    if case or pairs:
        out += ["> 这张表由 `gen_field_guide.py --summary-out` 生成，值与三层 JSON 同源。",
                "> 模板里的 `‹›` 按此表填，不要手抄数字。", ""]
    return "\n".join(out)


# --------------------------------------------------------------------------
# 三、自检
# --------------------------------------------------------------------------
def check(layers, gloss, gindex, optional, guide_text):
    issues = []
    data_keys = {}
    for name, obj in layers.items():
        collect_keys(obj, data_keys)
    names = {k for k in data_keys if not ID_KEY_RE.match(k)}

    # G01
    for k in sorted(names):
        if k not in gindex and k not in optional:
            where = sorted(data_keys[k])[:2]
            issues.append(dict(code="G01", level="fail", field=k,
                               why="数据里有这个字段，索引里没有：%s" % " / ".join(where),
                               fix="补进 templates/field-glossary.json 的某个 group"))

    # G02
    # 只给了部分层时，别的层的字段当然"数据里没出现"，这里会假报一片。
    # 所以层不齐就降成 info，不进统计——宁可不说，也不能让人去改一张本来正确的表。
    partial = len(layers) < 3
    for k in sorted(gindex):
        if k not in names and k not in optional:
            issues.append(dict(
                code="G02", level="info" if partial else "warn", field=k,
                why="索引里列了这个字段，但本次数据里没出现",
                fix="确认是本案为空（可接受），还是字段已改名（要改 glossary）"))

    # G03 / G04
    if guide_text is not None:
        holes = PLACEHOLDER_RE.findall(guide_text)
        if holes:
            issues.append(dict(code="G03", level="fail", field="-",
                               why="正文还留着 %d 处未填占位" % len(holes),
                               fix="按 --summary-out 的值填完；确无内容可填则写「无」",
                               samples=holes[:8]))
        if ANCHOR not in guide_text:
            issues.append(dict(code="G04", level="fail", field="-",
                               why="正文里没有 %s 锚点，索引插不进去" % ANCHOR,
                               fix="在第九节标题下加一行 %s" % ANCHOR))
    return issues, names


def render_issues(issues, n_layers=3):
    fails = [i for i in issues if i["level"] == "fail"]
    warns = [i for i in issues if i["level"] == "warn"]
    infos = [i for i in issues if i["level"] == "info"]
    print("-" * 88)
    print("自检：失败 %d 项，提示 %d 项%s" % (
        len(fails), len(warns),
        "，另有 %d 项因层不全暂不判" % len(infos) if infos else ""))
    if not fails and not warns:
        if infos:
            print("  本次只读了 %d 层（共 3 层），索引里另 %d 个字段的对错这次判断不了。"
                  % (n_layers, len(infos)))
            print("  三层齐了再跑一遍；已给的部分与索引一致。")
        else:
            print("  索引与数据一致，正文占位已填完。")
        return 0
    for group, title in ((fails, "失败（必须处理）"), (warns, "提示（确认一下）")):
        if not group:
            continue
        by = {}
        for i in group:
            by.setdefault(i["code"], []).append(i)
        print("\n%s" % title)
        for code in sorted(by):
            items = by[code]
            print("  %s × %d —— %s" % (code, len(items), items[0]["why"].split("：")[0])
                  if "：" in items[0]["why"] else "  %s × %d" % (code, len(items)))
            for i in items[:12]:
                print("     %-24s %s" % (i["field"], i["why"]))
            if len(items) > 12:
                print("     …还有 %d 项" % (len(items) - 12))
            print("     改法：%s" % items[0]["fix"])
            if items[0].get("samples"):
                print("     样本：%s" % " ".join(items[0]["samples"]))
    return len(fails)


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="生成《字段对照说明》的索引与速查，并做覆盖自检")
    ap.add_argument("--facts", help="06_facts.json")
    ap.add_argument("--audit", help="07_audit.json")
    ap.add_argument("--derived", help="08_derived.json")
    ap.add_argument("--glossary", default=None,
                    help="field-glossary.json，默认取 skill 的 templates 下那份")
    ap.add_argument("--guide", help="正文 md；给了才查占位与锚点")
    ap.add_argument("--merge", action="store_true", help="把索引写进正文锚点（会改 --guide 文件）")
    ap.add_argument("--summary-out", help="把本案速查表写成这个文件")
    ap.add_argument("--index-out", help="把索引节单独写成这个文件")
    ap.add_argument("--json", help="自检结果写成 JSON")
    ap.add_argument("--quiet", action="store_true", help="只输出结论，不列明细")
    args = ap.parse_args()

    if not (args.facts or args.audit or args.derived):
        ap.error("至少要给一个 --facts／--audit／--derived")

    here = Path(__file__).resolve().parent
    gloss_path = Path(args.glossary) if args.glossary else here.parent / "templates" / "field-glossary.json"
    if not gloss_path.exists():
        print("找不到字段词典：%s" % gloss_path, file=sys.stderr)
        sys.exit(2)

    gloss, gindex, optional = load_glossary(gloss_path)
    layers = load_layers(args)

    guide_text = None
    guide_path = Path(args.guide) if args.guide else None
    if guide_path:
        if not guide_path.exists():
            print("找不到正文：%s" % guide_path, file=sys.stderr)
            sys.exit(2)
        guide_text = guide_path.read_text(encoding="utf-8")

    issues, names = check(layers, gloss, gindex, optional, guide_text)
    index_md = render_index(gloss, names)

    if args.index_out:
        Path(args.index_out).write_text(index_md + "\n", encoding="utf-8")
        print("索引已写出：%s" % args.index_out)

    if args.summary_out:
        Path(args.summary_out).write_text(render_summary(layers) + "\n", encoding="utf-8")
        print("速查已写出：%s" % args.summary_out)

    if args.merge:
        if guide_text is None:
            print("--merge 需要同时给 --guide", file=sys.stderr)
            sys.exit(2)
        if ANCHOR not in guide_text:
            print("正文里没有 %s，无法插入。先在第九节标题下加一行。" % ANCHOR,
                  file=sys.stderr)
            sys.exit(2)
        block = "%s\n%s\n%s" % (ANCHOR, index_md, ANCHOR_END)
        if BLOCK_RE.search(guide_text):
            new = BLOCK_RE.sub(lambda m: block, guide_text, count=1)
        else:
            # 旧文件只有开标记：补一个结束标记，顺手把已插入的旧索引清掉
            head, tail = guide_text.split(ANCHOR, 1)
            tail = re.sub(r"^(\s*\|([^\n]*\|)?\n)+", "", tail)   # 去掉裸表格
            new = head + block + tail
        guide_path.write_text(new, encoding="utf-8")
        print("索引已写入 %s（%d 个字段组）" % (guide_path, len(gloss.get("groups", []))))

    if args.json:
        Path(args.json).write_text(json.dumps({
            "glossary": str(gloss_path),
            "layers": {k: str(v) for k, v in
                       (("facts", args.facts), ("audit", args.audit), ("derived", args.derived)) if v},
            "data_fields": len(names),
            "index_groups": len(gloss.get("groups", [])),
            "issues": issues,
            "failed": sum(1 for i in issues if i["level"] == "fail"),
            "warned": sum(1 for i in issues if i["level"] == "warn"),
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.quiet:
        bad = sum(1 for i in issues if i["level"] == "fail")
        print("自检：失败 %d，提示 %d" % (bad, sum(1 for i in issues if i["level"] == "warn")))
        sys.exit(1 if bad else 0)

    print("字段：数据里 %d 个（已排除实例编号），词典 %d 组" % (len(names), len(gloss.get("groups", []))))
    bad = render_issues(issues, len(layers))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
