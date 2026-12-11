#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""orchestrate.py —— 证据审查总入口：案由路由 + 顺序固化 + 前置检查 + 进度记录

只做三件事：
  1. 建 run 目录，写 progress.json
  2. 按 case_type 的 stage 序列，告诉 agent「下一步做什么」
  3. 校验当前段产物，过则推进，不过则停

不写任何审查逻辑。审查由四层各自的 skill 完成。

用法：
  python orchestrate.py --new 案例四 --source 卷宗.docx --base ../../runs
  python orchestrate.py --plan
  python orchestrate.py --status --run runs/2026-12-03T1700_案例四
  python orchestrate.py --next   --run runs/2026-12-03T1700_案例四
  python orchestrate.py --check  --run runs/2026-12-03T1700_案例四
  python orchestrate.py --mark S0 done --run runs/2026-12-03T1700_案例四
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- 案由路由

CASE_TYPES = {
    "civil_lending": {
        "name": "民间借贷（民事证据卷）",
        "stages": ["S0", "S1", "S2", "S3", "S4", "S5", "S6"],
    },
    # 挂载位：刑事案卷。要启用先补下面的 STAGES["criminal"]，再把 stages 填进来。
    "criminal": {
        "name": "刑事案卷（未实现）",
        "stages": [],
        "implemented": False,
    },
    "civil_other": {
        "name": "其他民事案由（未实现）",
        "stages": [],
        "implemented": False,
    },
}

DEFAULT_CASE_TYPE = "civil_lending"

# ---------------------------------------------------------------- 段定义
# requires : 进入本段前必须存在的文件（相对 run 目录）
# outputs  : 本段必须交齐的产物；缺一件即未完成
# model    : 模型（agent）要做的事，程序代劳不了
# program  : 纯程序生成命令（agent 按提示跑，幂等）
# checks   : 校验命令；全部退出码 0 才算过
# 命令写法：(脚本名, [参数...])，脚本在 skills/<skill>/scripts/ 下

