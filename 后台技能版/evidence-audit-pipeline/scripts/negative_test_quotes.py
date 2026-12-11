#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""negative_test_quotes.py —— 引证校验器自己的证伪 v1

一个只会说"通过"的校验器比没有校验器更危险：它让人以为查过了。
所以每类已知失败都要构造出来，逐类必须被抓到；
另外还要构造两类"看着像错、其实没错"的样本，证明它不胡乱咬人。

七类必抓：
  N1 改写一字          → Q02
  N2 两句拼一句（分号） → Q03
  N3 两句拼一句（省略号）→ Q03
  N4 同页重复，定不了位 → Q04
  N5 引文过短          → Q01
  N6 没交引文          → Q00
  N7 页码记错          → Q05

两类不许误杀：
  P1 脱敏符号写法不同（\* 与 ×× 与 ***）→ 应通过
  P2 引号样式不同（“” 与 「」）        → 应通过

用法：
  python negative_test_quotes.py --md 01_raw/fulltext_pdf.md
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_quotes import TextIndex, judge  # noqa: E402

MIN = 8


def pick(idx):
    """从真实卷宗里挑一句：够长、够干净、全文只出现一次。"""
    for s, e, kind, page in idx.segments:
        t = idx.raw[s:e].strip()
        if kind != "body" or not (30 <= len(t) <= 90):
            continue
        for sent in re.split(r"(?<=。)", t):
            sent = sent.strip()
            if not (20 <= len(sent) <= 60):
                continue
            if re.search(r"[“”「」《》*×\\|]", sent):
                continue
            hits = idx.find(sent)
            if len(hits) == 1:
                return sent, idx.page_at(hits[0][0])
    return None, None


def mutate(sent):
    """改一个字：把第一个汉字换成"某"。"""
    for i, ch in enumerate(sent):
        if "\u4e00" <= ch <= "\u9fa5":
            return sent[:i] + "某" + sent[i + 1:]
    return sent + "某"


def build(idx):
    sent, page = pick(idx)
    if not sent:
        raise SystemExit("全文里找不到合适的测试句（需 20–60 字、唯一、不含引号）")
    other, _ = pick_other(idx, sent)

    cases = []
    cases.append(("P0 原句照抄", {"quote": sent, "page": page}, "OK"))
    cases.append(("N1 改写一字", {"quote": mutate(sent), "page": page}, "Q02"))
    if other:
        cases.append(("N2 两句拼一句（分号）",
                      {"quote": sent + "；" + other, "page": page}, "Q03"))
        cases.append(("N3 两句拼一句（省略号）",
                      {"quote": sent[:10] + "……" + other[:10], "page": page}, "Q03"))
    cases.append(("N5 引文过短", {"quote": "被告", "page": page}, "Q01"))
    cases.append(("N6 没交引文", {"quote": "", "page": page}, "Q00"))
    cases.append(("N7 页码记错", {"quote": sent, "page": (page or 1) + 1}, "Q05"))
    return cases, sent, page


def pick_other(idx, exclude):
    for s, e, kind, page in idx.segments:
        t = idx.raw[s:e].strip()
        if kind != "body" or not (30 <= len(t) <= 90):
            continue
        for sent in re.split(r"(?<=。)", t):
            sent = sent.strip()
            if sent == exclude or not (20 <= len(sent) <= 60):
                continue
            if re.search(r"[“”「」《》*×\\|]", sent):
                continue
            if len(idx.find(sent)) == 1:
                return sent, page
    return None, None


# 内建夹具：重复句、脱敏符号、引号样式。真实卷宗里未必同时有这三种。
FIXTURE = """<!-- Page 1 -->

被告未再偿还任何款项。这一段是别的内容。

被告未再偿还任何款项。这一段也是别的内容。

执业证号：45******），鉴定人李××。

被告答辩称“同意分期偿还”。
"""


def fixture_cases():
    idx = TextIndex(FIXTURE)
    return idx, [
        ("N4 同页重复，定不了位", {"quote": "被告未再偿还任何款项", "page": 1}, "Q04"),
        ("P1 脱敏符号写法不同", {"quote": "执业证号：45×××），鉴定人李××。", "page": 1}, "OK"),
        ("P2 引号样式不同", {"quote": "被告答辩称「同意分期偿还」。", "page": 1}, "OK"),
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, help="卷宗全文")
    ap.add_argument("--json", default="", help="结果另存")
    args = ap.parse_args()

    idx = TextIndex(Path(args.md).read_text(encoding="utf-8"))
    cases, sent, page = build(idx)
    fidx, fcases = fixture_cases()

    rows = []
    for name, obj, expect in cases:
        r = judge(idx, obj, MIN)
        rows.append((name, expect, r["code"], r["detail"], r["code"] == expect,
                     (obj.get("quote") or "")[:34]))
    for name, obj, expect in fcases:
        r = judge(fidx, obj, MIN)
        rows.append((name, expect, r["code"], r["detail"], r["code"] == expect,
                     (obj.get("quote") or "")[:34]))

    def wlen(s):
        return sum(2 if ord(c) > 127 else 1 for c in str(s))

    def pad(s, n):
        s = str(s)
        return s + " " * max(0, n - wlen(s))

    print("测试句：%s（第 %s 页）" % (sent[:40], page))
    print()
    print(pad("类别", 24) + pad("期望", 7) + pad("实际", 7) + pad("结论", 8) + "说明")
    print("-" * 100)
    for name, expect, got, detail, ok, q in rows:
        print(pad(name, 24) + pad(expect, 7) + pad(got, 7) +
              pad("通过" if ok else "**不符**", 8) + detail[:44])

    miss = [r for r in rows if not r[4]]
    caught = sum(1 for r in rows if r[4] and r[1] != "OK")
    should = sum(1 for r in rows if r[1] != "OK")
    print("-" * 100)
    print("该抓 %d 类，抓到 %d 类；不该误杀 %d 类，误杀 %d 类" %
          (should, caught, len(rows) - should,
           sum(1 for r in rows if not r[4] and r[1] == "OK")))

    if args.json:
        Path(args.json).write_text(json.dumps([{
            "case": n, "expect": e, "got": g, "detail": d, "ok": o, "quote": q
        } for n, e, g, d, o, q in rows], ensure_ascii=False, indent=2), encoding="utf-8")

    if miss:
        print("\n不符的项：")
        for n, e, g, d, o, q in miss:
            print("  %s：期望 %s，实际 %s —— %s" % (n, e, g, d))
    sys.exit(1 if miss else 0)


if __name__ == "__main__":
    main()
