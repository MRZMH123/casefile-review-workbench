"""证据审查技能的逐步产物与校验。运行目录由服务创建，不从文书接受路径。"""
import hashlib
import json
import os
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from .backend_skill import AUDIT, resource
from .quote_review import document_scopes, verify_batch
from .field_review import partition_fields


class RunFiles:
    def __init__(self):
        db = os.environ.get("LEGAL_REVIEW_DB")
        base = Path(db).parent if db else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LegalDossierReview"
        self.id = uuid4().hex
        self.path = base / "skill-runs" / self.id
        self.path.mkdir(parents=True)

    def save(self, name, data, producer="program", inputs=()):
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            target.write_text(data, encoding="utf-8")
        else:
            meta = {"step":name, "producer":producer,"created_at":datetime.now().astimezone().isoformat(),
                    "inputs":[{"path":p,"sha256":hashlib.sha256((self.path/p).read_bytes()).hexdigest()} for p in inputs]}
            target.write_text(json.dumps({**data, "_meta":meta},ensure_ascii=False,indent=2),encoding="utf-8")

    def read(self, name):
        return json.loads((self.path/name).read_text(encoding="utf-8"))


def make_frame(files, rows, complete, ask):
    files.save("01_raw/source.json",{"positions":rows})
    summary = ask(complete,resource(AUDIT/"templates/frame-skeleton.md"),
        "只返回含frame字符串的JSON。依据原文写抽取框架，必须包含主张和时间线两个小标题。没有的内容注明未见。",rows,
        lambda x: require(isinstance(x.get("frame"),str) and all(k in x["frame"] for k in ("主张","时间线")),"缺少主张或时间线"))
    files.save("02_frame.md",summary["frame"])


def extract_external(files, rows, complete, ask):
    fields=[]
    pending=[]
    corrections=[]
    scopes=document_scopes(rows)
    count=0
    batch=[]
    size=0
    def extract_batch(batch):
        nonlocal count
        lookup={r["ref_id"]:r["quote"] for r in batch}
        def validate(x):
            ids=x.get("refs")
            require(isinstance(ids,list) and all(isinstance(k,str) and k in lookup for k in ids),
                    "refs只能包含本批的原段编号字符串，例如 {\"refs\":[\"R0001\"]}。")
        x=ask(complete,files.path.joinpath("02_frame.md").read_text(encoding="utf8"),
          "从外部编目视角选取有证据内容的原段。仅返回一个对象，键为refs，值为所选ref_id字符串数组。"
          "程序从每个编号读取完整原文。"
          "覆盖文书身份、诉辩主张、借款约定、放款、还款、收存借条、附言、催讨、分期方案、原始载体、来源与差额依据。"
          "多行交易、落款多人、条件性陈述分别选取相关行，字段细分由程序核对。",
          batch,validate)
        selected=[dict(ref=k,field="原文记载",quote=lookup[k],value=lookup[k],why="原段选取")
                  for k in dict.fromkeys(x["refs"])]
        def repair(requests):
            try:
                response=ask(complete,"逐条核对指定原文，只修复引文抄录。",
                    "返回quotes数组，每项含输入id、quote。仅恢复原文空白；有实质差异时quote填null。",requests,
                    lambda v:require(isinstance(v.get("quotes"),list),"缺少quotes"))
            except ValueError:
                return {}
            return {i["id"]:i.get("quote") for i in response["quotes"]
                    if isinstance(i,dict) and isinstance(i.get("id"),str)}
        good,bad,changes=verify_batch(selected,batch,rows,scopes,repair,count)
        count+=len(selected)
        fields.extend(good);pending.extend(bad);corrections.extend(changes)
        files.save("03_table_external.json",{"fields":fields,"pending":pending,"corrections":corrections},
                   "model",["02_frame.md","01_raw/source.json"])
    for row in rows:
        if batch and size+len(row["quote"])>2700:
            extract_batch(batch);batch=[];size=0
        batch.append(row);size+=len(row["quote"])
    if batch:extract_batch(batch)
    fields,unsupported,items=partition_fields(fields,rows)
    pending.extend(unsupported)
    coverage=[dict(ref=i["ref"],field=i["field"],anchor=i["anchor"],quote=i["quote"],
                   state="待核" if i.get("review_reason") else "已摘录",reason=i.get("review_reason"))
              for i in items]
    files.save("03_table_external.json",dict(fields=fields,pending=pending,corrections=corrections,coverage=coverage),
               inputs=["02_frame.md","01_raw/source.json"])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def align_fields(files, complete, ask, rules):
    fields=files.read("03_table_external.json")["fields"]
    if not (files.path/"04_table_rule.json").exists():
        files.save("04_table_rule.json",rules)
    names={e["field"] for e in rules["fields"]}
    rows=[[i,e["field"],e["value"]] for i,e in enumerate(fields,1)]
    result={"alignment":[]}
    for offset in range(0,len(rows),64):
        batch=rows[offset:offset+64]
        numbers={r[0] for r in batch}
        def validate(x):
            alignment=x["alignment"]
            require({e["row"] for e in alignment}==numbers and len(alignment)==len(batch),
                    f"本批须完整覆盖原行号 {batch[0][0]} 至 {batch[-1][0]}，保留全卷行号。")
            for e in alignment:
                require(e["class"] in ("A","B") and e.get("reason") and
                        (e["rule"] is None if e["class"]=="B" else e["rule"] in names),"对位分类或规则字段有误")
        part=ask(complete,"逐条对照外部表和规则表。",
                 "返回alignment，每行含输入的全卷row、class(A有对应或B仅外部)、rule（A只能用给定规则字段，B填null）、reason。",
                 {"external":batch,"rule_fields":sorted(names)},validate)
        result["alignment"].extend(sorted(part["alignment"],key=lambda e:e["row"]))
    matched={e["rule"] for e in result["alignment"] if e["class"]=="A"}
    result["rule_only"]=[{"class":"C","rule":r["field"],"layer":r["layer"]} for r in rules["fields"] if r["field"] not in matched]
    files.save("05_alignment.json",result,"model",["03_table_external.json","04_table_rule.json"])


