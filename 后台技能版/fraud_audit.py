"""将刑事诈骗模块的原文、要件和逐项处置接入正式工作台。"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from .meta_review import ask, catalog_sources, require, SECTIONS
from .semantic_review import split_statements, scope_index
from 卷宗审查.dialogue import Q, A
from .刑事诈骗模块.engine import FraudReview
from .刑事诈骗模块 import fraud_review as business


def audit_case(case, complete):
    complete = getattr(complete, "stream", complete)
    refs, docs, _, batches = catalog_sources(case, complete)
    titles = {d["doc_id"]: d["name"] for d in docs}
    facts = dict(documents=docs, refs=list(refs.values()))
    index = {rid: dict(text=r["quote"], zone="导航" if r.get("navigation") else "正文")
             for rid, r in refs.items()}
    review = FraudReview(complete, index)
    packs = []
    previous = None
    for batch in batches:
        chunks = []
        size = 0
        for r in batch:
            title = titles.get(r.get("doc_id"), r["document"])
            if chunks and (size+len(r["quote"]) > 1300 or chunks[-1]["document"] != r["document"]):
                packs.append(chunks)
                chunks, size = [], 0
            if not chunks:
                context = []
                if (previous and previous.get("doc_id") and r.get("doc_id")==previous["doc_id"]
                        and r["document"]==previous["document"] and Q.match(previous["quote"]) and A.match(r["quote"])):
                    context.append(previous["quote"])
                chunks.append(dict(document=r["document"], context=context, body=[]))
            chunks[-1]["body"].append([r["ref_id"], title, r["quote"]])
            size += len(r["quote"])
            previous = r
        packs.append(chunks)
    rows, pending = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for part, missed, warnings in pool.map(review.extract_batch, enumerate(packs, 1)):
            rows.extend(part)
            pending.extend(missed)
            review.warnings.extend(warnings)
    require(rows, "诈骗专项未找到可定位的实体证据，请检查导入原文。")
    for i, row in enumerate(rows, 1):
        row["id"] = f"E{i}"
    verified = {r["rid"] for r in rows}
    def boundaries(model, rules, task, data, check):
        return ask(model, rules+"\n"+task, data, check)
    semantic = split_statements(dict(documents=docs, refs=[r for r in refs.values() if not r.get("navigation")]),
                                verified, complete, boundaries)
    units = scope_index(semantic)
    for row in rows:
        row["semantic_units"] = units.get(row["rid"], [])
    edges = review.map_evidence(rows)
    findings = review.compare(rows, edges)
    require(findings, "诈骗专项没有可回查的要件判断，请核对摘录和映射。")
    actions = review.plan_actions(findings)
    return build_audit(case, facts, refs, review, rows, edges, findings, actions, pending, semantic)


def build_audit(case, facts, refs, review, rows, edges, findings, planned, pending, semantic):
    evidence = {r["id"]: r for r in rows}
    def cite(eid):
        e = evidence[eid]
        ref = refs[e["rid"]]
        return dict(document=ref["document"], ref=ref["anchor"], quote=e["quote"])

    def locations(ids):
        return "；".join(dict.fromkeys(c["document"]+"·"+c["ref"] for c in map(cite, ids)))

    sections = {key: [] for key in SECTIONS}
    sections["编目"].append(f"刑事诈骗专项审查。已定位 {len(rows)} 条证据摘录。"
                          f"语义切分形成 {len(semantic['units'])} 个原文单元，{len(semantic['pending'])} 段切分待核。")
    for doc in facts["documents"]:
        sections["编目"].append(f"{doc['name']}〔{doc['file']}·{doc['start_anchor']}〕")
    mentions = business.stage_context(review.index)
    for m in mentions:
        r = refs[m["ref"]]
        sections["案件事实与当事人"].append(f"卷内程序记载「{m['marker']}」〔{r['document']}·{r['anchor']}〕")
    people = business.people(rows)
    for person in people:
        sections["案件事实与当事人"].append(f"{person['person']}（卷中称谓：{person['reported_role']}）〔{locations(person['basis'][:2])}〕")
    issues, comparisons, verdicts, bindings, actions = [], [], [], [], []
    context_only = []
    for node, info in review.nodes.items():
        local = [f for f in findings if f["node"] == node]
        if not local:
            continue
        issue = dict(issue_id=node, element=node, title=info["label"], cmp_ids=[])
        issues.append(issue)
        representative = next((f for f in local if f["verdict"] == "已获充分支撑" and f["basis"]), None)
        if representative:
            sections["案件事实与当事人"].append(
                f"{info['label']} · {representative['proposition']}。{representative['reason']}〔{locations(representative['basis'])}〕")
        angles = defaultdict(set)
        failed = set()
        for edge in (e for e in edges if e["node"] == node):
            direction = edge["direction"]
            rid = edge["rid"]
            angles[rid].add(direction)
            if not edge["verified_mapping"]:
                failed.add(rid)
            bindings.append(dict(element=node, refs=[rid], grade="仅相关" if direction=="背景" else "有引文",
                                 polarity="against" if direction=="反驳" else "for", reason=edge["reason"]))
        for f in local:
            ids = list(dict.fromkeys(f["basis"]+f["against"]+f["trigger"]))
            loc = locations(ids)
            prefix = f"{info['label']} · {f['proposition']}"
            sections["要件映射"].append(f"{prefix}　{f['verdict']}。{f['reason']}〔{loc}〕")
            if f["quality"]:
                sections["三性审查"].append(f"{prefix}　{f['quality']}〔{loc}〕")
            if f["issue"] != "无":
                sections["争点图谱"].append(f"{prefix}　{f['issue']}。{f['reason']}〔{loc}〕")
            if f["verdict"] == "技术未判定":
                failed.update(evidence[e]["rid"] for e in ids)
            if f.get("conflict"):
                c = f["conflict"]
                key = f"C{len(comparisons)+1}"
                comparisons.append(dict(cmp_id=key, reason=c["difference"], a=dict(prop_id=c["left"]), b=dict(prop_id=c["right"])))
                verdicts.append(dict(cmp_id=key,verdict="real_conflict"))
                issue["cmp_ids"].append(key)
        for rid, directions in angles.items():
            if directions == {"背景"} and rid not in failed:
                context_only.append(dict(issue=node,document=refs[rid]["document"],anchor=refs[rid]["anchor"]))
    for i, action in enumerate(planned, 1):
        ids = list(dict.fromkeys(action["basis"]+action["against"]+action["trigger"]))
        kind = action["kind"]
        # 只有明确要求补取新材料的任务才进入“待补充”列。
        actions.append(dict(action_id=f"A{i}", type="obtain_evidence" if kind=="待补充" else "review_source",
                            gap_ids=[action["node"]], what=action["action"], why=action["proposition"],
                            acceptance=action["acceptance"], sources=[cite(e) for e in ids]))
        sections["后续处置"].append(f"{kind} · {action['action']}。验收：{action['acceptance']}〔{locations(ids)}〕")
    pending_quotes = []
    for i, item in enumerate(pending, 1):
        r = refs.get(item["rid"])
        first, last = refs[item["first"]], refs[item["last"]]
        pending_quotes.append(dict(id=f"待核{i}", document=(r or first)["document"], anchor=r["anchor"] if r else "",
                                   original=r["quote"] if r else "", candidate=dict(quote=item["candidate_quote"]),
                                   scope="field", reason="局部复核后引文或命题仍未通过校验",
                                   possible_locations=[dict(anchor=x["anchor"]) for x in (first,last)]))
    if pending_quotes:
        sections["后续处置"].append(f"{len(pending_quotes)} 条候选摘录仍需对照原件，位置见报告原文待核标记。")
    for warning in review.warnings:
        sections["后续处置"].append(warning)
    external = [dict(ref=e["rid"], document=refs[e["rid"]]["document"], anchor=refs[e["rid"]]["anchor"], quote=e["quote"]) for e in rows]
    return dict(skill="fraud-review", pipeline=dict(case_type=case["type"], status="complete"), facts=facts,
                sections={k:"\n\n".join(v) or "本项未形成有原文依据的记录。" for k,v in sections.items()},
                semantic_review=semantic, pending_quotes=pending_quotes, external=external, bindings=bindings,
                context_only=context_only, checks=dict(floors={}), disposition=dict(actions=actions),
                issue_map=dict(issues=issues, comparisons=comparisons, verdicts=verdicts,
                               propositions=[dict(prop_id=r["id"],ref=r["rid"],value=r["fact"]) for r in rows]),
                fraud=dict(findings=findings, evidence=rows, mappings=edges, warnings=review.warnings,
                           rule_checks=review.rule_checks, transaction_groups=business.transactions(rows),
                           procedural_mentions=mentions, people=people,
                           reference_notes=business.reference_notes([i["element"] for i in issues])))
