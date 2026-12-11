"""使用 evidence-pipeline 的阶段表、真实程序输出和退出码推进一次独立审查。"""
import hashlib
import json
import re
import sys
from pathlib import Path

from .backend_skill import ROOT, AUDIT, MAPPING, resource
from .skill_steps import RunFiles, make_frame, audit_and_derive
from .skill_review import ask, module, originals, normalize_case, map_facts
from .stage_commands import command
from .semantic_review import split_statements, scope_index, limited_unit, find_unit, standalone, model_units, cash_statement_span
from .field_review import QUALIFIED
from .source_coverage import check_sources, reconcile_issues

PIPE = ROOT/"evidence-pipeline"
ISSUES = ROOT/"evidence-issue-map"
DISPOSITION = ROOT/"evidence-disposition"
SECTIONS = ["编目","案件事实与当事人","三性审查","要件映射","争点图谱","后续处置"]
BOUNDARIES = ["仅作证据审查辅助，判断由承办人复核。","不判断案件输赢，不预测裁判结果。",
              "法条版本与程序期限须由承办人核对。","送达与排期仅为建议，不产生送达效力。"]


def paginate(files, rows):
    pages = []
    mapping = {}
    last = None
    size = 0
    for i, r in enumerate(rows):
        if re.search(r"<!--\s*Page\s+\d+\s*-->",r["quote"]):
            raise ValueError("正文含有与技能分页标记相同的文本，请核对原材料。")
        physical = re.match(r"(?:PDF\s*)?第\s*(\d+)\s*页",r["anchor"])
        physical = int(physical[1]) if physical else None
        key = r["document"], physical
        width = len(r["quote"])
        if physical is None and len("".join(r["quote"].split())) < 8 and i+1 < len(rows):
            following = rows[i+1]
            if following["document"] == r["document"]:
                # 转写本的短标题和下一段一起分页，避免新文书的标题孤立在上一页末尾。
                width += 2 + len(following["quote"])
        if last != key or (physical is None and size and size + width > 1000):
            pages.append([])
            size = 0
        last = key
        pages[-1].append(r["quote"])
        size += len(r["quote"])+2
        mapping[r["ref_id"]] = dict(page=len(pages),source_page=physical,
            page_basis="原页" if physical else "审查转写本分页；原件按文件及段行回查")
    files.save("01_raw/fulltext_pdf.md","\n\n".join(
        f"<!-- Page {i} -->\n\n"+"\n\n".join(lines) for i,lines in enumerate(pages,1)))
    files.save("01_raw/locations.json",{"locations":[dict(r,**mapping[r["ref_id"]]) for r in rows]},
               inputs=["01_raw/fulltext_pdf.md"])
    return mapping


def complete_short_refs(facts,rows):
    by_ref = {r["ref_id"]:r for r in facts["refs"]}
    for i,r in enumerate(rows):
        entry = by_ref.get(r["ref_id"])
        if not entry or len("".join(entry["quote"].split()))>=8:
            continue
        for offset in (1,-1):
            j=i+offset
            if not 0<=j<len(rows):
                continue
            near=by_ref.get(rows[j]["ref_id"])
            if near and (entry["document"],entry["doc_id"],entry["page"]) == (near["document"],near["doc_id"],near["page"]):
                value="\n\n".join(x.get("source_quote",x["quote"]) for x in rows[min(i,j):max(i,j)+1])
                if len("".join(value.split()))>=8:
                    entry.update(source_quote=r["quote"],quote=value,context_anchor=near["anchor"])
                    break


def errors(checks):
    problems = [x for x in checks if x.get("severity")=="error"]
    if problems:
        raise ValueError(json.dumps(problems[:8],ensure_ascii=False))


def cash_repayment_pairs(facts):
    """单一借贷中，对读起诉状的全盘否认和答辩状陈述的具体现金还款。"""
    if len(facts.get("loans", [])) != 1 or facts.get("historical_loans"):
        return []
    docs = {d["doc_id"]: d["name"] for d in facts["documents"]}
    refs = {r["ref_id"]: r for r in facts["refs"]}
    raw = lambda r: r.get("source_quote", r["quote"])
    denials = [r for r in refs.values() if "起诉状" in docs[r["doc_id"]]
              and re.search(r"(?:至今|迄今).{0,8}(?:分文未[付还]|未偿还任何款项|未归还分文)", raw(r))]
    pairs = []
    for tx in facts.get("repayments", []):
        ref = refs.get(tx.get("ref"))
        if not ref or "答辩状" not in docs[ref["doc_id"]] or "现金" not in raw(ref):
            continue
        if re.match(r"^[一二三四五六七八九十\d]+[、.．]",raw(ref)):
            ordered = list(refs)
            index = ordered.index(ref["ref_id"]) + 1
            if index < len(ordered):
                body = refs[ordered[index]]
                if (body["doc_id"] == ref["doc_id"] and "现金" in raw(body) and
                        str(tx.get("amount")) in re.sub(r"[\s,，]","",raw(body))):
                    ref = body
        if tx.get("amount", 0) and len(denials) == 1 and tx.get("status") in ("仅主张","有争议"):
            pairs.append((tx,ref,denials[0]))
    return pairs


