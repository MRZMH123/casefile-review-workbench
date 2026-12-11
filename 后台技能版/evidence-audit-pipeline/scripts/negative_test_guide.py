#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""negative_test_guide.py —— 字段索引自检的证伪 v1

一个恒说"一致"的自检比没有自检更糟：它让人以为核对过了。
所以四类已知不一致都要构造出来，逐类必须被抓到；
另要构造一类完全干净的样本，证明它不胡乱咬人。

四类必抓：
  H1 数据里有、词典里没有    → G01（索引缺项）
  H2 词典里有、数据里没有    → G02（索引在骗人）
  H3 正文还留着 ‹…› 占位     → G03（没填完就交付）
  H4 正文没有索引锚点        → G04（索引插不进去）

一类不许误杀：
  P1 完整、已合并、占位填完的正文 → 应全过

用法：
  python negative_test_guide.py --facts 06_facts.json --audit 07_audit.json \
      --derived 08_derived.json --guide 11_字段对照说明.md
"""

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_field_guide import (  # noqa: E402
    ANCHOR, ANCHOR_END, check, collect_keys, load_glossary,
)

HERE = Path(__file__).resolve().parent


def codes_of(issues, level=None):
    return {i["code"] for i in issues if level is None or i["level"] == level}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts", required=True)
    ap.add_argument("--audit", required=True)
    ap.add_argument("--derived", required=True)
    ap.add_argument("--guide", required=True, help="已填好并合并过索引的正文")
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    gloss, gindex, optional = load_glossary(
        args.glossary or HERE.parent / "templates" / "field-glossary.json")
    layers = {}
    for name, p in (("facts", args.facts), ("audit", args.audit), ("derived", args.derived)):
        layers[name] = json.loads(Path(p).read_text(encoding="utf-8"))
    guide = Path(args.guide).read_text(encoding="utf-8")

    keys = {}
    for obj in layers.values():
        collect_keys(obj, keys)

    rows = []

    def run(name, expect, layers_=None, gloss_=None, guide_=None):
        g = gloss_ or gloss
        gi = {f: grp for grp in g.get("groups", []) for f in grp.get("fields", [])}
        issues, _ = check(layers_ if layers_ is not None else layers, g, gi,
                          optional, guide if guide_ is None else guide_)
        # 不分级别收码：G02 是"提示"级，若只收 fail 会漏判它到底响没响。
        got = codes_of(issues)
        rows.append((name, expect, ", ".join(sorted(got)) or "无",
                     ("通过" if (expect in got if expect != "OK" else not got) else "**不符**")))

    # P1 干净样本
    run("P1 干净·已合并", "OK")

    # H1 删掉词典里的一个字段
    g1 = copy.deepcopy(gloss)
    target = None
    for grp in g1["groups"]:
        if len(grp["fields"]) > 2:
            target = grp["fields"].pop()          # 摘掉最后一个
            break
    run("H1 词典漏了 %s" % target, "G01", gloss_=g1)

    # H2 词典里塞一个数据里没有的字段
    g2 = copy.deepcopy(gloss)
    g2["groups"][0]["fields"].append("__ghost_field__")
    run("H2 词典多出 __ghost_field__", "G02", gloss_=g2)

    # H3 正文留占位
    run("H3 正文留占位", "G03", guide_=guide + "\n| `x` | ‹没填› |\n")

    # H4 正文没有锚点
    run("H4 删掉索引锚点", "G04",
        guide_=guide.replace(ANCHOR, "").replace(ANCHOR_END, ""))

    def wlen(s):
        return sum(2 if ord(c) > 127 else 1 for c in str(s))

    def pad(s, n):
        s = str(s)
        return s + " " * max(0, n - wlen(s))

    print(pad("类别", 30) + pad("期望", 7) + pad("实际", 10) + "结论")
    print("-" * 88)
    for name, expect, got, ok in rows:
        print(pad(name, 30) + pad(expect, 7) + pad(got, 10) + ok)

    miss = [r for r in rows if r[3] != "通过"]
    caught = sum(1 for r in rows if r[3] == "通过" and r[1] != "OK")
    should = sum(1 for r in rows if r[1] != "OK")
    print("-" * 88)
    print("该抓 %d 类，抓到 %d 类；不该误杀 %d 类，误杀 %d 类" % (
        should, caught, len(rows) - should,
        sum(1 for r in rows if r[3] != "通过" and r[1] == "OK")))

    if args.json:
        Path(args.json).write_text(json.dumps([{
            "case": n, "expect": e, "got": g, "ok": o == "通过"
        } for n, e, g, o in rows], ensure_ascii=False, indent=2), encoding="utf-8")

    if miss:
        print("\n不符的项：")
        for n, e, g, o in miss:
            print("  %s：期望 %s，实际 %s" % (n, e, g))
    sys.exit(1 if miss else 0)


if __name__ == "__main__":
    main()
