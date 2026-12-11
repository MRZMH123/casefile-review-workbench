"""将本次争点、要件映射及处置建议关联到网站的原文台账。"""
from collections import defaultdict


def board_inputs(audit):
    refs={r["ref_id"]:r for r in audit["facts"]["refs"]}
    for row in audit["external"]:
        refs.setdefault(row["ref"], dict(ref_id=row["ref"], document=row["document"], anchor=row["anchor"]))
    l2=audit["issue_map"]
    props={p["prop_id"]:p for p in l2["propositions"]}
    issues=[]
    links=defaultdict(list)
    conflicts=defaultdict(list)
    disputed={v["cmp_id"] for v in l2["verdicts"] if v["verdict"]=="real_conflict"}
    pairs={p["cmp_id"]:p for p in l2["comparisons"] if p["cmp_id"] in disputed}
    def add(issue_id,label,element,prop_ids):
        issue=dict(id=issue_id,label=label)
        tasks=[a["what"] for a in audit["disposition"]["actions"] if
               a.get("type") != "review_source" and (issue_id in a.get("gap_ids",[]) or element in a.get("gap_ids",[]))]
        if tasks:
            issue["supplement"]="；".join(tasks)
        issues.append(issue)
        for m in audit["bindings"]:
            if m["element"]!=element:
                continue
            direction="unknown" if m["grade"]=="仅相关" else "oppose" if m["polarity"]=="against" else "support"
            reason=m.get("reason") or m.get("bridge") or "已定位要件映射原文，具体理由待核。"
            for ref in m["refs"]:
                links[issue_id].append((ref,direction,reason))
        for pid in prop_ids:
            p=props[pid]
            links[issue_id].append((p["ref"],"unknown","卷内当事人命题："+str(p["value"])))
    for i in l2["issues"]:
        add(i["issue_id"],i["title"],i.get("element"),i.get("prop_ids",[]))
        for cid in i.get("cmp_ids",[]):
            if cid in pairs:
                refs_pair=tuple(props[pairs[cid][end]["prop_id"]]["ref"] for end in ("a","b"))
                conflicts[i["issue_id"]].append(refs_pair)
    for task in audit.get("source_review",{}).get("issues",[]):
        iid=task["board_id"]
        if task["restored"]:
            issues.append(dict(id=iid,label=task["title"]))
        by_anchor={refs[k]["anchor"]:k for k in task["refs"]}
        for ref in task["refs"]:
            links[iid].append((ref,"unknown",task["note"]))
        for left,right in task["pairs"]:
            if left in by_anchor and right in by_anchor:
                conflicts[iid].append((by_anchor[left],by_anchor[right]))
    covered={i.get("element") for i in l2["issues"]}
    for fid,f in audit["checks"]["floors"].items():
        if f["applicable"] and fid not in covered:
            add(fid,f["name"],fid,[])
    def suggestions(extraction,selected):
        sources={(s["document"],s["ref"]):eid for eid,s in extraction["evidence"].items()}
        for issue in selected:
            grouped=defaultdict(list)
            peers=defaultdict(set)
            for left,right in conflicts[issue["id"]]:
                endpoints=[sources.get((refs[k]["document"],refs[k]["anchor"])) for k in (left,right)]
                a,b=endpoints
                if a and b and a!=b:
                    peers[a].add(b)
                    peers[b].add(a)
            for ref,direction,reason in links[issue["id"]]:
                r=refs[ref]
                eid=sources.get((r["document"],r["anchor"]))
                if eid:
                    grouped[eid].append((direction,reason))
            for eid,items in grouped.items():
                dirs={d for d,_ in items if d!="unknown"}
                yield dict(case_id=extraction["case_id"],issue_id=issue["id"],evidence_id=eid,
                           direction=dirs.pop() if len(dirs)==1 else "unknown",
                           conflicts_with=sorted(peers[eid]),
                           reason="；".join(dict.fromkeys(note for _,note in items)))
    external=defaultdict(list)
    for field in audit["external"]:
        external[field["document"],field["anchor"]].append(field["quote"])
    def extract(chunk):
        events=[]
        for unit in chunk:
            for s in unit.body:
                quotes=external.get((unit.document,s.ref),[])
                if quotes and s.kind in ("答","陈述","记录"):
                    events.append(dict(speaker=None,actor=None,time_text=None,action=quotes[0] if quotes[0] in s.text else None,
                                       citations=[dict(ref=s.ref,quote=s.text)]))
        return events
    return issues,extract,suggestions
