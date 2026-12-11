"""03 的逐条审查和 04 的报告共用归类、原文定位与人工记录。"""
from collections import defaultdict

from 后台技能版.source_catalog import GROUP_LABELS
from 后台技能版.case_router import CATEGORIZED_SKILLS
from .filing import filing_sources
from .report_matching import file_dockets
from .report_sections import lending_tables, section_body


GROUPS = {"defendant": "被告证据", "plaintiff": "原告证据", "conflict": "矛盾证据", "review": "已有材料待核", "supplement": "待补充"}


def joined(values):
    return "、".join(dict.fromkeys(str(v) for v in values if v is not None and v != ""))


def review_rows(saved, filings):
    board = saved["board"]
    audit = saved.get("evidence_audit") or {}
    catalogued = audit.get("skill") in CATEGORIZED_SKILLS
    context_only = {(r["issue"],r["document"],r["anchor"]) for r in audit.get("context_only", [])}
    labels = {"navigation":"案件概述与目录", **GROUP_LABELS, **GROUPS} if catalogued else GROUPS
    by_issue = {key: {group: [] for group in labels} for key in board["issues"]}
    history = defaultdict(list)
    for m in board.get("moves", []):
        history[m.get("to_issue_id") or m["issue_id"], m["evidence_id"]].append(m)
    grouped = {}
    def append(issue, group, key, title, state, notes, ids=(), sources=(), originals=(), task=None):
        bucket = (issue, group, key)
        if bucket not in grouped:
            row = dict(ids=[], title=title, state=state, notes=[], sources=[], originals=[])
            if task:
                row.update(supplement=True, task_id=task)
            by_issue[issue][group].append(row)
            grouped[bucket] = row
        row = grouped[bucket]
        for name, values in (("notes",notes),("ids",ids),("sources",sources),("originals",originals)):
            for value in values:
                if value and value not in row[name]:
                    row[name].append(value)

    def locations(links):
        return [dict(document=l["document"], ref=l["anchor"], quote=l["quote"], original=l["original"],
                     title=l["title"]) for l in links]

    for card in board["cards"]:
        issue, eid = card["issue_id"], card["evidence_id"]
        source = board["evidence"][eid]
        filing = filings.get(eid, {})
        if catalogued and filing.get("navigation"):
            cite = {k:source[k] for k in ("document","ref","quote")}
            append(issue,"navigation",eid,filing["navigation"],"卷宗导航",["仅供了解案件或查找材料。"],sources=[cite])
            continue
        match = saved.get("report_matches", {}).get(issue, {}).get("entries", {}).get(eid, {})
        moves = history[issue, eid]
        move = moves[-1] if moves else {}
        edited_concern = any(m.get("column") in ("review","clear_review") or
                             m.get("from_column") == "review" or m.get("carry_concern") for m in moves)
        edited_conflict = any(m.get("column") in ("conflict","clear_conflict") or
                              m.get("from_column") == "conflict" for m in moves)
        column = match.get("column")
        cites = [{k:source[k] for k in ("document","ref","quote")}]
        links = locations(match.get("links", []))
        note = match.get("note") or card.get("reason")
        if move:
            note = move["reviewer"] + "：" + move["reason"]
        title = filing.get("document") or source["document"]
        original_filings = match.get("filings", {})
        parties = list(filing.get("parties", []))
        if not filing.get("manual"):
            for did, item in original_filings.items():
                if match.get("category") == "目录对应原件" and match["links"] and did != match["links"][0]["doc_id"]:
                    continue
                append(issue, item["party"], ("original", did), item["title"], "提交方已核对",
                       [match.get("note")], [eid], cites, locations(item["links"]))
            if not original_filings and column in ("defendant","plaintiff"):
                parties.append(column)
        for party in set(parties):
            append(issue, party, eid, links[0]["title"] if links else title,
                   "人工核定提交方" if filing.get("manual") else "提交方归属",
                   [note, "证明方向待判" if not match and card["direction"] == "unknown" else ""], [eid], cites, links)
        if card["conflicts_with"] or (column == "conflict" and not edited_conflict):
            peers = [{k:board["evidence"][peer][k] for k in ("document","ref","quote")}
                     for peer in card["conflicts_with"]]
            append(issue, "conflict", eid, title, match.get("category") if not peers else ("矛盾候选" if catalogued else "材料冲突"),
                   [note], [eid], cites, peers or links)
        if column == "supplement" and match.get("gap"):
            gap = match["gap"]
            append(issue, "supplement", eid, gap["what"], "报告列明补证",
                   [gap["what"], "用途：" + gap["why"], "验收：" + gap["acceptance"]], [], cites, links, eid)
        resolved = (column in ("plaintiff","defendant","conflict","supplement") or
                    (match.get("category") == "原卷正文对应" and original_filings))
        if filing.get("manual") and not parties:
            resolved = False
        source_group = filing.get("source_group")
        reasons = []
        if catalogued:
            direction = {"support":"支持该待证事实","oppose":"反驳该待证事实","unknown":"证明方向待核"}[card["direction"]]
            background = (issue,source["document"],source["ref"]) in context_only and card["direction"]=="unknown" and not card["concern"]
            if background:
                direction = "已定位背景材料"
            if source_group in GROUP_LABELS:
                filed_by = filing.get("submitter") or "卷内未核明"
                if filing.get("manual") and parties:
                    filed_by = "、".join(GROUPS[party].removesuffix("证据") for party in parties)
                append(issue,source_group,eid,title,direction,[note,"文书起点："+filing["start_anchor"],
                       "制作机关："+filing["issuer"] if filing["issuer"] else "",
                       "笔录对象："+filing["speaker"] if filing["speaker"] else "",
                       "提交方："+filed_by],[eid],cites)
                resolved = not (filing.get("manual") and not parties)
            else:
                reasons.append("尚未定位该段所属文书的正文标题或边界。")
            if card["direction"]=="unknown" and not background:
                reasons.append("该段与本争点的证明方向待核。")
            if filing.get("manual") and not parties:
                reasons.append("提交方已由人工标记待核。")
            if card["concern"]:
                reasons.append(card["concern"])
        pending = not (resolved or parties) or (card["concern"] and (not match or edited_concern))
        if match and column == "review" and not resolved and not filing.get("manual"):
            pending = True
        if pending or reasons:
            append(issue,"review",match.get("group",eid),title,"已有材料待核",
                   [*reasons,note or "提交方或对应原件尚待核对。"], [eid], cites, links)

    audit = saved.get("evidence_audit") or {}
    elements = {i["issue_id"]: i.get("element") for i in (audit.get("issue_map") or {}).get("issues", [])}
    for action in (audit.get("disposition") or {}).get("actions", []):
        if action.get("type") not in ("review_source","obtain_evidence","supplement_investigation","expert_examination","witness_notice","court_investigate"):
            continue
        if not all(action.get(k) for k in ("what","why","acceptance","action_id")):
            continue
        for issue in by_issue:
            if not {issue,elements.get(issue)}.intersection(action["gap_ids"]):
                continue
            if action["type"] == "review_source":
                append(issue,"review",action["action_id"],action["what"],"卷内复核",
                       [action["why"],"验收："+action["acceptance"]],sources=action.get("sources",()))
                continue
            append(issue,"supplement",action["action_id"],action["what"],"补证建议",
                   [action["what"],"用途："+action["why"],"验收："+action["acceptance"]],sources=action.get("sources",()),task=action["action_id"])
    for edit in saved.get("supplement_history", []):
        issue = edit["issue_id"]
        if issue not in by_issue:
            continue
        key = edit.get("task_id") or "manual"
        if (issue,"supplement",key) not in grouped:
            append(issue,"supplement",key,edit["text"],edit["status"],[],task=key)
        row = grouped[issue,"supplement",key]
        row.update(title=edit["text"], state=edit["status"], notes=[edit["text"],
                   *[n for n in row["notes"] if n.startswith(("用途：","验收："))],edit["reviewer"]+"："+edit["reason"]])
    return by_issue