def propositions(facts, complete, semantic=None):
    checker=module(ISSUES,"check_l2")
    idx=checker.build_index(facts)
    def shape(x):
        props=x["propositions"]
        if not isinstance(props,list) or (facts.get("claims") and not props):
            raise ValueError("有诉请时必须逐项抽取有原文的命题。")
        if len({p["prop_id"] for p in props}) != len(props) or any(not p["prop_id"] for p in props):
            raise ValueError("每条命题须有唯一非空编号。")
    def problems(props):
        bad=[v for v in checker.check_props(props,idx) if v["severity"]=="error"]
        for p in props:
            if p.get("status") not in ("disputed","admitted","undisputed"):
                bad.append(dict(where=p["prop_id"],why="每行须单列status：disputed/admitted/undisputed"))
        return bad
    template=json.loads(resource(ISSUES/"templates/l2-skeleton.json"))["propositions"]
    for row in template:
        row["status"]="undisputed"
    data={"facts":facts,"谓词闭集":module(ISSUES,"l2_nodes").PREDICATES,
          "格式":template}
    segments=scope_index(semantic)
    if segments:
        data["陈述语境"]=model_units(segments)
    result=ask(complete,resource(ISSUES/"SKILL.md"),
        "同段内的限定语只作用于相应陈述；有前问的简答保留提问，复合问句的简答不能作为逐项自认。有切分时另填span_quote，逐字复制支持该命题的一个完整语义单元（含标点）。"
        "仅做第一遍命题化，每行一值，逐方保留有据的承认、否认与抵充主张，给出status。"
        "每条命题含 posture 与 status 两个不同字段。对方明确承认填admitted，有相反主张填disputed，"
        "未见争执填undisputed。无对方承认不得推定自认。返回propositions，不写争点或裁定。",data,shape)
    props=result["propositions"]
    bad=problems(props)
    if bad:
        ids={v["where"] for v in bad}
        originals={p["prop_id"]:p for p in props if p["prop_id"] in ids}
        def replace_rows(reply):
            shape(reply)
            fixed={p["prop_id"]:p for p in reply["propositions"]}
            if fixed.keys()!=originals.keys():
                raise ValueError("仅返回这些原编号："+str(list(originals)))
            for key,p in fixed.items():
                if originals[key].get("ref") in idx["refs"] and p.get("ref")!=originals[key]["ref"]:
                    raise ValueError(key+" 须保留已有原文定位")
            merged=[fixed.get(p["prop_id"],p) for p in props]
            issues=problems(merged)
            if issues:
                raise ValueError(str(issues[:8]))
            return merged
        repaired=ask(complete,resource(ISSUES/"SKILL.md"),"按校验错误回查原文，仅重填所列命题，返回propositions数组。保留编号、陈述方及原意。",
            dict(data,原命题=list(originals.values()),校验错误=bad),replace_rows,repair=True)
        props=replace_rows(repaired)
    # 回单空白与一方未表态都不是该方对抵充规则的相反主张。
    refs = {r["ref_id"]:r.get("source_quote",r.get("quote","")) for r in facts["refs"]}
    props = [p for p in props if not (
        p["predicate"]=="case.allocation_order" and
        re.search(r"(?:未注明?|未填|未写明).{0,5}(?:用途|附言)|附言[：:]\s*[（(]?[空无]",refs[p["ref"]]) and
        not re.search("先息|先本|先.{0,8}(?:本金|利息)|(?:约定|商定).{0,6}(?:顺序|抵充)",refs[p["ref"]]))]
    cash_subjects = set()
    source_rows = list(facts["refs"])
    source_positions = {r["ref_id"]:i for i,r in enumerate(source_rows)}
    for tx, positive, negative in cash_repayment_pairs(facts):
        subject = "repayment." + tx["repayment_id"]
        i = source_positions[positive["ref_id"]]
        heading = source_rows[i-1] if i else None
        if (heading and heading["doc_id"] == positive["doc_id"] and
                re.match(r"^[一二三四五六七八九十\d]+[、.．]",refs[heading["ref_id"]]) and
                re.search("现金.{0,8}(?:偿还|归还|还款)",refs[heading["ref_id"]])):
            # 答辩小标题与紧接其后的经过是同一次陈述，保留两个出处，只产一个金额命题。
            same = [p for p in props if p["subject"]==subject and p["predicate"]=="repayment.amount"
                    and checker.to_num(p["value"])==tx["amount"] and p["ref"] in (heading["ref_id"],positive["ref_id"])]
            if same:
                keep = next((p for p in same if p["ref"]==positive["ref_id"]),same[0])
                keep.update(ref=positive["ref_id"],supporting_refs=[heading["ref_id"]],value_detail=refs[positive["ref_id"]])
                duplicate_ids = {p["prop_id"] for p in same if p is not keep}
                props = [p for p in props if p["prop_id"] not in duplicate_ids]
        for ref, value, role, posture in ((positive,tx["amount"],"被告","assert"),(negative,0,"原告","deny")):
            existing = next((p for p in props if p["subject"] == subject and p["predicate"] == "repayment.amount"
                             and p.get("ref") == ref["ref_id"] and checker.to_num(p["value"]) == value),None)
            if existing:
                existing.update(posture=posture,status="disputed")
                continue
            pid = "P" + str(1 + max((int(p["prop_id"][1:]) for p in props if re.fullmatch(r"P\d+",p["prop_id"])),default=0))
            props.append(dict(prop_id=pid,subject=subject,predicate="repayment.amount",value=value,
                              asserted_by=role,stated_in=ref["doc_id"],ref=ref["ref_id"],posture=posture,
                              status="disputed",value_detail=ref.get("source_quote",ref["quote"])))
        cash_subjects.add((subject,positive["ref_id"],negative["ref_id"]))
    for subject,positive,negative in cash_subjects:
        for p in props:
            if (p["subject"]!=subject or p["predicate"]!="repayment.amount"
                    or p["ref"] not in (positive,negative)):
                continue
            u=cash_statement_span(segments.get(p["ref"],[]),refs[p["ref"]],checker.to_num(p["value"]),p["ref"]==negative)
            if u:
                p["span_quote"]=u["quote"]
    qualified_sources=[dict(ref=r["ref_id"],document=r.get("document"),anchor=r.get("anchor"),quote=refs[r["ref_id"]])
                       for r in facts["refs"] if QUALIFIED.search(refs[r["ref_id"]]) or any(limited_unit(u) for u in segments.get(r["ref_id"],[]))]
    qualified_refs={s["ref"] for s in qualified_sources}
    for p in props:
        unit=find_unit(p["ref"],p.get("span_quote"),segments)
        if unit:
            p["source_span"]=unit
    def must_hold(p):
        if p["ref"] not in qualified_refs:
            return False
        u=p.get("source_span")
        return not u or not standalone(u,refs[p["ref"]])
    qualified=[dict(prop_id=p["prop_id"],subject=p["subject"],predicate=p["predicate"],asserted_by=p["asserted_by"],
                    ref=p["ref"],quote=refs[p["ref"]],status="仅在原陈述范围内")
               for p in props if must_hold(p)]
    props=[p for p in props if not must_hold(p)]
    errors(checker.check_props(props,idx))
    pairs,_=checker.pair_all(props,idx)
    for c in pairs:
        for subject,a,b in cash_subjects:
            if c["subject"]==subject and c["predicate"]=="repayment.amount" and {c["a"]["ref"],c["b"]["ref"]}=={a,b}:
                c["explicit_repayment_conflict"]=True
    return dict(propositions=props,comparisons=pairs,qualified_propositions=qualified,qualified_sources=qualified_sources)


