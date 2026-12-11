"""第二层：按第一层计划摘录数据，使用同一批原文生成读卷概览。

case 使用已有卷宗格式：id、type、units。每个 unit 包含 document、context、body，
其中每个页段有 ref（页段编号）、kind（答/陈述/记录等）和 text（原始文本）。
PDF/OCR 适配器可以在进入本层前准备这些数据。本模块使用 Python 3.8 标准库。
"""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from typing import Sequence

from 第一层准确性评测.planning import inspect_plan
from .source_context import bank_units, with_identities, contextual_record
from .dialogue import boundary_batches, check_reply
from 第一层准确性评测.reading_core import (
    SourceUnit, Span, build_overview, plan_chunks, validate,
)


@dataclass(frozen=True)
class SourceCorrection:
    """某一正文锚点的人工采用记录，按修改顺序交给 run_extraction。

    records 填该锚点最终采用的全部事件，字段沿用抽取器的 JSON 约定。
    可以在原文选区补录事件，也可提交空序列撤销这一锚点的摘录。
    若此锚点有多项事件，改动其中一项时应同时传回该锚点其余要保留的事件。
    reviewer 和 reason 记录操作人、理由，供后续追溯。调用方负责保存修改历史。
    """

    case_id: str           # 案件编号
    document: str          # 材料名称，如“询问笔录”
    ref: str               # 该材料中的页段编号
    records: Sequence[dict]  # 复核人对这一页段最终采用的全部事件记录
    reviewer: str          # 复核人
    reason: str            # 本次人工改动的理由


def evidence_id(case_id, document, ref):
    """按案件、材料、页段产生稳定证据 ID，调整顺序或修改抽取字段不会改变它。"""
    # 使用 JSON 三元组，材料名或页段号含分隔符时也有唯一的输入表示。
    # anchor 是用于生成证据编号的原文位置，由 case_id（案件编号）、document（材料名）、ref（页段编号）组成。
    anchor = json.dumps([case_id, document, ref], ensure_ascii=False, separators=(",", ":"))
    return "ev-" + hashlib.sha256(anchor.encode("utf-8")).hexdigest()


def _prepare_sources(case, document_order):
    """按照已通过校验的计划，建立语义单元、原文索引和正文位置序号。"""
    # case 是本份卷宗，id 为案件编号，type 为案由，units 是输入的语义单元列表。
    # document_order 是计划规定的材料处理顺序；by_document 按材料名称收集语义单元。
    by_document = defaultdict(list)
    # sources 用材料名和页段号查原文，primary_order 保存正文页段序号，body_units 反查含该正文的单元。
    sources, primary_order, body_units = {}, {}, defaultdict(list)
    for raw in case["units"]:
        # raw 是输入中的单元字典；row 是其一条页段记录；unit 是转换后的完整语义单元。
        # context 是辅助上下文（如身份栏），body 是待摘录正文（如完整问答）。
        document = raw["document"]
        context = tuple(Span(**row) for row in raw.get("context", ()))
        body = tuple(Span(**row) for row in raw["body"])
        unit = SourceUnit(case["id"], document, context, body)
        by_document[document].append(unit)
        for span in context + body:
            # span 是单个页段，key 是其位置键；span.kind 为页段类型，span.text 为原文。
            key = (document, span.ref)
            if sources.setdefault(key, span) != span:
                raise ValueError("同一材料页段对应不同原文或类型：" + span.ref)
        for span in body:
            key = (document, span.ref)
            primary_order.setdefault(key, len(primary_order))
    units = [unit for document in document_order
             for unit in bank_units(list(with_identities(by_document[document])))]
    for unit in units:
        for span in unit.body:
            body_units[unit.document, span.ref].append(unit)
    return units, sources, primary_order, body_units


def _candidate_refs(row):
    citations = row.get("citations") if isinstance(row, dict) else None
    if not isinstance(citations, list):
        return []
    return list(dict.fromkeys(c["ref"] for c in citations
                              if isinstance(c, dict) and isinstance(c.get("ref"), str)))


