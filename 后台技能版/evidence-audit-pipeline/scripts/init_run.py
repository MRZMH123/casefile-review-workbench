#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""init_run.py —— 建一次运行目录，并校验产物血缘

两个功能：
  --new     建 runs/<时间>_<案件>/ 目录，写 00_manifest.json（含源文件 sha256）
  --verify  逐个检查每个产物的 _meta.inputs.sha256，看上游有没有被改过

用法：
  python init_run.py --new 案例三 --source 卷宗.pdf --base ../../../runs
  python init_run.py --verify runs/2026-12-02T1630_案例三
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

LAYOUT = [
    "01_raw", "09_checks",
]

FILES = [
    "02_frame.md", "03_table_external.json", "04_table_rule.json",
    "05_alignment.json", "06_facts.json", "07_audit.json",
    "08_derived.json", "10_report.md",
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def body_sha256(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    body = {k: v for k, v in d.items() if k != "_meta"}
    s = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def new_run(case, source, base):
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M")
    run_id = "%s_%s" % (stamp, case)
    root = Path(base) / run_id
    if root.exists():
        print("目录已存在：%s —— 重跑请换一个案件标识，不许覆盖" % root)
        sys.exit(2)

    for d in LAYOUT:
        (root / d).mkdir(parents=True, exist_ok=True)

    src = Path(source)
    if not src.exists():
        print("源文件不存在：%s" % src)
        sys.exit(2)

    manifest = {
        "run_id": run_id,
        "case": case,
        "source_file": {
            "path": str(src),
            "sha256": sha256(src),
            "bytes": src.stat().st_size,
        },
        "rule_version": "L1-R1",
        "schema_version": "facts-v1 / audit-v1",
        "mode": "审查",
        "modes": {
            "step0": "program", "step1": "program+model", "step2": "model",
            "step3": "program", "step4": "program+model", "step5": "model",
            "step6": "program+model", "step7": "program", "step8": "program",
        },
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "finished_at": None,
        "status": "running",
        "notes": [],
    }
    (root / "00_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("已建：%s" % root)
    print("源文件 sha256：%s" % manifest["source_file"]["sha256"][:16] + "…")
    print("接下来按顺序产出：")
    for f in FILES:
        print("  %s" % f)
    return root


def verify(root):
    root = Path(root)
    if not (root / "00_manifest.json").exists():
        print("找不到 00_manifest.json：%s" % root)
        sys.exit(2)

    stale = []
    checked = 0
    for jf in sorted(root.rglob("*.json")):
        if jf.name == "00_manifest.json":
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except Exception as e:
            stale.append((jf.name, "读不了：%s" % e))
            continue
        if not isinstance(data, dict):
            # 顶层是数组的产物（如名单类结果）没有 _meta，跳过而不是崩掉
            continue
        meta = (data or {}).get("_meta") or {}
        for inp in meta.get("inputs", []):
            p = Path(inp.get("path", ""))
            if not p.is_absolute():
                p = root / p
            checked += 1
            if not p.exists():
                stale.append((jf.name, "上游不存在：%s" % inp.get("path")))
                continue
            if inp.get("body_sha256"):
                b = body_sha256(p)
                if b and b != inp.get("body_sha256"):
                    stale.append((jf.name, "上游正文已被改动：%s\n        记录 %s…\n        现在 %s…"
                                  % (inp.get("path"), str(inp.get("body_sha256"))[:16], b[:16])))
                continue
            now = sha256(p)
            if now != inp.get("sha256"):
                stale.append((jf.name, "上游已被改动：%s\n        记录 %s…\n        现在 %s…"
                              % (inp.get("path"), str(inp.get("sha256"))[:16], now[:16])))

    print("检查了 %d 条上游引用" % checked)
    if not stale:
        print("血缘完整：所有产物都基于当前版本的输入")
        return 0
    print("发现 %d 处问题：" % len(stale))
    for name, why in stale:
        print("  [%s] %s" % (name, why))
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", metavar="案件标识")
    ap.add_argument("--source", default="", help="原始卷宗路径（--new 时必填）")
    ap.add_argument("--base", default="runs", help="runs 目录的父级，默认 ./runs")
    ap.add_argument("--verify", metavar="运行目录")
    args = ap.parse_args()

    if args.new:
        if not args.source:
            print("--new 必须配 --source")
            sys.exit(2)
        new_run(args.new, args.source, args.base)
    elif args.verify:
        sys.exit(verify(args.verify))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