def written_issues(facts,first,l3,complete):
    checker=module(ISSUES,"check_l2")
    skeleton=json.loads(resource(ISSUES/"templates/l2-skeleton.json"))
    rules=resource(ISSUES/"SKILL.md")
    props,pairs=first["propositions"],first["comparisons"]
    incompatible={c["cmp_id"]:c for c in pairs if c["result"]=="incompatible"}
    def keyed(response,ids):
        entries=response.get("records",response)
        if len(response)==1 and next(iter(response)) in ("verdicts","issues"):
            entries=next(iter(response.values()))
        if isinstance(entries,list):
            indexed={}
            for row in entries:
                keys=row.get("cmp_ids") or [row.get("cmp_id")]
                if len(keys)!=1 or keys[0] in indexed:
                    raise ValueError("每条记录须对应唯一的候选编号")
                indexed[keys[0]]=row
            entries=indexed
        if not isinstance(entries,dict) or entries.keys()!=ids.keys():
            raise ValueError("records 须逐一填写这些编号："+str(list(ids)))
        return entries
    def verdicts(response, batch):
        entries=keyed(response,batch)
        rows=[dict(cmp_id=k,verdict=r["verdict"],reason=r["reason"]) for k,r in entries.items()]
        for row in rows:
            cmp = incompatible[row["cmp_id"]]
            if cmp.get("explicit_repayment_conflict"):
                row.update(verdict=checker.VERDICT_REAL,reason="原告明确称至今未付，被告主张已当面现金偿还同一借款，两方陈述不相容。")
        errors(checker.check_verdicts(list(batch.values()),rows)[0])
        return rows
    v=[]
    keys=list(incompatible)
    width=4 if len(keys)>6 else max(1,len(keys))
    for start in range(0,len(keys),width):
        batch={k:incompatible[k] for k in keys[start:start+width]}
        def validate_batch(response):
            return verdicts(response,batch)
        task=("逐个裁定给定的不相容候选。返回 records 对象，键为本案候选编号，"
              "值含verdict与reason。引用两侧实际语境说明裁定原因。")
        if len(keys)>width:
            task+="每条理由单写一行中文短句，转述用中文引号。只返回本批编号。"
        reply=ask(complete,rules,task,
            {"候选":batch,"可选裁定":sorted(checker.VERDICTS),"facts":facts,
             "输出结构":{"records":{k:{"verdict":"","reason":""} for k in batch}}},validate_batch,repair=True)
        v.extend(validate_batch(reply))
    errors(checker.check_verdicts(pairs,v)[0])
    vmap={r["cmp_id"]:r for r in v}
    real={k:c for k,c in incompatible.items() if vmap[k]["verdict"] in (checker.VERDICT_REAL,checker.VERDICT_SAME_SOURCE)}
    partial={c["cmp_id"]:c for c in pairs if c["result"]=="partial"}
    def issues(response):
        entries=keyed(response,real)
        rows=[]
        for idx,(cid,c) in enumerate(real.items(),1):
            item=dict(entries[cid])
            extra=item.pop("partial_cmp_ids",[]) or []
            if not isinstance(extra,list) or any(k not in partial or (partial[k]["subject"],partial[k]["predicate"])!=
                    (c["subject"],c["predicate"]) for k in extra):
                raise ValueError("仅能关联同一主体、同一谓词的部分自认候选。")
            members=[c,*[partial[k] for k in extra]]
            pids=list(dict.fromkeys(m[end]["prop_id"] for m in members for end in ("a","b")))
            item.update(issue_id=f"I{idx:02d}",cmp_ids=[cid,*extra],prop_ids=pids,status="open")
            burden=checker.BURDEN_BY_PREDICATE.get(c["predicate"],checker.BURDEN_ASSERTANT)
            if burden==checker.BURDEN_COURT:
                item.update(burden_on=checker.BURDEN_COURT_ON,failure_mode="na",
                            strengthen_note=None,exhaust_note=None)
            elif burden in (checker.BURDEN_PLAINTIFF,checker.BURDEN_DEFENDANT):
                role="原告" if burden==checker.BURDEN_PLAINTIFF else "被告"
                parties=checker.parties_with_role(facts,role)
                if len(parties)==1:
                    item["burden_on"]=next(iter(parties))
            if item.get("element") not in l3["floors"]:
                raise ValueError("element 必须取自本案 floors")
            rows.append(item)
        errors(checker.check_issues(rows,pairs,props,vmap)+checker.check_fields(rows,props,facts))
        return rows
    items=issues(ask(complete,rules,"只为给出的真冲突逐项写争点。返回 records，键为冲突候选编号，值按争点模板填写。"
        "程序会从候选两端填入cmp_ids、prop_ids、issue_id和open状态。同方自相矛盾须写陈述反复。"
        "同一事项另有部分自认时，用partial_cmp_ids关联并填明已认金额和争议差额。",
        {"真冲突":real,"裁定":v,"部分自认":partial,"争点模板":skeleton["issues"][0],"floors":l3["floors"],
         "命题":props,"当事人":facts["parties"],"输出结构":{"records":{k:"争点字段对象" for k in real}}},issues,repair=True)) if real else []
    docs={d["doc_id"]:d["doc_type"] for d in facts["documents"]}
    refs={r["ref_id"]:r["doc_id"] for r in facts["refs"]}
    corr=[]
    for c in pairs:
        if c["result"]=="identical":
            sides=[c["a"],c["b"]]
            ids=[s["ref"] for s in sides]
            dids={refs[r] for r in ids}
            indep=(len(dids)>1 and any(docs[k] not in checker.STATEMENT_DOC_TYPES for k in dids)
                   and all(s["posture"]!="admit" for s in sides))
            corr.append(dict(prop_ids=[s["prop_id"] for s in sides],sources=ids,independent=indep,
                             note=c["predicate_name"]+"的两处记载一致。"))
    result=dict(first,verdicts=v,issues=items,corroborations=corr)
    def validate(x):
        for k in ("admissibility_review","procedural_matters"):
            if not isinstance(x.get(k),list):
                raise ValueError("缺数组 "+k)
        errors(checker.run(facts,dict(result,admissibility_review=x["admissibility_review"],
                                     procedural_matters=x["procedural_matters"]),l3)["issues"])
    x=ask(complete,rules,"逐份证据审三性，另列卷内程序事项。只返回admissibility_review和procedural_matters数组。"
        "卷内未出现的程序事项留空；证人未出庭的影响写在证言的三性审查中。逐条使用真实证据编号。",
        {"facts":facts,"本案争点":items,"范围外程序用词":checker.OUT_OF_SCOPE_TERMS,
         "格式":{k:skeleton[k] for k in ("admissibility_review","procedural_matters")}},validate,repair=True)
    return dict(result,admissibility_review=x["admissibility_review"],procedural_matters=x["procedural_matters"])