def _event_list(response):
    if isinstance(response, dict) and set(response) == {"events"}:
        response = response["events"]
    if not isinstance(response, list):
        raise ValueError("抽取响应须为事件列表或仅含 events 列表的对象")
    return response


def _checked_event(chunk, row, required_fields):
    if required_fields and (not isinstance(row, dict) or set(row) != required_fields):
        raise ValueError("摘录字段与读卷 Skill 的事件结构不符")
    refs = set(_candidate_refs(row))
    if refs and all(isinstance(c, dict) and isinstance(c.get("quote"), str)
                    and isinstance(c.get("ref"), str) for c in row["citations"]):
        for unit in chunk:
            if (refs.intersection(s.ref for s in unit.body)
                    and refs <= {s.ref for s in unit.context + unit.body}):
                check_reply(unit, row)
                return validate((unit,), [contextual_record(unit, row)])[0]
    return validate(chunk, [row])[0]


def _read_blocks(units, extract, limit):
    """批量读原文，逐条接受或登记待核；原文范围与失败候选分别记录。"""
    # units 是已排序的语义单元；extract 是抽取回调；limit 是一个材料块允许的原文字符数。
    events, log, pending = [], [], []
    retry = getattr(extract, "retry_with_feedback", None)
    required = getattr(extract, "required_event_fields", None)
    for batch, chunk in enumerate(boundary_batches(units, limit), 1):
        # chunk 是当前材料块。s 和 span 均表示一个页段，spans 包含本块上下文和正文。
        body = [s for unit in chunk for s in unit.body]
        spans = list(chunk[0].context) + body
        # progress 是本块日志。refs 为正文页段编号列表，attempts 为调用次数，errors 为错误列表，status 为处理状态。
        progress = {"document": chunk[0].document, "refs": [s.ref for s in body],
                    "attempts": 0, "errors": [], "status": "待抽取"}
        log.append(progress)
        if not body or any(not span.text.strip() for span in spans):
            progress["status"] = "原文待核"
            continue
        if sum(len(span.text) for span in spans) > limit:
            progress["status"] = "超限待分段"
            continue
        if extract is None:
            # 服务尚未接入时仍可用原文和人工摘录生成清单。“待抽取”保留在处理进度中。
            continue
        for attempt in (1, 2):
            progress["attempts"] = attempt
            try:
                records = _event_list(retry(chunk, feedback=progress["errors"][-1])
                                      if attempt == 2 and retry else extract(chunk))
                break
            except (ValueError, RuntimeError, TimeoutError, ConnectionError) as exc:
                progress["errors"].append(str(exc))
                progress["status"] = "待核"
        else:
            continue  # 未取得事件列表，保留整块的重试与错误记录。

        accepted_refs, failed_refs = set(), set()
        body_refs = set(progress["refs"])
        rejected = []
        for index, raw in enumerate(records, 1):
            try:
                event = _checked_event(chunk, raw, required)
            except ValueError as exc:
                reasons = [str(exc)]
                refs = _candidate_refs(raw)
                known = [ref for ref in refs if ref in body_refs]
                # 仅一条候选且能唯一定位时，可用原单元重试；同块多条候选不互相替换。
                targets = [u for u in chunk if known and set(refs) <= {s.ref for s in u.body + u.context}]
                event = None
                if retry and len(records) == 1 and len(targets) == 1 and progress["attempts"] == 1:
                    progress["attempts"] = 2
                    try:
                        revised = _event_list(retry(tuple(targets), feedback=reasons[0]))
                        if len(revised) != 1 or set(_candidate_refs(revised[0])) != set(refs):
                            raise ValueError("重试未返回指向原位置的单条摘录")
                        event = _checked_event(tuple(targets), revised[0], required)
                    except (ValueError, RuntimeError, TimeoutError, ConnectionError) as error:
                        reasons.append(str(error))
                if event is None:
                    rejected.append({"id": f"B{batch}-R{index}", "status": "待核",
                                     "document": progress["document"], "refs": known,
                                     "scope_refs": progress["refs"] if not known else [],
                                     "candidate": raw, "errors": reasons})
                    failed_refs.update(known)
                    continue
            events.append(event)
            accepted_refs.update(_candidate_refs(event))
        progress["status"] = "完成"
        if rejected:
            pending.extend(rejected)
            log.pop()  # 以不重叠的页段状态供既有界面和第四层消费，保持原顺序。
            def status(ref):
                if ref not in failed_refs:
                    return "完成"
                return "部分摘录待核" if ref in accepted_refs else "待核"
            for state, group in groupby(progress["refs"], key=status):
                refs = list(group)
                relevant = [r for r in rejected if set(refs).intersection(r["refs"])]
                log.append(dict(progress, refs=refs, status=state,
                                errors=progress["errors"] + [e for r in relevant for e in r["errors"]],
                                pending_ids=[r["id"] for r in relevant]))
            unknown = [r for r in rejected if not r["refs"]]
            if unknown:
                log.append(dict(progress, refs=[], status="摘录位置待核", scope_refs=progress["refs"],
                                errors=[e for r in unknown for e in r["errors"]],
                                pending_ids=[r["id"] for r in unknown]))
    return events, log, pending