def structured_report(saved, by_issue):
    from .seal_store import report_block
    layout=_text_report(saved,by_issue)
    visual=report_block(saved)
    if visual:
        layout["blocks"].append(visual)
    return layout


def _text_report(saved, by_issue):
    report, board = saved["report"], saved["board"]
    audit = saved.get("evidence_audit") or {}
    facts = audit.get("facts", {})
    refs = {r["ref_id"]: r for r in facts.get("refs", [])}
    files = dict.fromkeys(s["document"] for s in board["evidence"].values())
    for m in saved.get("report_matches", {}).values():
        files[m["document"]] = None
    codes = {name: f"卷{i}" for i,name in enumerate(files,1)}
    def loc(source):
        return codes.get(source["document"],source["document"]) + "·" + (source.get("anchor") or source["ref"])
    def refnames(ids):
        return joined(loc(refs[k]) for k in ids if k in refs)
    def evidence(ids):
        return joined(loc(board["evidence"][k]) for k in ids if k in board["evidence"])
    blocks = []
    if audit.get("pipeline") and audit.get("sections"):
        blocks.append({"text":"智能辅助、仅供参考。卷内段、表行可回查原件；转写本页码仅定位本次转写稿。"})
        cited = audit.get("skill") in CATEGORIZED_SKILLS
        tables = {} if cited else lending_tables(audit, refnames)
        for number,(title,body) in zip("一二三四五六",audit["sections"].items()):
            blocks.append({"heading":number+"、"+title})
            if title == "编目" and codes:
                blocks.append({"text":"\n".join(f"{code}：{name}" for name,code in codes.items())})
            blocks.extend(section_body(body, cited))
            blocks.extend(tables.get(title, []))
            if title=="争点图谱":
                reviewed=[r for r in report["findings"] if r.get("review_state")=="人工已复核"]
                if reviewed:
                    blocks.append(dict(title="人工复核意见",headers=["事项","结论","理由","依据"],
                        rows=[[r["label"],r["status"],r["text"],evidence(r["decision_evidence_ids"])] for r in reviewed]))
            if title=="后续处置":
                edits=saved.get("supplement_history",[])
                if edits:
                    blocks.append(dict(title="人工补证记录",headers=["事项","状态","复核人","理由"],
                        rows=[[r["text"],r["status"],r["reviewer"],r["reason"]] for r in edits]))
        blocks.append(dict(title="逐项证据归类与补证登记", headers=["待证事实","归类","材料或事项","审查意见","原文定位"],widths=[18,11,21,33,17],
            rows=[[board["issues"][i]["label"],("案件概述与目录" if g=="navigation" else GROUP_LABELS.get(g) or GROUPS[g]),r["title"],joined([r["state"],*r["notes"]]),
                   joined(loc(x) for x in r["sources"]+r["originals"])] for i,groups in by_issue.items()
                  for g,rows in groups.items() for r in rows]))
        return dict(title="证据审查报告",case_id=saved["case_id"],revision=saved["revision"],
                    case_type=report["case_type"],docket=joined(file_dockets(saved).values()),blocks=blocks)
    def heading(title):
        blocks.append({"heading":title})
    def table(headers, rows, title=""):
        blocks.append(dict(title=title, headers=headers.split("|"), rows=[
            [str(v) if v is not None and v != "" else "—" for v in row] for row in rows]))
    heading("〇、审查范围与材料来源")
    table("类别|项目是否需要|本报告处理", [
        ("材料范围","是",joined(f"{code}：{name}" for name,code in codes.items()) or "未登记材料"),
        ("原文核对","是",audit.get("source_note") or "按卷内文件和段、行定位核对。"),
        ("裁判结论","否","记录证据、争点和人工复核意见。")])
    for name in ("import_warnings","unread_scope"):
        for item in report.get(name, []):
            blocks.append({"text":item if isinstance(item,str) else "未完成处理：" + item["document"] + " " + joined(item["refs"])})
    heading("一、卷宗结构与材料编目")
    docs = facts.get("documents", [])
    table("编目|材料名称|卷内页次|证据种类|编目角色",
          [(d["doc_id"], d["name"], d.get("catalog_page") or refnames([d.get("start_ref")]), d.get("doc_type"),
            d.get("submitter") and "提交方：" + d["submitter"]) for d in docs] or
          [(code,name,"待核","已导入材料","待核") for name,code in codes.items()])
    heading("二、证据要素抽取与实体归一")
    parties = [(p["party_id"], joined(n["value"] for n in p["names"]), joined(p.get("procedural_roles", [])))
               for p in facts.get("parties", [])]
    if not parties:
        # 已上传的结构化报告可以转录其当事人表，同时保留报告定位和来源限定。
        report_tables = defaultdict(list)
        for r in refs.values():
            if r["document"] in audit.get("report_sources", []) and "第" in r["anchor"] and r["anchor"].startswith("表"):
                report_tables[r["document"],r["anchor"].split("第",1)[0]].append(r)
        for rows in report_tables.values():
            if rows[0]["quote"].split("\t") == ["归一ID","卷内称谓","角色"]:
                for r in rows[1:]:
                    cells = r["quote"].split("\t")
                    if len(cells) == 3:
                        parties.append((cells[0],cells[1],cells[2]+"（报告转述，"+loc(r)+"）"))
    table("归一ID|卷内称谓|角色", parties, "2.1 当事人实体")
    events = [(v.get("date"),label,v.get("amount",v.get("agreed_amount")),refnames([v.get("ref")]))
              for key,label in (("loans","借款约定"),("deliveries","交付"),("repayments","还款")) for v in facts.get(key, [])]
    if not events:
        events = [("",v.get("subject") or v.get("k_id"),v.get("value"),refnames([v.get("ref")]))
                  for v in audit.get("mapping", {}).get("keys", [])]
    table("时间|事件要素|金额／要点|依据定位", events, "2.2 关键时间与金额要素")
    heading("三、证据—要素—要件事实三级映射")
    bindings = audit.get("bindings", [])
    table("要件事实ID|待证命题|关键证据|映射状态",
          [(b["element"],b.get("element_label"),b["evidence_id"]+" "+refnames(b.get("refs",[])),
            joined([b.get("grade"),b.get("reason")])) for b in bindings] or
          [(r["issue_id"],r["label"],evidence(r["evidence_ids"]),"待复核") for r in report["findings"]])
    heading("四、证据三性审查（真实性／合法性／关联性）")
    maps = audit.get("mapping", {})
    adm = {x["evidence_id"]:x for x in maps.get("admissibility", [])}
    carriers = {x["doc_id"]:x for x in facts.get("carriers", [])}
    reviews = {x.get("carrier_id"):x for x in audit.get("audit", {}).get("carrier_review", [])}
    assessments = []
    for item in facts.get("evidence_items", []):
        eid = item["evidence_id"]
        carrier = carriers.get(item["doc_id"], {})
        carrier_note = reviews.get(carrier.get("carrier_id"), {})
        related = [b for b in bindings if b["evidence_id"] == eid]
        assessments.append((eid,item["name"],carrier_note.get("reason") or "待核",
                            "待专项核实",joined(b.get("element_label") for b in related) or "待核",
                            adm.get(eid, {}).get("basis") or joined(b.get("grade") for b in related) or "待评",
                            refnames([carrier.get("ref"),*carrier_note.get("refs",[]),*(r for b in related for r in b.get("refs",[]))])))
    table("编号|证据|真实性|合法性|关联性|证明力初评|依据定位",assessments)
    heading("五、逐要件三档判定")
    floors = audit.get("checks", {}).get("floors", {})
    if floors:
        table("要件|档次初评|理由（摘要）|依据定位",
              [(fid+" "+v["name"],v.get("evidence_status") or v.get("floor"),v.get("reason"),
               refnames(r for b in bindings if b["element"]==fid for r in b.get("refs", [])))
               for fid,v in floors.items() if v.get("applicable")],"5.1 要件映射初评")
    decisions = {d["issue_id"]:d for d in report.get("decision_history", []) if not d.get("stale")}
    table("要件|三档判定|理由（摘要）|依据定位", [(r["label"],r.get("status") or r.get("review_state"),
          r["text"]+("（复核人："+decisions[r["issue_id"]]["reviewer"]+"）" if r["issue_id"] in decisions else ""),
          evidence(r.get("decision_evidence_ids") or r["evidence_ids"])) for r in report["findings"]],"争点复核意见")
    heading("六、全案问题清单")
    allrows = [(board["issues"][iid]["label"],g,r) for iid,groups in by_issue.items()
               for g,rows in groups.items() for r in rows]
    def trace(row):
        return joined(loc(s) for s in row["sources"] + row["originals"])
    table("冲突ID|冲突描述|对立材料|影响|依据定位",
          [(f"C{i}", r["state"],"\n".join(s["quote"] for s in (r["originals"] or r["sources"])),label,trace(r))
           for i,(label,_,r) in enumerate((x for x in allrows if x[1]=="conflict"),1)], "6.1 证据冲突")
    gaps = [(r["label"],r["text"],evidence(r["evidence_ids"])) for r in report["problems"].get("证据缺口", [])]
    gaps += [(label,joined([r["state"],*r["notes"]]),"争点补证记录") for label,_,r in allrows if r.get("supplement")]
    table("缺口ID|缺失材料或补强方向|涉及事项|依据定位",
          [(f"G{i}", note,label,where) for i,(label,note,where) in enumerate(gaps,1)],"6.2 证据缺口")
    table("薄弱ID|材料|原因|影响",[(f"W{i}",evidence(r["evidence_ids"]),r["text"],r["label"])
            for i,r in enumerate(report["problems"].get("证明力薄弱", []),1)],"6.3 证明力薄弱")
    table("待证事实|归类|材料与原文|审查意见|依据定位",[(label,("案件概述与目录" if g=="navigation" else GROUP_LABELS.get(g) or GROUPS[g]),
          "\n".join(loc(s)+" "+s["quote"] for s in r["sources"]+r["originals"]), joined([r["state"],*r["notes"]]),trace(r))
          for label,g,r in allrows if not r.get("supplement")],"6.4 逐项证据归类")
    pending = defaultdict(list)
    for r in report["pending"]:
        pending[r.get("label",""),r["text"]].extend(r.get("evidence_ids", []))
    table("事项|待核原因|依据定位",[(label,note,evidence(ids)) for (label,note),ids in pending.items()],"6.5 原文待核")
    heading("七、证据图谱（文字版节点关系）")
    directions = {"support":"支持","oppose":"反驳","unknown":"证明方向待核"}
    edges = defaultdict(list)
    for card in board["cards"]:
        edges[card["issue_id"],card["direction"]].append(card["evidence_id"])
    table("待证事实|关系|材料定位",[(board["issues"][i]["label"],directions.get(d,d),evidence(ids)) for (i,d),ids in edges.items()])
    return dict(title="结构化证据审查报告",case_id=saved["case_id"],revision=saved["revision"],
                case_type=report.get("case_type") or "", docket=joined(file_dockets(saved).values()),blocks=blocks)