def disposition(facts,l2,l3,complete):
    # 上传的脚本既可作 CLI，也通过同目录的顶层模块名引用规则表。
    sys.modules.setdefault("l4_nodes",module(DISPOSITION,"l4_nodes"))
    checker=module(DISPOSITION,"check_l4")
    gaps=checker.build_gaps(l2,l3,facts)
    fields={"action":("target","what","why","ref","deadline","acceptance"),
            "risk":("reason","consequence"),"none":("reason",)}
    def assemble(records):
        if not isinstance(records,dict) or records.keys()!=gaps.keys():
            raise ValueError("records须按实际缺口编号逐个填写："+str(list(gaps)))
        x=dict(case_type="civil",actions=[],risk_records=[],none_records=[])
        for idx,(gid,gap) in enumerate(gaps.items(),1):
            r=records[gid]
            kind=gap["expect"]
            if isinstance(r,dict) and isinstance(r.get(kind),dict):
                r=r[kind]
            required=set(fields[kind])-{"ref","deadline"}
            if not isinstance(r,dict) or not all(isinstance(r.get(k),str) and r[k].strip() for k in required):
                raise ValueError(f"缺口 {gid} 为 {kind}，这里必须逐项填写 {sorted(required)}；收到 {str(r)[:180]}")
            if gap["expect"]=="action":
                x["actions"].append(dict(action_id=f"A{idx:02d}",gap_ids=[gid],type=gap["expect_type"],
                    status="draft",blocking=False,**{k:r.get(k) for k in fields[kind]}))
            elif gap["expect"]=="risk":
                x["risk_records"].append(dict(gap_id=gid,reason=r.get("reason"),consequence=r.get("consequence")))
            elif gap["expect"]=="none":
                x["none_records"].append(dict(gap_id=gid,reason=r.get("reason")))
            else:
                raise ValueError("程序给出的缺口类型未知："+str(gap))
        _,bad=checker.check(x,l2,l3,facts,"civil")
        if bad:
            raise ValueError("；".join(bad[:12]))
        valid={r["ref_id"] for r in facts["refs"]}
        for a in x["actions"]:
            if a.get("ref") and a["ref"] not in valid:
                raise ValueError("动作 ref 须为原有出处或 null")
        return x
    if not gaps:
        return assemble({})
    data={"gaps":gaps, "issues":[i for i in l2["issues"] if i["issue_id"] in gaps],
          "procedural_matters":[m for m in l2["procedural_matters"] if m["item_id"] in gaps],
          "floors":{k:v for k,v in l3["floors"].items() if k in gaps or any(g["element"]==k for g in gaps.values())},
          "refs":facts["refs"],"责任人闭集":module(DISPOSITION,"l4_nodes").TARGETS_CIVIL}
    data["责任人闭集"]=sorted(data["责任人闭集"])
    data["必须逐格填写的输出结构"]={"records":{gid:{k:None if k=="ref" else "" for k in fields[g["expect"]]}
                                        for gid,g in gaps.items()}}
    answer=ask(complete,resource(DISPOSITION/"SKILL.md"),
        "本次只填写程序指定的记录内容：返回{\"records\":{缺口编号:字段对象}}。键完全照抄gaps。"
        "action填写target、what、why、ref、deadline、acceptance，写明材料、责任人和可验收的判据。"
        "risk填写reason、consequence；none填写reason。期限不明填待承办人核定。",data,
        lambda ans:assemble(ans.get("records",ans)),repair=True)
    return assemble(answer.get("records",answer))