def _main_anchor(event, primary_order):
    # event 是一条事件。display_quotes 为供展示的完整原句列表，q 是其中一条带位置的引文。
    # 一项陈述可能跨多个正文页段。按输入中的正文位置确定主要锚点，
    # 同一组引文仅改变返回次序时仍然能够重放以往的人工修正。
    return min(((event["document"], q["ref"]) for q in event["display_quotes"]),
               key=primary_order.__getitem__)


def _apply_corrections(case_id, events, corrections, primary_order, body_units):
    """按原件定位重放人工记录。模型后来对同一处的再次提取服从已保存的人工快照。"""
    # corrections 是按操作顺序传入的人工修正。groups 按主要正文位置分组，audits 收集修改历史。
    groups, audits = {}, []
    for event in events:
        groups.setdefault(_main_anchor(event, primary_order), []).append(event)
    for edit in corrections:  # edit 是本次要采用的人工修正。
        if isinstance(edit, dict):
            edit = SourceCorrection(**edit)
        if edit.case_id != case_id or not edit.reviewer.strip() or not edit.reason.strip():
            raise ValueError("人工修正须注明本案、复核人和修改理由")
        anchor = (edit.document, edit.ref)  # 本次人工修正对应的正文位置
        if anchor not in body_units:
            raise ValueError("人工修正未指向本案已存在的正文：" + edit.ref)
        revised = []  # 该位置改后采用的全部事件
        for record in edit.records:  # record 是复核人提交的一条事件。
            # 每项人工新增也必须能在同一个原始语义单元中定位全部引文。
            # 同一正文可能带有不同上下文，因此只在确实包含该页段的单元中查找。
            last_error = None  # 最近一次定位或字段校验失败的原因
            for unit in body_units[anchor]:
                try:
                    candidate = validate((unit,), [record])[0]  # candidate 为该单元中校验通过的候选记录。
                    if _main_anchor(candidate, primary_order) != anchor:
                        raise ValueError("事件主要正文与所选修正位置不符")
                except ValueError as exc:
                    last_error = exc
                    continue
                revised.append(candidate)
                break
            else:
                raise ValueError("人工摘录无法回指所选原文：" + edit.ref) from last_error
        # evidence_id 定位被修改的证据；before 和 after 分别保存该位置修改前、后的事件列表。
        audits.append({"evidence_id": evidence_id(case_id, *anchor), "reviewer": edit.reviewer,
                       "reason": edit.reason, "before": groups.get(anchor, []), "after": revised})
        groups[anchor] = revised
    return [event for rows in groups.values() for event in rows], audits  # rows 为同一正文位置下的事件列表。