def audit_and_derive(files, complete, ask, module):
    facts=files.read("06_facts.json")
    coverage=module(AUDIT,"check_coverage")
    gates=module(AUDIT,"audit_targets").GATES
    # 程序从事实表和包内义务表产生检查目标，模型只填结论。
    targets={oid:sorted(expected(facts,{})) for oid,_,_,expected,_,_ in coverage.OBLIGATIONS}
    data={"facts":{k:v for k,v in facts.items() if k!="_meta"},"targets":targets,"gates":gates}
    def validate(x):
        for k in ("identity_checks","mappings","gates","assertions","conflicts","duplicate_checks","carrier_review","open_items"):
            require(isinstance(x.get(k),list),"缺少审查数组 "+k)
        require({g["gate_id"] for g in x["gates"]}=={g for g,_ in gates},"请逐项检查八个闸门")
        valid={r["ref_id"] for r in facts["refs"]}
        for finding in x["assertions"]+x["conflicts"]+x["open_items"]:
            require(isinstance(finding.get("refs"),list) and set(finding["refs"])<=valid, "审查项引用不存在")
    spec="""返回审查层JSON。identity_checks每项target使用O01精确字符串，另含state、reason。mappings每份evidence_id含grade、bridge。gates每个gate_id含status、reason。assertions每条含target、by、value_stated、refs。冲突双方对同一target写不同值，conflicts含target、type、severity、note、refs。duplicate_checks和carrier_review分别对应同额交易与非原件。open_items每项写note、refs。事实不清可标待核。明确区分已还5万元与将来付款承诺（如有）。"""
    spec+=" duplicate_checks仅按提供的O06目标逐笔填same_amount（数字）、verdict、reason，无目标时返回空数组。carrier_review逐个O13填carrier_id、state、reason、refs。同一target的assertions如有不同value_stated，必须为完全相同的target写一条conflicts并说明是否真冲突。"
    data["审计清单"]=files.read("07a_audit_targets.json")
    audit=ask(complete,"审查意见限于给定事实，不作裁判。",spec,data,validate)
    # 缺少可回查的逐份判断时，登记为待人工核实，报告保留原件核验任务。
    required=set(targets["O13"])
    known={r["ref_id"]:r for r in facts["refs"]}
    for carrier in facts.get("carriers",[]):
        cid=carrier["carrier_id"]
        if "carriers."+cid not in required:
            continue
        records=[r for r in audit["carrier_review"] if r.get("carrier_id")==cid]
        if len(records)==1 and records[0].get("state") and records[0].get("reason") and any(
                known.get(k,{}).get("doc_id")==carrier["doc_id"] for k in records[0].get("refs",[])):
            continue
        note="该份"+carrier["carrier_type"]+"缺少可定位的独立载体审查记录，需核对对应原件。"
        refs=[carrier["ref"]] if carrier.get("ref") in known else []
        audit["carrier_review"]=[r for r in audit["carrier_review"] if r.get("carrier_id")!=cid]
        audit["carrier_review"].append(dict(carrier_id=cid,state="待人工核实",reason=note,refs=refs))
        audit["open_items"].append(dict(note=note,refs=refs))
    # 分母由提交的断言计算。同一目标的值不同先登记核对任务，不能直接判为证据矛盾。
    for target in sorted(coverage.exp_conflict(facts,audit)-coverage.cov_conflict(facts,audit)):
        entries=[s for s in audit["assertions"] if coverage.norm_target(s.get("target"))==target]
        refs=sorted({ref for entry in entries for ref in entry["refs"]})
        audit["conflicts"].append({"target":target,"type":"同项记录有异值","severity":"待核",
            "note":"同一目标的陈述值不同，需核对时间、金额口径及是否构成实质冲突。",
            "refs":refs,"assertions":entries,"producer":"program"})
    files.save("07_audit.json",audit,"model",["06_facts.json","07a_audit_targets.json"])
    totals={}
    for field in ("deliveries","repayments"):
        accepted=[p for p in facts[field] if isinstance(p.get("amount"),(int,float)) and p.get("status")=="有凭证"]
        totals[field]={"amount":str(sum((Decimal(str(p["amount"])) for p in accepted),Decimal(0))),"refs":[p["ref"] for p in accepted]}
    checks=coverage.run(facts,audit)
    return audit,totals,checks
