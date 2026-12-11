#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stamp.py —— 给产物盖血缘章

读一个 JSON，补 `_meta`（步骤号、生产者、时间、上游文件及 sha256、规则版本），写回原文件。
`_meta` 一律放到最前，方便人先看到"这份东西是谁、依据什么做出来的"。

用法：
  python stamp.py --file 03_table_external.json --step 03 --producer model \
                  --input 02_frame.md [--input ...] [--rule-version L1-R1]
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def body_sha256(path):
    """正文指纹：JSON 去掉 _meta 后按 key 排序再算，别的文件返回 None。
    为什么：_meta 里有时间戳，只改元数据不该让下游全部判过期；
    但字段真变了必须报出来——所以按正文算。"""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    body = {k: v for k, v in d.items() if k != "_meta"}
    s = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--step", required=True)
    ap.add_argument("--producer", required=True, choices=["program", "model", "human"])
    ap.add_argument("--input", action="append", default=[])
    ap.add_argument("--rule-version", default="L1-R1")
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    f = Path(args.file)
    if not f.exists():
        print("文件不存在：%s" % f)
        sys.exit(2)
    data = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        print("顶层必须是 object，当前是 %s" % type(data).__name__)
        sys.exit(2)

    inputs = []
    for p in args.input:
        q = Path(p)
        if not q.is_absolute():
            # 先按产出文件所在目录找，再按 run 根找（09_checks/ 下的产物要能引用根目录的文件）
            cand = [f.parent / p, run_root(f) / p]
            q = next((c for c in cand if c.exists()), cand[0])
        if not q.exists():
            print("上游不存在：%s（也试过 run 根：%s）" % (q, run_root(f)))
            sys.exit(2)
        rel = os_rel(q, f.parent)
        item = {"path": rel, "sha256": sha256(q)}
        bh = body_sha256(q)
        if bh:
            item["body_sha256"] = bh
        inputs.append(item)

    meta = {
        "step": args.step,
        "producer": args.producer,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inputs": inputs,
        "rule_version": args.rule_version,
    }
    if args.note:
        meta["note"] = args.note

    # 盖章是覆盖写 _meta，但不能再把人工留痕冲掉。
    # migrations / notes 记的是"这一版为什么改"，比时间戳重要得多。
    old_meta = data.get("_meta") or {}
    for k in ("migrations", "notes", "supersedes"):
        if k in old_meta and k not in meta:
            meta[k] = old_meta[k]

    data = {"_meta": meta, **{k: v for k, v in data.items() if k != "_meta"}}
    f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已盖章 %s（step %s / %s / 上游 %d 个）" % (f.name, args.step, args.producer, len(inputs)))
    for i in inputs:
        print("   ← %s  %s…" % (i["path"], i["sha256"][:12]))


def run_root(f):
    """向上找含 00_manifest.json 的目录，找不到就用文件所在目录。"""
    d = f.parent
    for _ in range(4):
        if (d / "00_manifest.json").exists():
            return d
        if d.parent == d:
            break
        d = d.parent
    return f.parent


def os_rel(q, base):
    try:
        return str(q.resolve().relative_to(base.resolve())).replace("\\", "/")
    except Exception:
        return str(q)


if __name__ == "__main__":
    main()
