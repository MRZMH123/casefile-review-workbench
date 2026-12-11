"""第四层：把已定位的证据关系整理为辅助审查报告。兼容 Python 3.8。

generate_report 接受第二层台账、第三层看板和可选的人工意见。
每条人工意见含 issue_id、status、evidence_ids、reviewer、reason。
报告的 decision_history 可作为下一次生成报告时的 decisions 再传入。
"""

from collections import defaultdict
import hashlib
import html
import json

from .layer3 import _declarative


# SUFFICIENT、INSUFFICIENT、EXCLUDED 分别是充分支撑、支撑不足、不予采信三档意见。
SUFFICIENT = "已获充分支撑"
INSUFFICIENT = "支撑不足"
EXCLUDED = "因证据能力问题不予采信"


def _basis(case_id, issue, cards, evidence, scope):
    """只对本争点使用的关系、原文、摘录及卷宗处理范围取快照。

    复用旧报告的人工意见时，原文或证明关系发生变化会触发复核。
    排列顺序变化不会让同一批证据产生新版本。
    """
    # case_id 是案件编号，issue 是本项待证事实，cards 是关联卡片，evidence 是证据台账，scope 是处理范围。
    # material 收集参与版本计算的材料信息。card（排序时简写 c）是单张卡，eid 是证据编号，source 是原文记录。
    material = []
    for card in sorted(cards, key=lambda c: c["evidence_id"]):
        eid = card["evidence_id"]
        source = evidence[eid]
        # event_indices 只是第二层列表下标。别的事件插入或排序时，
        # 本争点的原文、摘录和关系可能均未变化，不应撤回已留痕的意见。
        # extracted_fields 是摘录字段表，k 是字段名，values 是该字段在原文中的取值，fields 是整理后的结果。
        fields = {k: sorted(values) for k, values in source.get("extracted_fields", {}).items()}
        material.append((eid, card["direction"], sorted(card["conflicts_with"]), card["source_id"],
                         card["concern"], source["document"], source["ref"], source["kind"],
                         source["quote"], fields))
        # 相同姓名可能对应不同人员。只把该页涉及的人工身份归并及逐字依据计入版本。
        identities = source.get("confirmed_identities", {})
        if identities:
            material.append({key: dict(group, members=sorted(group["members"]))
                             for key, group in identities.items()})
    # 分块边界也可能随着上下文预算改变，只记录每一原页段实际达到的状态。
    # s 是一条处理日志，document 是材料名，ref 是单个页段编号，status 是处理状态，covered 是逐段处理清单。
    covered = sorted({(s["document"], ref, s["status"])
                      for s in scope for ref in s["refs"] or [""]})
    # payload 是计算依据版本所用的完整序列化文本。
    payload = json.dumps([case_id, issue, material, covered], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _review_history(decisions, issue_cards, versions, case_id):
    """新意见必须引用本争点的证据。既往意见即使失效，仍保留修改记录。"""
    # decisions 是传入的人工意见，issue_cards 按争点收录卡片，versions 按争点收录最新依据版本。
    # history 保存历次复核记录，current 按争点记录最后一条；item 是正在读取的一条意见。
    history, current = [], {}
    for item in decisions:
        # issue_id 是争点编号，status 是人工选定的意见档次，reviewer 是复核人，reason 是复核理由。
        issue_id, status = item["issue_id"], item["status"]
        if item.get("case_id", case_id) != case_id or issue_id not in versions:
            raise ValueError("人工意见不属于本案当前争点")
        if status not in (SUFFICIENT, INSUFFICIENT, EXCLUDED):
            raise ValueError("人工意见须使用三档状态之一")
        if not isinstance(item["reviewer"], str) or not item["reviewer"].strip():
            raise ValueError("人工意见缺少复核人")
        reason = _declarative(item["reason"], "")
        if not reason:
            raise ValueError("人工意见须提供陈述式的复核理由")
        if not isinstance(item["evidence_ids"], (list, tuple)):
            raise ValueError("人工意见的 evidence_ids 应为证据编号列表")
        # evidence_ids 是意见引用的证据编号，ids 是去重后的编号；basis 是这次复核所依据的版本。
        ids = list(dict.fromkeys(item["evidence_ids"]))
        version = item.get("basis", versions[issue_id])
        # version 是留存版本，stale 表示依据已发生变化、原意见应重新复核。
        stale = version != versions[issue_id]
        if not stale:
            # available 用证据编号查本争点当前可引用的卡片；direction 是卡片的证明方向。
            available = {card["evidence_id"]: card for card in issue_cards[issue_id]}
            if any(eid not in available for eid in ids):
                raise ValueError("人工意见的依据必须已关联到本案本争点")
            if status == SUFFICIENT and not any(available[eid]["direction"] == "support" for eid in ids):
                raise ValueError("充分支撑意见须定位至少一条支持该事项的材料")
            if status == EXCLUDED and not ids:
                raise ValueError("证据能力意见须定位具体材料并说明复核理由")
        # record 是写入复核历史的一条完整记录。
        record = dict(case_id=case_id, issue_id=issue_id, status=status, evidence_ids=ids,
                      reviewer=item["reviewer"].strip(), reason=reason, basis=version, stale=stale)
        history.append(record)
        current[issue_id] = record
    return history, current


def generate_report(layer2, board, *, decisions=()):
    """生成逐要件清单、三类全案问题、待补方向、待核范围及可视化图谱数据。

    返回可直接 JSON 序列化的字典。status 为空表示尚待判断，不占用三档判定。
    每条 findings/problems/supplements 的 evidence_ids 可查 evidence 定位原文。
    无引用的缺口用 scope_key 回指已检查材料范围。
    """
    # layer2 是第二层的摘录结果，board 是第三层的证据看板，decisions 是按先后顺序传入的人工意见。
    # case_id 标识具体案件，case_type 表示案由。
    case_id = layer2["case_id"]
    if case_id != board["case_id"] or layer2["case_type"] != board["case_type"]:
        raise ValueError("证据台账与看板的案件信息不一致")
    # issues 是待证事实表，ledger 是第二层全案原文台账。log 是处理日志，b 是其中一条，refs 是页段编号列表。
    issues, ledger = board["issues"], layer2["evidence"]
    scope = [dict(document=b["document"], refs=list(b["refs"]), status=b["status"])
             for b in layer2["log"]]
    # scope 是本次读取范围，checked 是已处理部分，unread 是未完成部分，incomplete 表示读取范围尚不完整。
    checked = [s for s in scope if s["status"] == "完成"]
    unread = [s for s in scope if s["status"] != "完成"]
    incomplete = bool(unread) or not checked
    # groups 按争点分组卡片，evidence 只保存本次报告卡片所引用的原文，供读者回查。
    groups = defaultdict(list)
    evidence = {}
    for card in board["cards"]:
        eid, issue_id = card["evidence_id"], card["issue_id"]
        if issue_id not in issues or eid not in ledger or eid not in board["evidence"]:
            raise ValueError("看板存在无台账来源或无争点的证据关系")
        source = ledger[eid]
        if source["case_id"] != case_id or source["id"] != eid:
            raise ValueError("看板的证据编号或所属案件与原文台账不一致")
        if any(source[key] != board["evidence"][eid][key] for key in ("id", "case_id", "document", "ref", "kind", "quote")):
            raise ValueError("证据原文已变更，请根据最新台账重新生成看板")
        # id 是证据编号，document 是材料名，ref 定位页段，quote 是逐字原文，kind 是页段类型；k/key 代表字段名。
        evidence[eid] = {k: source[k] for k in ("id", "document", "ref", "quote", "kind")}
        groups[issue_id].append(card)
    # versions 用争点编号 key 索引依据版本；decisions_by_issue 用同一编号查最后一条人工意见。
    versions = {key: _basis(case_id, issue, groups[key], ledger, scope) for key, issue in issues.items()}
    history, decisions_by_issue = _review_history(decisions, groups, versions, case_id)

    # findings 是逐项审查意见，supplements 是补强方向，pending 是待核标记，problems 按类型汇集全案问题。
    findings, supplements, pending = [], [], []
    pending.extend(layer2.get("pending_elements",[]))
    for record in layer2.get("pending_quotes",[]):
        candidate=record["candidate"]
        quote=candidate.get("quote") if isinstance(candidate,dict) else None
        source=record.get("original")
        possible="、".join(r["anchor"] for r in record.get("possible_locations",[]))
        pending.append({"label":"技能摘录待核 · "+record["id"], "evidence_ids":[],
                        "text":f"{record['document']} {record.get('anchor') or '未定位'}。"
                               f"{record.get('field') or '摘录'}：{record['reason']}。"
                               f"模型引文：{quote or '未提供'}。对照原文：{source or '原位置不明'}。"
                               +("候选位置："+possible if possible else "")})
    problems = {"证据冲突": [], "证据缺口": [], "证明力薄弱": []}
    # nodes 是图谱节点，edges 是连接节点的关系；src 是当前证据的出处记录。
    nodes, edges = [], []
    for eid, src in sorted(evidence.items()):
        nodes.append({"id": "evidence/" + eid, "type": "evidence", "source": src})

    for issue_id, issue in issues.items():
        # label 是面向读者的争点名称；mapping_complete 表示第三层已完成该争点与材料的匹配。
        label = _declarative(issue["label"], "待证事项")
        # 读取完成只说明本机处理过材料。只有第三层明确确认逐项匹配完毕，
        # 才能从“没看到支持卡”推到“当前检查范围存在支持材料缺口”。
        mapping_complete = issue.get("mapping_complete") is True
        # cards 是本争点全部卡片，by_id 按证据编号查卡，ids 是这些编号，support 是其中支持本项主张的编号。
        cards = groups[issue_id]
        by_id = {c["evidence_id"]: c for c in cards}
        ids = sorted(by_id)
        # 自选对照组只审阅所选页段。其余正文若也没有人工挂卡，检查范围就仍有缺口。
        if mapping_complete and issue.get("evidence_groups") is not None:
            selected = {eid for group in issue["evidence_groups"] for eid in group}
            body_ids = {eid for eid, source in ledger.items() if source["is_body"] and source["quote"].strip()}
            mapping_complete = body_ids <= selected.union(ids)
        support = [eid for eid in ids if by_id[eid]["direction"] == "support"]
        # unresolved 为已挂到争点、但证明方向尚待判定的卡片；它们可能包含支持材料。
        unresolved = [eid for eid in ids if by_id[eid]["direction"] == "unknown"]
        # node 是争点的图谱节点编号，issue_problems 记录本争点已经出现的问题类型。
        node = "issue/" + issue_id
        nodes.append({"id": node, "type": "issue", "label": label})
        issue_problems = []

        # message 是陈述式说明，evidence_ids 是相关证据编号，scope_key 指向用来核查缺口的材料范围。
        def item(message, evidence_ids):
            return {"issue_id": issue_id, "label": label, "text": message,
                    "evidence_ids": sorted(set(evidence_ids)), "scope_key": "checked_scope"}

        # category 是问题类型，如证据冲突或证据缺口。
        def problem(category, message, evidence_ids):
            problems[category].append(item(message, evidence_ids))
            if category not in issue_problems:
                issue_problems.append(category)

        # source_id 是证据的来源组编号，families 按来源归组；conflict_pairs 记录去重后的冲突证据对。
        families, conflict_pairs = defaultdict(list), set()
        for eid in ids:
            card = by_id[eid]
            families[card["source_id"]].append(eid)
            # 每条边的 from/to 是起点与终点，type 是关系类型，这里采用卡片的证明方向 direction。
            edges.append({"from": "evidence/" + eid, "to": node,
                          "type": card["direction"], "source_id": card["source_id"]})
            # 同一材料的真实性疑点可与支持/反对方向并存；疑点只触发待核标记。
            if card["concern"]:
                pending.append(item("材料来源或形成程序待核。", [eid]))
            # concern 是来源或程序疑点，conflicts_with 是冲突对端编号列表，other 是列表中的一个对端。
            for other in card["conflicts_with"]:
                if other not in by_id or other == eid:
                    raise ValueError("冲突关系须定位同一争点下两条不同的材料")
                conflict_pairs.add(tuple(sorted((eid, other))))
        # left 和 right 是一对冲突原文的证据编号，报告两端都可定位。
        for left, right in sorted(conflict_pairs):
            problem("证据冲突", "两处材料记载存在已标记的冲突，双方原文分别保留。", [left, right])
            edges.append({"from": "evidence/" + left, "to": "evidence/" + right,
                          "type": "conflict", "issue_id": issue_id})
        # 同源信息来自第三层记录。只提示重复来源，不能据页数累计证明力。
        # same_source 是同一来源组的证据编号，下面的 other 指同组另一条证据。
        for same_source in families.values():
            if len(same_source) > 1:
                for other in same_source[1:]:
                    edges.append({"from": "evidence/" + same_source[0], "to": "evidence/" + other,
                                  "type": "same_source", "issue_id": issue_id})
        if len(support) > 1 and len({by_id[eid]["source_id"] for eid in support}) == 1:
            problem("证明力薄弱", "多处支持性记载出自同一来源，独立印证情况待核。", support)

        # decision 是该争点最后一条人工意见，current 在这里表示该意见当前是否有效。
        # status 是判定档次，state 是复核进度，text 是报告中显示的理由或待核说明。
        decision = decisions_by_issue.get(issue_id)
        current = decision is not None and not decision["stale"]
        findings_for_node = layer2.get("fraud_findings", {}).get(issue_id)
        moved = findings_for_node and any(issue_id in (m.get("issue_id"),m.get("to_issue_id"))
                                           for m in board.get("moves", []))
        if current:
            status, state, text = decision["status"], "人工已复核", decision["reason"]
        elif findings_for_node and not moved and decision is None:
            status, state, text = None, "专项逐项审查", "\n".join(findings_for_node)
        elif support or unresolved or incomplete or not mapping_complete or decision is not None:
            status, state, text = None, "待人工复核", "现有材料的支撑程度待复核。"
        else:
            status, state, text = INSUFFICIENT, "辅助意见", "已检查范围内尚无关联到此事项的支持材料。"
        if decision and decision["stale"]:
            pending.append(item("关联材料或卷宗处理范围已变更，前次人工意见待复核。", ids))
        if not support:
            if incomplete:
                pending.append(item("当前材料处理范围未完整，支持材料覆盖情况待复核。", ids))
            elif not mapping_complete:
                pending.append(item("此事项的材料匹配仍待完成，支持材料覆盖情况待核。", ids))
            elif unresolved:
                pending.append(item("已关联材料的证明方向待复核。", unresolved))
            elif status != EXCLUDED:
                problem("证据缺口", "已检查范围内未关联支持此事项的材料。", ids)
        elif current and status in (INSUFFICIENT, EXCLUDED):
            problem("证明力薄弱", text, decision["evidence_ids"] or support)
        # source_statements 逐条展示与本争点关联的原文、种类和证据编号，随人工补录一起更新。
        # 同一陈述可提及几笔钱，逐字呈现比直接合计更能保留谁作了什么陈述。
        source_statements = []
        for eid in ids:
            source = ledger[eid]
            if not source.get("event_indices") or source["kind"] not in ("答", "陈述", "记录"):
                continue
            # verification_note 是挂在这段引文旁的核对提醒。当前人工意见明确引用过该段时采用人工结果。
            statement = {"evidence_id": eid, "kind": source["kind"], "quote": source["quote"],
                         "document": source["document"], "ref": source["ref"]}
            if source["kind"] in ("答", "陈述") and not (current and eid in decision["evidence_ids"]):
                statement["verification_note"] = "该陈述所述事实待结合其他材料核对。"
            source_statements.append(statement)
        # review_state 保存复核进度，decision_evidence_ids 专指当前人工意见引用的证据，source_groups 保存同源分组。
        findings.append(dict(item(text, ids), status=status, review_state=state, basis=versions[issue_id],
                             decision_evidence_ids=decision["evidence_ids"] if current else [],
                             source_groups=dict(families), source_statements=source_statements))
        if issue_problems or any(card["concern"] for card in cards):
            # direction 在此处指补强方向，取自争点的 supplement；categories 列出促成该提示的问题类型。
            direction = _declarative(issue.get("supplement"), "核对相关原始材料，定位可独立印证该事项的记录。")
            supplements.append(dict(item(direction, ids), categories=issue_problems))
    # checked_scope、unread_scope 分别收录已检查和未完成的材料范围，decision_history 是复核历史。
    # graph 是证据图谱（含节点和边），notice 是随报告显示的使用提示。
    revised_sources = list(dict.fromkeys((edit["document"], edit["ref"])
                           for edit in layer2.get("import_edits", [])))
    return {"case_id": case_id, "case_type": layer2["case_type"], "notice": "智能辅助、仅供参考",
            "import_warnings": layer2.get("import_warnings", []),
            "import_reviewed_refs": [{"document": doc, "ref": ref} for doc, ref in revised_sources],
            "findings": findings, "problems": problems, "supplements": supplements, "pending": pending,
            "checked_scope": checked, "unread_scope": unread, "evidence": evidence,
            "decision_history": history, "graph": {"nodes": nodes, "edges": edges}}


def render_markdown(report):
    """导出人读清单。在清单中点击证据序号可跳到附录查看材料、页段与逐字原句。"""
    # report 是 generate_report 输出的完整报告。value 是要写入 Markdown 的值，char 是需转义的单个字符。
    def literal(value):
        # 转义动态文本，避免卷宗里的 Markdown 改写报告布局。
        text = html.escape(str(value)).replace("\r", " ").replace("\n", " ")
        for char in ("\\", "`", "*", "_", "[", "]", "|"):
            text = text.replace(char, "\\" + char)
        return text

    # eid 是稳定的证据编号，i 是从 1 开始的展示序号；numbers 保存二者的对应关系。
    numbers = {eid: i for i, eid in enumerate(report["evidence"], 1)}

    # ids 是该条意见引用的证据编号列表，links 将它们转换成可点击的页内链接。
    def links(ids):
        return " ".join("[证据{}](#ev-{})".format(numbers[eid], numbers[eid]) for eid in ids)

    # lines 是待拼接的报告文本行，finding 是一条审查意见，decision_links 是其中人工意见的依据链接。
    lines = ["# 卷宗证据审查清单", "", literal(report["notice"]), "",
             "案件 " + literal(report["case_id"]) + " · " + literal(report["case_type"]), ""]
    if report.get("import_warnings") or report.get("import_reviewed_refs"):
        lines.extend(["## 原件导入与校对", ""])
        for warning in report.get("import_warnings", []):
            lines.append("- " + literal(warning))
        for source in report.get("import_reviewed_refs", []):
            lines.append("- {} · {}：此处引用使用人工校对稿。".format(literal(source["document"]), literal(source["ref"])))
        lines.append("")
    lines.extend(["## 逐要件意见", ""])
    for finding in report["findings"]:
        decision_links = links(finding["decision_evidence_ids"])
        lines.append("- **{}** · {} · {}。{} {}".format(
            literal(finding["label"]), finding["status"] or "待判断", finding["review_state"],
            literal(finding["text"]), links(finding["evidence_ids"])))
        if decision_links:
            lines.append("  本次人工意见所引材料 " + decision_links)
        for statement in finding.get("source_statements", []):
            lines.append("  - {} · {} {}".format(literal(statement["kind"]), literal(statement["quote"]),
                                                  links([statement["evidence_id"]])))
            if statement.get("verification_note"):
                lines.append("    " + literal(statement["verification_note"]))
    # sections 包含各报告栏目，title 是栏目标题，entries 是该栏所有条目，entry 是其中一条。
    sections = list(report["problems"].items()) + [
        ("待补证据与补强方向", report["supplements"]), ("原文待核标记", report["pending"])]
    for title, entries in sections:
        lines.extend(["", "## " + title, ""])
        for entry in entries:
            lines.append("- {} · {} {}".format(literal(entry["label"]), literal(entry["text"]),
                                              links(entry["evidence_ids"])))
        if not entries:
            lines.append("本次清单无条目。")
    for title, scope in (("已检查材料范围", report["checked_scope"]), ("未完成处理的原页", report["unread_scope"])):
        lines.extend(["", "## " + title, ""])
        # scope 是当前栏目列出的处理范围，block 是其中一条材料块记录。
        for block in scope:
            lines.append("- {} · {} · {}".format(literal(block["document"]),
                         literal("、".join(block["refs"]) or "材料目录"), literal(block["status"])))
        if not scope:
            lines.append("本次清单无条目。")
    lines.extend(["", "## 引用原文", ""])
    for eid, source in report["evidence"].items():
        # n 是证据在附录的展示序号，line 是这份证据的一行原文。
        n = numbers[eid]
        lines.extend(['<a id="ev-{}"></a>'.format(n), "",
                      "**证据{}** · {} · {}".format(n, literal(source["document"]), literal(source["ref"])), "",
                      "> " + "\n> ".join(literal(line) for line in source["quote"].splitlines()), ""])
    return "\n".join(lines).rstrip() + "\n"