def final_sections(files,complete,result):
    data={name:files.read(name) for name in ("06_facts.json","07_audit.json","08_derived.json",
          "07b_l2_props.json","07c_l3.json","09_checks/l3.json","07d_l4.json","09_checks/l4.json")}
    facts=data["06_facts.json"]
    labels={}
    def label(key,value):
        if key and value:
            labels[key]=value if key not in labels or labels[key]==value else None
    doc_names={d["doc_id"]:d["name"] for d in facts["documents"]}
    for r in facts["refs"]:
        label(r["ref_id"],doc_names[r["doc_id"]])
    for d in facts["documents"]:
        label(d["doc_id"],d["name"])
    for e in facts["evidence_items"]:
        label(e["evidence_id"],e["name"])
    for key,node in data["09_checks/l3.json"]["floors"].items():
        label(key,node["name"])
    for i in data["07b_l2_props.json"]["issues"]:
        label(i["issue_id"],i["title"])
    codes=re.compile(r"(?<![A-Za-z0-9])(?!A[0-6]\s*(?:白纸|纸|幅面|尺寸))(?:DOC|CMP|DL|RP|RF|[RFEKPTDIAG])\d+(?![A-Za-z0-9])")
    l2=data["07b_l2_props.json"]
    accounts=data["08_derived.json"]
    sections={}
    sources={
        "编目":{"文书":facts["documents"],"证据":facts["evidence_items"],"载体":facts.get("carriers",[])},
        "案件事实与当事人":{"事实":facts,"账目":accounts},
        "三性审查":{"逐份三性":l2["admissibility_review"],"审查记录":data["07_audit.json"]},
        "要件映射":{"逐项映射":data["07c_l3.json"],"要件汇总":data["09_checks/l3.json"]["floors"]},
        "争点图谱":{"争点":l2["issues"],"命题":l2["propositions"],"限定陈述":l2.get("qualified_sources",[]),"配对裁定":l2["verdicts"],"印证":l2["corroborations"]},
        "后续处置":{"处置建议":data["07d_l4.json"],"处置门槛":data["09_checks/l4.json"],"程序事项":l2["procedural_matters"]},
    }
    for title in SECTIONS:
        def validate(x):
            v=x.get("text") or x.get(title)
            if not isinstance(v,str) or not v.strip():
                raise ValueError("只返回一个 JSON 对象，键为text，值为本节完整正文字串。")
            if re.search(r"第\s*[\d一二三四五六七八九十百]+\s*(?:段|页|行)|正文\s*\d+\s*段",v):
                raise ValueError("原件段号由程序输出。删除自行书写的位置，只写文书名称或具体事实。")
            v=codes.sub(lambda m: labels.get(m[0]) or m[0],v)
            remaining=codes.findall(v)
            if remaining:
                raise ValueError(title+" 含无法转换的内部编号 "+str(remaining[:8])+"，请用卷宗名称或事项中文全称重写。")
            v=re.sub(r"((?:原告|被告|反诉原告|反诉被告)(?:在[^。，；\n]{0,16}中)?(?:诉请|请求|要求)(?:法院|本院)?)[：:、\s]*判令",r"\1",v)
            ruling=re.search(r"(?:应判令|判决如下|应判决|判令.{0,16}支付)",v)
            if ruling:
                raise ValueError(f"《{title}》含“{v[max(0,ruling.start()-20):ruling.end()+18]}”。如属诉请，改写为“原告请求被告支付……”；如系裁判结论，删除该结论。")
            x["text"]=v
        answer=ask(complete,resource(PIPE/"references/stages.md"),
            "本次仅撰写《"+title+"》一节，返回{\"text\":\"中文正文\"}。仅以文书名指代材料，段、行、页号由程序另附，禁止自行书写位置；"
            "正文不用编号代码。用简练自然段，说明各方主张，按程序账目区分有凭证交付与争议现金。"
            "历史往来单列，保留将来还款承诺的时态。空白附言只说明付款用途未载。仅一方提出先息后本时写成该方意见，"
            "不得据另一方沉默编造相反顺序或双方约定。诉请统一以“原告请求被告支付……”或“被告主张……”转述；"
            "全文禁止使用“判令”“应判决”“判决如下”。只归纳卷内记载，不自行计算应判金额。",
            {"本节资料":sources[title],"出处名称":labels,"输出格式":{"text":"本节正文"}},validate,repair=True)
        sections[title]=answer["text"]
    totals=accounts["balance_total"]
    coverage=result.get("field_coverage",[])
    reviewed=sum(i["state"]=="已摘录" for i in coverage)
    sections["编目"]+=f"\n\n逐字段核对：可枚举原文字段 {len(coverage)} 项，已摘录 {reviewed} 项，待核 {len(coverage)-reviewed} 项。"
    tracked=result.get("source_review",{})
    for item in tracked.get("items",[]):
        sections["编目"]+="\n"+item["title"]+"　"+item["status"]+"　"+("、".join(item["missing"]) or "、".join(item["anchors"]))
    for item in tracked.get("issues",[]):
        sections["争点图谱"]+="\n"+item["title"]+"　待人工判断。"+item["note"]
        if item["missing"]:
            sections["争点图谱"]+=" 待核原文："+"、".join(item["missing"])
    if l2.get("qualified_sources"):
        sections["争点图谱"]+="\n\n附条件、转述及限于见闻的原话（按各自前提复核）：\n"+"\n".join(
            (s.get("anchor") or s["ref"])+"　"+s["quote"] for s in l2["qualified_sources"])
    held=[p for p in result.get("pending_quotes",[]) if p.get("scope")=="field"]
    if held:
        sections["三性审查"]+="\n\n待核字段\n"+"\n".join(
            f"{p['anchor']}　{p['field']}　{p['candidate']['value']}　{p['reason']}" for p in held)
    semantic=result.get("semantic_review",{})
    if semantic:
        lines=[]
        for u in semantic["units"]:
            if u.get("observation_date"):
                lines.append(u["anchor"]+"　本人行踪日期 "+u["observation_date"]+"　"+u["quote"])
            if u.get("question_bound") and u["context"]:
                question=u["context"][-1]
                lines.append(question["anchor"]+"　"+question["quote"]+"　"+u["anchor"]+"　"+u["quote"])
        if lines:
            sections["争点图谱"]+="\n\n行踪与问答原文（按原件陈述范围）\n"+"\n".join(dict.fromkeys(lines))
    from .interest_review import review_schedule
    trial = review_schedule(facts)
    if trial:
        result["interest_review"] = trial
        sections["案件事实与当事人"] += "\n\n" + trial["text"]
    names={d["doc_id"]:d["name"] for d in facts["documents"]}
    receipt_lines=[]
    for r in facts["refs"]:
        s=r.get("source_quote",r["quote"])
        if re.search("回单|转账凭证|转账回执",names[r["doc_id"]]) and re.match(
                r"(?:付款[人方]|收款[人方]|转[出入]方|交易(?:时间|日期|金额)|转账(?:金额|日期)|金额|用途|附言)",s.strip()):
            receipt_lines.append(f'{names[r["doc_id"]]} · {r["anchor"]}　{s}')
    if receipt_lines:
        sections["后续处置"]+="\n\n银行凭证原文定位\n"+"\n".join(receipt_lines)
    sections["案件事实与当事人"]+="\n\n本案交付汇总（元）：有凭证 {:,}，仅主张 {:,}，有争议 {:,}。".format(
        totals["certified_sum"]["v"],totals["asserted_only_sum"]["v"],totals["disputed_sum"]["v"])
    sections[SECTIONS[-1]]+="\n\n"+"\n".join(BOUNDARIES)
    result["sections"]=sections
    files.save("最终审查报告.md","# 证据审查报告\n\n智能辅助、仅供参考\n\n"+"\n\n".join(
        "## "+n+"、"+k+"\n\n"+sections[k] for n,k in zip("一二三四五六",SECTIONS)))