def run_extraction(case, plan, extract=None, *, corrections=(), confirmed_groups=(), limit=1200):
    """执行第二层并返回可供第三、四层共用的卷宗数据。

    plan 是第一层的原始 {case_id, tasks}；任务图不合格时抛出 ValueError。
    extract(chunk) 由调用者注入，可返回事件列表或 {"events": [...]}。
    limit 以原文字符计数；接真实 API 时适配器还需按模型 token 容量预留输出空间。
    confirmed_groups 是 reading_core.ConfirmedIdentity 序列。它单独处理有原文依据的
    人工身份确认，保留“同名可检索、各次提及有独立位置”的语义。
    """
    # plan 为第一层任务计划，tasks 为其中的子任务；inspection 保存计划检查结果，valid 表示可执行。
    # corrections 为人工摘录修正，confirmed_groups 为人工确认属于同一人的提及分组。
    inspection = inspect_plan(case, plan)
    if not inspection["valid"]:
        raise ValueError("第一层任务计划不可执行", inspection["errors"])
    if type(limit) is not int or limit <= 0:
        raise ValueError("单块字符上限须为正整数")
    units, sources, primary_order, body_units = _prepare_sources(case, inspection["document_order"])
    events, log, pending = _read_blocks(units, extract, limit)
    events, audits = _apply_corrections(case["id"], events, corrections, primary_order, body_units)
    # doc 是材料名的简写。original_text 以案件、材料和页段编号索引原文，供人工身份关联回查。
    original_text = {(case["id"], doc, ref): span.text for (doc, ref), span in sources.items()}
    # overview 为卷宗概览。people 是人物检索索引，dates 是日期索引，statements 是事件陈述列表；
    # event_summaries 为事件简述，citations 为带页段编号的引文，mentions 为词语在原文中的各次提及。
    # 简述字段：speaker 陈述人，actor 所述行为人，action 行为，target 行为对象；
    # time_text 行为时间原文，place_text 地点原文，amount_text 金额原文。
    overview = build_overview(events, confirmed_groups, original_text)

    # evidence 即可给后续各层使用的原文台账。未读页、背景页和零事件页也有自己的
    # 锚点。extracted_fields 只收录确实在本页段引用内出现过的原文字段。
    # linked 按页段汇集已有摘录；这里的 row 是当前页段在概览中对应的证据记录。
    linked = {(row["document"], row["ref"]): row for row in overview["evidence"]}
    header_refs = {(u.document,s.ref) for u in units for s in u.context
                   if s.kind in ("文书身份", "文书署名身份", "账户表头")}
    event_bodies = {(e["document"],q["ref"]) for e in events for q in e["display_quotes"]}
    # identities 按具体原页收录人工已确认的身份及依据。修改同名归并会触发相关意见复核。
    identities = defaultdict(dict)
    for entity_id, group in overview["entities"].items():
        for member in group["members"]:
            identities[(member.document, member.ref)][entity_id] = group
    evidence = {}
    for (document, ref), span in sources.items():
        eid = evidence_id(case["id"], document, ref)  # eid 是稳定证据编号的简写，对应台账记录的 id。
        row = linked.get((document, ref), {})
        # quote 是完整页段原文，is_body 标明是否为正文，event_indices 是关联事件在 statements 中的下标。
        evidence[eid] = {"id": eid, "case_id": case["id"], "document": document,
                         "ref": ref, "kind": span.kind, "quote": span.text,
                         "is_body": (document, ref) in body_units,
                         "context_only": (document, ref) in header_refs and (document, ref) not in event_bodies,
                         "confirmed_identities": identities.get((document, ref), {}),
                         "extracted_fields": row.get("extracted_fields", {}),
                         "event_indices": row.get("event_indices", [])}
    # case_type 是案由；结果中的 corrections 保存已采用修正的历史，包含前后对照。
    return {"case_id": case["id"], "case_type": case["type"], "overview": overview,
            "import_warnings": case.get("import_warnings", []),
            "import_edits": case.get("import_edits", []),
            "log": log, "pending_records": pending, "evidence": evidence, "corrections": audits}