STAGES = {
    "S0": {
        "name": "摄入",
        "skill": "evidence-audit-pipeline",
        "requires": ["00_manifest.json"],
        "outputs": ["01_raw/fulltext_pdf.md", "01b_index.json", "02_frame.md"],
        "model": [
            "把原始卷宗转成带页码全文，落在 01_raw/fulltext_pdf.md",
            "用 doc_index.py 生成 01b_index.json（卷宗编目名单）",
            "补 02_frame.md：外部抽取框架 + 双方主张 + 时间线",
        ],
        "program": [],
        "checks": [],
    },
    "S1": {
        "name": "L1 归一",
        "skill": "evidence-audit-pipeline",
        "requires": ["02_frame.md"],
        "outputs": [
            "03_table_external.json", "04_table_rule.json", "05_alignment.json",
            "06_facts.json", "07a_audit_targets.json", "07_audit.json", "08_derived.json",
        ],
        "model": [
            "03 表一：按外部框架从卷宗抽（每字段带 page + why）",
            "05 表三：两表对位，判同义（每条写 reason）",
            "06 事实层：从卷宗归纳主体/借贷/交付/还款/证据/文书/载体",
            "07 审查层：按 07a 给的格子填判断",
        ],
        "program": [
            ("gen_rule_table.py", ["--out", "04_table_rule.json", "--snapshot", "01_raw/rule_snapshot.md"]),
            ("audit_targets.py", ["--facts", "06_facts.json", "--out", "07a_audit_targets.json"]),
            ("derive.py", ["--facts", "06_facts.json", "--out", "08_derived.json"]),
        ],
        "checks": [
            ("check_refs.py", ["--md", "01_raw/fulltext_pdf.md", "--refs", "06_facts.json", "--json", "09_checks/refs.json"]),
            ("check_coverage.py", ["--facts", "06_facts.json", "--audit", "07_audit.json", "--md", "01_raw/fulltext_pdf.md", "--json", "09_checks/coverage.json"]),
            ("negative_test.py", ["--facts", "06_facts.json", "--audit", "07_audit.json", "--md", "01_raw/fulltext_pdf.md", "--json", "09_checks/negative_test.json"]),
            ("init_run.py", ["--verify", "."]),
        ],
    },
    "S2": {
        "name": "L2-a 命题化＋配对",
        "skill": "evidence-issue-map",
        "requires": ["06_facts.json"],
        "outputs": ["07b_l2_props.json"],
        "model": [
            "抽命题：写 07b_l2_props.json 的 propositions[]（一条只装一个值，必带 ref）",
            "只做命题，不写 issues；本段产物允许 verdicts/issues 为空",
        ],
        "program": [],
        "checks": [],
    },
    "S3": {
        "name": "L3 要件映射",
        "skill": "evidence-mapping-l3",
        "requires": ["06_facts.json", "07b_l2_props.json"],
        "outputs": ["07c_l3.json", "09_checks/l3.json"],
        "model": [
            "分类：每份证据归入唯一法定种类（T）",
            "能力：判可采 / 不能单独 / 不可采",
            "要素 + 映射：写 keys[] 与 mappings[]，间接档必须写 bridge",
        ],
        "program": [
            ("check_l3.py", ["--facts", "06_facts.json", "--l3", "07c_l3.json", "--json", "09_checks/l3.json"]),
            ("gen_l3_trace.py", ["--facts", "06_facts.json", "--l3", "07c_l3.json", "--out-dir", "09_checks"]),
            ("gen_l3_report.py", ["--facts", "06_facts.json", "--l3", "07c_l3.json", "--out", "10_L3_举证情况说明.md"]),
        ],
        "checks": [
            ("negative_test_l3.py", ["--facts", "06_facts.json", "--l3", "07c_l3.json", "--json", "09_checks/negative_l3.json"]),
        ],
    },
    "S4": {
        "name": "L2-b 争点成文",
        "skill": "evidence-issue-map",
        "requires": ["07b_l2_props.json", "09_checks/l3.json"],
        "outputs": ["07b_l2_props.json", "09_checks/l2.json"],
        "model": [
            "裁定：对每个 incompatible 写 verdicts[]（理由≥15字，指向具体机制）",
            "成文：写 issues[]（两方各一命题，挂到要件，写 burden_on）",
            "三性：逐份证据写 admissibility_review[]",
        ],
        "program": [
            ("check_l2.py", ["--facts", "06_facts.json", "--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--json", "09_checks/l2.json"]),
            ("gen_l2_trace.py", ["--facts", "06_facts.json", "--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--out-dir", "09_checks"]),
            ("gen_l2_report.py", ["--facts", "06_facts.json", "--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--out", "10_L2_争议焦点图谱.md"]),
        ],
        "checks": [
            ("negative_test_l2.py", ["--facts", "06_facts.json", "--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--json", "09_checks/negative_l2.json"]),
        ],
    },
    "S5": {
        "name": "L4 执行层",
        "skill": "evidence-disposition",
        "requires": ["07b_l2_props.json", "09_checks/l3.json"],
        "outputs": ["07d_l4.json", "09_checks/l4.json"],
        "model": [
            "按查表选中的格子，把动作写成具体材料名 + 验收判据（acceptance 不许写空话）",
            "风险记录 / 无需处理逐条写理由",
        ],
        "program": [
            ("check_l4.py", ["--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--disposition", "07d_l4.json", "--json", "09_checks/l4.json", "--case-type", "civil"]),
            ("gen_l4_trace.py", ["--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--disposition", "07d_l4.json", "--out-dir", "09_checks"]),
            ("gen_l4_report.py", ["--l2", "07b_l2_props.json", "--l3", "09_checks/l3.json", "--disposition", "07d_l4.json", "--out", "10_L4_处置建议.md"]),
        ],
        "checks": [
            ("negative_test_l4.py", []),
        ],
    },
    "S6": {
        "name": "最终报告",
        "skill": "",
        "requires": ["06_facts.json", "07b_l2_props.json", "07c_l3.json", "07d_l4.json", "09_checks/l3.json"],
        "outputs": ["最终审查报告.md"],
        "model": [
            "按 6 节模板写：① 编目 ② 案件事实与当事人 ③ 三性审查 ④ 要件映射 ⑤ 争点图谱 ⑥ 后续处置",
            "正文不出现内部编号；数字单源；边界四条例齐；抬头保留「智能辅助、仅供参考」",
        ],
        "program": [],
        "checks": [],
    },
}