def audit_case(case, complete):
    orchestrator=module(PIPE,"orchestrate")
    if not re.fullmatch(r"(?:民事[·：:\s]*)?民间借贷(?:合同)?(?:纠纷)?",case.get("type","").strip()):
        raise ValueError("案由未实现："+case.get("type","")+"。当前编排器支持民间借贷。")
    files=RunFiles()
    order=orchestrator.CASE_TYPES["civil_lending"]["stages"]
    progress=dict(run_id=files.id,case=case["id"],case_type="civil_lending",stage_order=order,
                  stages=dict.fromkeys(order,"pending"))
    rows=originals(case)
    files.save("01_raw/import.json",case)
    source=files.path/"01_raw/import.json"
    manifest=dict(run_id=files.id,case=case["id"],case_type="civil_lending",started_at=orchestrator.now(),
                  source_file=dict(path="01_raw/import.json",sha256=hashlib.sha256(source.read_bytes()).hexdigest()),
                  status="running")
    files.save("00_manifest.json",manifest)
    result={}
    for sid in order:
        stage=orchestrator.STAGES[sid]
        def cmd(name,args):
            command(files,stage["skill"],name,args)
        def program(idx):
            name,args=stage["program"][idx]
            if sid=="S5":
                args=[*args,"--facts","06_facts.json"]
            cmd(name,args)
            for flag in ("--out","--json"):
                if flag in args:
                    output=args[args.index(flag)+1]
                    if output.endswith(".json"):
                        payload=files.read(output)
                        if not payload.get("_meta",{}).get("inputs"):
                            inputs=[args[i+1] for i,v in enumerate(args[:-1]) if v in
                                    ("--facts","--l2","--l3","--disposition","--refs","--md","--audit")]
                            payload.pop("_meta",None)
                            files.save(output,payload,inputs=inputs)
        try:
            progress["stages"][sid]="running"
            orchestrator.save_progress(files.path,progress)
            for name in stage["requires"]:
                if not (files.path/name).is_file():
                    raise ValueError("前置产物缺失："+name)
            if sid=="S0":
                if not rows:
                    raise ValueError("卷宗没有可以定位的正文。")
                locations=paginate(files,rows)
                cmd("doc_index.py",["--md","01_raw/fulltext_pdf.md","--out","01b_index.json"])
                make_frame(files,rows,complete,ask)
            elif sid=="S1":
                result=normalize_case(files,case,rows,complete,locations,lambda:program(0))
                tracked=check_sources(rows,result["external"],locations)
                files.save("03c_source_coverage.json",tracked,inputs=["01_raw/source.json","03_table_external.json"])
                result["external"].extend(tracked.pop("additions"))
                result["source_review"]=tracked
                facts=result["facts"]
                complete_short_refs(facts,rows)
                files.save("06_facts.json",facts,"model",["01_raw/fulltext_pdf.md","03_table_external.json","05_alignment.json"])
                program(1)
                audit,totals,coverage=audit_and_derive(files,complete,ask,module)
                program(2)
                result.update(audit=audit,derived=totals,derived_native=files.read("08_derived.json"),coverage=coverage)
                files.save("10_L1_归一报告.md","## 归一审查\n\n"+"\n\n".join(
                    d["name"] for d in facts["documents"])+"\n\n"+"\n\n".join(
                    x["note"] for x in audit["open_items"] if x.get("note")))
            elif sid=="S2":
                semantic=split_statements(facts,{f["ref"] for f in result["external"]},complete,ask)
                files.save("03b_semantic.json",semantic,"model+program",["06_facts.json","03_table_external.json"])
                result["semantic_review"]=semantic
                first=propositions(facts,complete,semantic)
                files.save("09_checks/l2_first_pass.json",first,"model",["06_facts.json"])
                files.save("07b_l2_props.json",first,"model",["06_facts.json"])
            elif sid=="S3":
                verified={}
                for e in result["external"]:
                    verified.setdefault(e["ref"],[]).append(e["quote"])
                mapping,checks,bindings=map_facts(facts,complete,verified,first,semantic)
                files.save("07c_l3.json",mapping,"model",["06_facts.json","09_checks/l2_first_pass.json"])
                for i in range(len(stage["program"])):
                    program(i)
                l3=files.read("09_checks/l3.json")
                result.update(mapping_skill=MAPPING.name,mapping=mapping,checks=dict(l3,pending_links=checks["pending_links"]),bindings=bindings)
            elif sid=="S4":
                l2=written_issues(facts,first,l3,complete)
                files.save("07b_l2_props.json",l2,"model",["09_checks/l2_first_pass.json","09_checks/l3.json"])
                for i in range(len(stage["program"])):
                    program(i)
                reconcile_issues(result["source_review"]["issues"], l2, facts)
                files.save("09_checks/issue_coverage.json", {"issues":result["source_review"]["issues"]},
                           inputs=["03c_source_coverage.json","07b_l2_props.json"])
                result["issue_map"]=l2
            elif sid=="S5":
                actions=disposition(facts,l2,l3,complete)
                files.save("07d_l4.json",actions,"model",["07b_l2_props.json","09_checks/l3.json"])
                for i in range(len(stage["program"])):
                    program(i)
                result.update(disposition=actions,disposition_checks=files.read("09_checks/l4.json"))
            elif sid=="S6":
                final_sections(files,complete,result)
                command(files,AUDIT.name,"init_run.py",["--verify","."])
            else:
                raise ValueError("未适配的阶段："+sid)
            for name in stage["outputs"]:
                if not (files.path/name).is_file() or not (files.path/name).stat().st_size:
                    raise ValueError("缺阶段产物："+name)
            for name,args in stage["checks"]:
                cmd(name,args)
            progress["stages"][sid]="done"
        except Exception as exc:
            progress["stages"][sid]="failed"
            progress["error"]=str(exc)[:1600]
            files.save("00_manifest.json",dict(manifest,status="failed",failed_stage=sid))
            raise ValueError(f"{sid} {stage['name']}（运行 {files.id}）：{exc}") from exc
        finally:
            orchestrator.save_progress(files.path,progress)
    files.save("00_manifest.json",dict(manifest,status="done",finished_at=orchestrator.now()))
    result["pipeline"]=progress
    return result
