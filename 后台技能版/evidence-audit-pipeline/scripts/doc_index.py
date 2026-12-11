#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc_index.py —— 文书结构索引 v1

为什么要有这一步：

  引证出错，最常见的一种不是"引错"，是"没回头"。
  文书中的目录项、当事人角色字段、签字栏等应保留其原页位置，
  正文通篇只用"原告""答辩人"这类角色称呼，不再重复姓名。
  模型顺着往下读，读到"答辩人"时就在附近找"答辩人是谁"，
  附近当然没有——于是要么留空，要么从别处猜一个。

  这个脚本把每份材料先切成段，标明哪几段是首部、哪几段是落款、
  哪几段是表格行，再把首部里的"角色：姓名"抽成一份候选名册。
  有了这张地图，抽字段时就知道该回哪里去引。

产出 `01b_index.json`：

  segments  每段的起止字符、页码、类型（header/body/footer/row）
  roster    首部里抽出来的"角色 → 姓名"候选，供模型确认后全篇复用
  stats     各类段的数量，以及"有身份栏却没有落款"这类结构异常

段号是本工具口径（按空行切）。跨工具对不上很正常，引用时以 `quote` 为准，
段号只作导航。

用法：
  python doc_index.py --md 01_raw/fulltext_pdf.md --out 01b_index.json
  python doc_index.py --md ... --print
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_quotes import TextIndex  # noqa: E402

ROLE_RE = re.compile(
    r"(原\s*告|被\s*告[一二三四五六]?|答辩人|被答辩人|申请人|被申请人|"
    r"上诉人|被上诉人|第三人|反诉原告|反诉被告|借款人|出借人|保证人)"
    r"\s*[：:]\s*([\u4e00-\u9fa5]{2,4})"
)


def build_roster(idx):
    """只从首部段抽。正文里"原告"后面跟的是动词，不是姓名，抽了也没用。"""
    roster = []
    seen = set()
    for i, (s, e, kind, page) in enumerate(idx.segments, 1):
        if kind != "header":
            continue
        text = idx.raw[s:e]
        for m in ROLE_RE.finditer(text):
            role = re.sub(r"\s+", "", m.group(1))
            name = m.group(2)
            key = (role, name)
            if key in seen:
                continue
            seen.add(key)
            roster.append({
                "role": role,
                "name": name,
                "seg_id": i,
                "page": page,
                "quote": text.strip()[:60],
            })
    return roster


def anomalies(idx, segments, roster):
    """结构异常：有身份栏但没有落款，或者有表格行但没归到任何页。"""
    out = []
    kinds = {}
    for s, e, k, p in segments:
        kinds[k] = kinds.get(k, 0) + 1
    if kinds.get("header") and not kinds.get("footer"):
        out.append("有身份栏但没有识别到落款段——签名、捺印、日期可能被并进了正文，"
                   "引'谁做的'时要自己确认落款在哪")
    if not roster:
        out.append("首部没抽到任何'角色：姓名'——要么这份材料确实没有身份栏，"
                   "要么身份栏的写法不在识别范围内（如'申请人信息''当事人基本情况'表格式），"
                   "这类要人工补一份名册")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, help="卷宗全文（带 <!-- Page N --> 标记）")
    ap.add_argument("--out", default="", help="索引写到哪（default: 不写文件）")
    ap.add_argument("--print", action="store_true", dest="show", help="打印人读版摘要")
    args = ap.parse_args()

    raw = Path(args.md).read_text(encoding="utf-8")
    idx = TextIndex(raw)
    segments = idx.segments

    payload = {
        "pages": len(idx.page_marks),
        "segment_count": len(segments),
        "segments": [
            {
                "seg_id": i,
                "page": p,
                "kind": k,
                "start": s,
                "end": e,
                "chars": e - s,
                "head": idx.raw[s:e].strip().splitlines()[0][:80],
            }
            for i, (s, e, k, p) in enumerate(segments, 1)
        ],
        "roster": build_roster(idx),
        "stats": {},
        "warnings": anomalies(idx, segments, build_roster(idx)),
    }
    for _, _, k, _ in segments:
        payload["stats"][k] = payload["stats"].get(k, 0) + 1

    if args.show:
        print("共 %d 页、%d 段" % (payload["pages"], payload["segment_count"]))
        print("段类型：" + "，".join("%s %d" % (k, v)
                                     for k, v in sorted(payload["stats"].items())))
        print()
        print("角色名册（从首部抽，需模型确认）：")
        if payload["roster"]:
            for r in payload["roster"]:
                print("  %-6s %-4s  p%-3s 段%-4s %s" %
                      (r["role"], r["name"], r["page"], r["seg_id"], r["quote"][:34]))
        else:
            print("  （无）")
        print()
        print("可引来源地图（首部与落款，抽主体类字段应当回这里）：")
        for seg in payload["segments"]:
            if seg["kind"] in ("header", "footer"):
                print("  段%-4s p%-3s %-6s %s" %
                      (seg["seg_id"], seg["page"], seg["kind"], seg["head"][:56]))
        if payload["warnings"]:
            print()
            print("结构异常：")
            for w in payload["warnings"]:
                print("  · " + w)

    if args.out:
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        print("已写入 %s" % args.out)


if __name__ == "__main__":
    main()
