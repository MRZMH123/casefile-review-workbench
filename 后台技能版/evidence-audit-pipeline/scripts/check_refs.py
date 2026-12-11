#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_refs.py —— 出处校验器 v0

只做一件事：检查 refs 里每条出处指向的页码和原文，在卷宗全文里存不存在。

不做的事：不判断引用是否恰当、不评价原文能否支撑结论、不解释案情。
它只回答三个问题：
  1. 这份文书写存在吗？
  2. 这个页码在范围里吗？
  3. 这句原文，那一页上有吗？

用法：
  python check_refs.py --md 卷宗全文.md --refs refs.json [--json 结果.json]
"""

import argparse
import json
import re
import sys
from pathlib import Path


def load_pages(md_path):
    """按 <!-- Page N --> 切页，返回 {页码: 该页文本}。"""
    raw = Path(md_path).read_text(encoding="utf-8")
    parts = re.split(r"<!--\s*Page\s+(\d+)\s*-->", raw)
    pages = {}
    for i in range(1, len(parts), 2):
        pages[int(parts[i])] = parts[i + 1]
    return pages


def squeeze(s):
    """去掉全部空白。用于跨行、OCR 字间空格的情况。"""
    return re.sub(r"\s+", "", s)


def match_level(quote, page_text):
    """三级匹配：逐字 / 去空白后 / 找不到。"""
    if not quote or not page_text:
        return "missing"
    if quote in page_text:
        return "exact"
    if squeeze(quote) in squeeze(page_text):
        return "normalized"
    return "missing"


def check(refs_data, pages):
    docs = refs_data.get("documents", {})
    # 兼容两种写法：{doc_id: {...}} 与 [{doc_id: ...}, ...]
    if isinstance(docs, list):
        docs = {d.get("doc_id"): d for d in docs if isinstance(d, dict)}
    max_page = max(pages) if pages else 0
    results = []

    for ref in refs_data.get("refs", []):
        rid = ref.get("ref_id", "?")
        doc_id = ref.get("doc_id")
        page = ref.get("page")
        quote = ref.get("quote", "")

        if doc_id not in docs:
            status, detail = "fail", "文书写不存在：%s" % doc_id
        elif not isinstance(page, int) or page < 1 or page > max_page:
            status, detail = "fail", "页码越界：%s（全卷 1–%d）" % (page, max_page)
        elif not quote.strip():
            status, detail = "fail", "原文为空"
        elif len(squeeze(quote)) < 8:
            status, detail = "fail", "原文过短（去空白后 %d 字），不足以定位" % len(squeeze(quote))
        else:
            lvl = match_level(quote, pages.get(page, ""))
            if lvl == "exact":
                status, detail = "pass", "原文命中（逐字）"
            elif lvl == "normalized":
                status, detail = "pass_warn", "原文命中，但需去空白后才能对上"
            else:
                near = [p for p in (page - 1, page + 1)
                        if match_level(quote, pages.get(p, "")) != "missing"]
                if near:
                    status = "fail"
                    detail = "本页找不到，第 %s 页找到 → 疑似跨页或页码记错" % near
                else:
                    status = "fail"
                    detail = "本页及相邻页均找不到 → 疑似编造出处"

        results.append({
            "ref_id": rid,
            "doc_id": doc_id,
            "page": page,
            "status": status,
            "detail": detail,
            "quote": quote[:36],
        })

    return results


def wlen(s):
    return sum(2 if ord(c) > 127 else 1 for c in str(s))


def pad(s, n):
    s = str(s)
    return s + " " * max(0, n - wlen(s))


def render(results):
    header = (pad("编号", 6) + pad("文书", 8) + pad("页", 5) +
              pad("结果", 14) + "说明")
    print(header)
    print("-" * 80)
    for r in results:
        label = {"pass": "通过", "pass_warn": "通过（需规整）", "fail": "失败"}[r["status"]]
        print(pad(r["ref_id"], 6) + pad(r["doc_id"], 8) + pad(r["page"], 5) +
              pad(label, 14) + r["detail"])

    total = len(results)
    ok = sum(1 for r in results if r["status"] == "pass")
    warn = sum(1 for r in results if r["status"] == "pass_warn")
    bad = sum(1 for r in results if r["status"] == "fail")

    print("-" * 80)
    print("共 %d 条：逐字通过 %d，需规整通过 %d，失败 %d" % (total, ok, warn, bad))
    if bad:
        print("\n失败明细：")
        for r in results:
            if r["status"] == "fail":
                print("  %s（%s 第 %s 页）→ %s" % (r["ref_id"], r["doc_id"], r["page"], r["detail"]))
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, help="卷宗全文（带 <!-- Page N --> 标记）")
    ap.add_argument("--refs", required=True, help="refs 数据（json）")
    ap.add_argument("--json", default="", help="结果另存为 json（可选）")
    args = ap.parse_args()

    pages = load_pages(args.md)
    data = json.loads(Path(args.refs).read_text(encoding="utf-8"))
    results = check(data, pages)
    bad = render(results)

    if args.json:
        Path(args.json).write_text(
            json.dumps({"total_pages": len(pages), "results": results},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")

    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