# ---------------------------------------------------------------- 工具

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def skills_root_default():
    env = os.environ.get("EVIDENCE_SKILLS_ROOT")
    if env:
        return [Path(env)]
    here = Path(__file__).resolve()
    roots = [here.parents[2], Path.home() / ".workbuddy" / "skills"]
    seen, out = set(), []
    for r in roots:
        if r not in seen:
            seen.add(r); out.append(r)
    return out

def find_skill(skill_id, roots):
    if not skill_id:
        return None
    for r in roots:
        p = r / skill_id / "scripts"
        if p.is_dir():
            return p
    return None

def load_progress(run):
    p = Path(run) / "progress.json"
    if not p.exists():
        sys.exit("找不到 progress.json：%s（是不是没用 --new 建？）" % run)
    return json.loads(p.read_text(encoding="utf-8"))

def save_progress(run, data):
    data["updated_at"] = now()
    (Path(run) / "progress.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def current_stage(prog):
    for sid in prog["stage_order"]:
        if prog["stages"].get(sid) != "done":
            return sid
    return None

def rel_ok(run, rel):
    return (Path(run) / rel).exists()

# ---------------------------------------------------------------- 命令

def cmd_new(args):
    ct = args.case_type
    if ct not in CASE_TYPES:
        sys.exit("未知案由：%s（可选：%s）" % (ct, ", ".join(CASE_TYPES)))
    spec = CASE_TYPES[ct]
    if not spec.get("stages"):
        sys.exit("案由「%s」尚未实现，不套模板。先加 STAGES 再跑。" % spec["name"])

    src = Path(args.source)
    if not src.exists():
        sys.exit("源文件不存在：%s" % src)
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M")
    run = Path(args.base) / ("%s_%s" % (stamp, args.new))
    if run.exists():
        sys.exit("目录已存在：%s —— 重跑请换案件标识，不许覆盖" % run)
    for d in ("01_raw", "09_checks"):
        (run / d).mkdir(parents=True, exist_ok=True)

    import hashlib
    h = hashlib.sha256(src.read_bytes()).hexdigest()
    manifest = {
        "run_id": run.name, "case": args.new, "case_type": ct,
        "source_file": {"path": str(src.resolve()), "sha256": h, "bytes": src.stat().st_size},
        "rule_version": "L1-R1", "mode": "完整审查",
        "started_at": now(), "finished_at": None, "status": "running",
    }
    (run / "00_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    prog = {
        "run_id": run.name, "case": args.new, "case_type": ct,
        "stage_order": spec["stages"],
        "stages": {s: "pending" for s in spec["stages"]},
        "updated_at": now(),
    }
    save_progress(run, prog)
    print("已建：%s" % run)
    print("案由：%s（%s）" % (ct, spec["name"]))
    print("顺序：%s" % " → ".join(spec["stages"]))
    print("下一步：python orchestrate.py --next --run %s" % run)

def cmd_plan(args):
    ct = args.case_type or DEFAULT_CASE_TYPE
    spec = CASE_TYPES.get(ct)
    if not spec:
        sys.exit("未知案由：%s" % ct)
    print("案由：%s（%s）" % (ct, spec["name"]))
    if not spec.get("stages"):
        print("  未实现，仅挂载位。")
        return
    for sid in spec["stages"]:
        st = STAGES[sid]
        print("\n%s  %s  [%s]" % (sid, st["name"], st["skill"] or "—"))
        print("   读：%s" % ("、".join(st["requires"]) if st["requires"] else "—"))
        print("   交：%s" % "、".join(st["outputs"]))

def cmd_status(args):
    prog = load_progress(args.run)
    print("run：%s   案由：%s" % (prog["run_id"], prog["case_type"]))
    for sid in prog["stage_order"]:
        s = prog["stages"].get(sid, "pending")
        mark = {"done": "✓", "failed": "✗", "pending": "·"}.get(s, "·")
        print("  %s %s  %s" % (mark, sid, STAGES[sid]["name"]))
    cur = current_stage(prog)
    print("\n当前：%s" % (cur or "全部完成，可出最终报告"))

def cmd_next(args):
    prog = load_progress(args.run)
    sid = current_stage(prog)
    if not sid:
        print("全部完成。检查 最终审查报告.md 是否齐六节。")
        return
    st = STAGES[sid]
    print("下一步：%s  %s  [%s]\n" % (sid, st["name"], st["skill"] or "—"))
    print("【模型任务】")
    for i, item in enumerate(st["model"], 1):
        print("  %d. %s" % (i, item))
    if st["program"]:
        print("\n【程序生成】（在 run 目录下依次跑）")
        roots = skills_root_default()
        sd = find_skill(st["skill"], roots)
        for name, argv in st["program"]:
            cmd = "python %s %s" % ((sd / name) if sd else name, " ".join(argv))
            print("  %s" % cmd)
    if st["checks"]:
        print("\n【校验】（全过才算 done）")
        print("  python orchestrate.py --check --run %s" % args.run)
    if st["skill"]:
        print("\n细则看：skills/%s/SKILL.md" % st["skill"])

def run_cmd(cwd, script, argv):
    sd = Path(script)
    if not sd.exists():
        return 127, "找不到脚本：%s" % sd
    p = subprocess.run([sys.executable, str(sd)] + argv, cwd=cwd,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out.strip()

def cmd_check(args):
    prog = load_progress(args.run)
    sid = current_stage(prog)
    if not sid:
        print("全部完成。")
        return
    st = STAGES[sid]
    run = Path(args.run)

    miss_req = [r for r in st["requires"] if not rel_ok(run, r)]
    if miss_req:
        print("✗ %s 前置缺失：%s" % (sid, "、".join(miss_req)))
        prog["stages"][sid] = "failed"; save_progress(run, prog)
        sys.exit(1)

    miss_out = [o for o in st["outputs"] if not rel_ok(run, o)]
    if miss_out:
        print("· %s 产物未齐，先做模型任务：%s" % (sid, "、".join(miss_out)))
        print("  看任务：python orchestrate.py --next --run %s" % args.run)
        return

    roots = skills_root_default()
    sd = find_skill(st["skill"], roots)
    fails = []
    for name, argv in st["checks"]:
        rc, out = run_cmd(run, (sd / name) if sd else name, argv)
        tag = "✓" if rc == 0 else "✗"
        print("%s %s" % (tag, name))
        if rc != 0:
            fails.append((name, out))

    if fails:
        prog["stages"][sid] = "failed"; save_progress(run, prog)
        print("\n✗ %s 校验未过，停在此段。失败项：" % sid)
        for name, out in fails:
            print("\n--- %s ---\n%s" % (name, out[:1500]))
        sys.exit(1)

    prog["stages"][sid] = "done"; save_progress(run, prog)
    print("\n✓ %s 通过，已推进。下一步：python orchestrate.py --next --run %s" % (sid, args.run))

def cmd_mark(args):
    prog = load_progress(args.run)
    if args.stage not in prog["stages"]:
        sys.exit("未知段：%s" % args.stage)
    if args.state not in ("pending", "done", "failed"):
        sys.exit("状态只能是 pending/done/failed")
    prog["stages"][args.stage] = args.state
    save_progress(args.run, prog)
    print("%s → %s" % (args.stage, args.state))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", metavar="案件标识")
    ap.add_argument("--source", default="")
    ap.add_argument("--base", default="runs")
    ap.add_argument("--case-type", default="")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--next", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--mark", metavar="段ID")
    ap.add_argument("--state", default="done")
    ap.add_argument("--run", default="")
    args = ap.parse_args()

    if args.new:
        if not args.source:
            sys.exit("--new 必须配 --source")
        if not args.case_type:
            args.case_type = DEFAULT_CASE_TYPE
        cmd_new(args); return
    if args.plan:
        cmd_plan(args); return
    if not args.run:
        ap.print_help(); return
    if args.status:
        cmd_status(args); return
    if args.next:
        cmd_next(args); return
    if args.check:
        cmd_check(args); return
    if args.mark:
        cmd_mark(args); return
    ap.print_help()

if __name__ == "__main__":
    main()
