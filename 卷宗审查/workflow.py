"""串联第二至四层。第一层的拆解结果作为参数传入，网页接口独立于这些函数。"""
from .layer2 import run_extraction
from .layer3 import build_board
from .layer4 import generate_report


def run_review(case, plan, issues, *, extract=None, proposals=(), corrections=(),
               confirmed_groups=(), moves=(), decisions=(), limit=1200, audit=None):
    """返回 extraction（台账）、board（当前卡片）和 report（结构化清单）。

    extract 和 proposals 可以由调用方注入。人工摘录、换队和复核意见按传入顺序处理。
    重读卷宗时可重放历史 moves 和 report["decision_history"]。后者含依据版本，
    上游相关证据变动后，旧的人工判定会标记为待复核。
    仅拖动卡片时直接调用 move_card 或 reassign_card，再调用 generate_report；
    此情形无需再次解析卷宗或请求模型。
    """
    # case = 本案卷宗，plan = 第一层拆解出的任务计划，issues = 本案需要核对的待证事实列表。
    # extract = 逐块摘录证据的函数，limit = 每个材料块的原文字符数上限。
    # corrections = 按原文位置保存的人工摘录修正，confirmed_groups = 人工确认属于同一人的提及分组。
    # extraction = 第二层的完整结果，包括原文台账、事件概览、处理进度和修正记录。
    extraction = run_extraction(case, plan, extract, corrections=corrections,
                                confirmed_groups=confirmed_groups, limit=limit)
    # proposals = 证据与待证事实的候选关系列表，也可以是产生候选关系的函数。
    # moves = 按发生顺序保存的人工换队和改挂记录，board = 应用这些记录后的证据看板。
    if callable(issues):
        issues = issues(extraction)
    if audit is not None:
        pending=audit.get("pending_quotes",[])
        extraction["pending_quotes"]=pending
        if audit.get("skill") == "fraud-review":
            summaries = {}
            for finding in audit["fraud"]["findings"]:
                summaries.setdefault(finding["node"], []).append(
                    f"{finding['proposition']}（{finding['verdict']}）：{finding['reason']}")
            extraction["fraud_findings"] = summaries
        extraction["pending_elements"]=[
            {"label":rec["element"]+" "+rec["name"],"text":rec["evidence_status"],"evidence_ids":[]}
            for rec in audit.get("checks",{}).get("floors",{}).values() if rec.get("evidence_status")]
        tracked=audit.get("source_review",{})
        for item in (*tracked.get("items",[]), *tracked.get("issues",[])):
            if item["missing"]:
                extraction["pending_elements"].append(dict(label="原文覆盖待核 · "+item["title"],
                    text=item["document"]+"　原位置缺失、已变更或不能唯一对应："+"、".join(item["missing"]),evidence_ids=[]))
        for link in audit.get("checks",{}).get("pending_links",[]):
            item=link["candidate"]
            extraction["pending_elements"].append({"label":"要件映射待核 · "+str(item.get("evidence_id","")),
                "text":f"{item.get('element') or item.get('k_id')}。{link['reason']}。候选位置：{item.get('refs') or item.get('ref')}。",
                "evidence_ids":[]})
        for check in audit.get("coverage",[]):
            if check["status"]=="fail":
                extraction["pending_elements"].append({"label":check["id"]+" "+check["name"],
                    "text":f"覆盖检查待核。缺项 {check['missing']}，不完整记录 {check['shell']}，多余项 {check['drift']}。",
                    "evidence_ids":[]})
        reports=set(audit.get("report_sources",[]))
        verified={(r["document"],r["anchor"]) for r in audit["external"]}
        unresolved={(r["document"],r["anchor"]) for r in pending if r.get("anchor") and r.get("scope")!="field"}
        sources=extraction["evidence"]
        guarded={eid for eid,s in sources.items() if s["document"] in reports or
                 (s["document"],s["ref"]) in unresolved or
                 ((s["document"],s["ref"]) not in verified and not s.get("event_indices"))}
        suggestions=proposals(extraction,issues) if callable(proposals) else proposals
        proposals=[]
        for row in suggestions:
            row=dict(row)
            eid=row["evidence_id"]
            if eid in guarded:
                note=("当前只核对了审查报告的转述，所述原始凭证待核。" if sources[eid]["document"] in reports
                      else "依据待核，此处技能摘录尚未通过原文校验。")
                row.update(direction="unknown",reason=note,concern=note,conflicts_with=[])
            elif row.get("conflicts_with"):
                row["conflicts_with"]=[p for p in row["conflicts_with"] if p not in guarded]
            proposals.append(row)
    board = build_board(extraction, issues, proposals, moves=moves)
    # decisions = 复核人对各项待证事实出具的意见，report = 根据当前看板形成的审查清单。
    report = generate_report(extraction, board, decisions=decisions)
    return {"extraction": extraction, "board": board, "report": report}
