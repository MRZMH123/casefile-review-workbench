"""在独立进程中运行上传技能的指定程序，使并发案件的工作目录相互独立。"""
import os
import runpy
import subprocess
import sys

from .backend_skill import ROOT


def worker(skill, name, args):
    from .skill_review import module
    spec = module(ROOT/"evidence-pipeline","orchestrate")
    permitted = {(s["skill"],cmd) for s in spec.STAGES.values()
                 for cmd,_ in s["program"]+s["checks"]}
    permitted.add(("evidence-audit-pipeline","doc_index.py"))
    if (skill,name) not in permitted:
        raise ValueError("未登记的技能程序")
    file = ROOT/skill/"scripts"/name
    sys.path.insert(0,str(file.parent))
    sys.argv = [str(file),*args]
    runpy.run_path(str(file),run_name="__main__")


def command(files,skill,name,args):
    file = ROOT/skill/"scripts"/name
    cmd = ([sys.executable,"--skill-command",skill,name] if getattr(sys,"frozen",False)
           else [sys.executable,"-X","utf8",str(file)])
    p = subprocess.run([*cmd,*args],cwd=files.path,env=dict(os.environ,PYTHONIOENCODING="utf-8"),
                       capture_output=True,timeout=120,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    log = (p.stdout+p.stderr).decode("utf-8",errors="replace")
    files.save("09_checks/logs/"+name+".txt",log)
    if p.returncode:
        if name=="check_coverage.py" and (files.path/"09_checks/coverage.json").exists():
            details=files.read("09_checks/coverage.json")
            why=[r["id"]+" "+r["name"] for r in details["obligations"] if r["status"]=="fail"]
            probe=details.get("closure_probe") or {}
            if probe.get("hits") and not probe.get("recorded_types"):
                why.append("原文命中结清关键词，事实层没有结清材料。")
            for key in ("slot_gaps","min_counts","consistency"):
                if details.get(key):
                    why.append(str(details[key][0]))
            if probe.get("missing_types"):
                why.append("缺少材料类型："+str(probe["missing_types"]))
            if why:
                raise ValueError(name+"："+"；".join(why))
        raise ValueError(name+"："+log.strip()[-650:])

