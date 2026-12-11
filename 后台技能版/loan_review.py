"""从逐字摘录补齐交付争议、差额根据和结清文书的绑定。"""
from collections import defaultdict
import re

from .backend_skill import AUDIT, resource


def separate_transaction_link(item, deliveries, repayments):
    """同一归属行误带两个方向时，仅用金额、原段与借款编号一致的交易恢复方向。"""
    if not item.get("delivery_id") or not item.get("repayment_id"):
        return item
    matches=[]
    for key,table in (("delivery_id",deliveries),("repayment_id",repayments)):
        tx=table.get(item[key])
        if (tx and tx.get("ref")==item.get("ref") and tx.get("amount")==item.get("amount")
                and (not tx.get("loan_id") or tx["loan_id"]==item.get("loan_id"))):
            matches.append(key)
    if len(matches)!=1:
        raise ValueError(f"{item.get('ref')} 同一归属行同时引用放款与还款，原件无法确定唯一方向；请拆开并分项引证。")
    return {k:v for k,v in item.items() if k not in ("delivery_id","repayment_id") or k==matches[0]}


def check_settlement(record, ref, doc, targets, expected_doc, loans, repayments):
    """校验记录所述行为的正文依据。文书进入应审清单不等于正文支持结清。"""
    kind = record["settle_kind"]
    raw = ref.get("source_quote", ref["quote"])
    line = "".join(raw.split())
    title = doc["name"] + (doc.get("doc_type") or "")
    where = f'{record.get("settlement_id","?")} / {doc["name"]} / {ref["ref_id"]}（{ref.get("anchor","")}）'
    def reject(reason):
        raise ValueError(f"{where}：{reason}。引文：{raw[:100]}")
    if kind is None:
        if not expected_doc or not record.get("review_reason"):
            reject("性质未明须属于应审文书并注明待核原因")
    else:
        if (re.search(r"诉状|答辩|质证意见|证据清单|举证清单|证据目录|代理词", title)
                or re.match(r"^(?:证据(?:名称|形式|来源)|证明(?:目的|内容))[:：]", line)
                or line == "".join(doc["name"].split())
                or re.fullmatch(r"(?:收条|收据|结算借条)[（(].*[）)]",line)
                or "\t" in raw and re.search("证明|原件|复印件",raw)):
            reject("请改引本件凭证的行为正文")
        if kind == "结清":
            if not targets.closure_statement(raw) or not re.search(r"已|全部|结清了|(?:本息|本金|利息|借款|款项|欠款|账款|双方往来)(?:均|现)?(?:结清|两清|了结)|清偿完毕",line):
                reject("需引用本笔债务已清偿的记载或背书")
        elif kind == "部分清偿":
            if targets.receipt_direction(line) == "交付":
                reject("原件记载借款人收到出借款，应登记交付")
            booked = any(r.get("ref") == ref["ref_id"] and r.get("status") == "有凭证" for r in repayments)
            receipt = targets.receipt_direction(line) == "清偿" or re.search(r"已偿还|已归还|已付(?:清|还)|(?:收到|收取).{0,24}还来",line)
            if re.search(r"(?:未|没有|并未|尚未|没有实际|拟|计划|承诺|预计)(?:收到|收取|支付|偿还|归还)",line) or not (receipt or booked):
                reject("部分清偿须引用实收正文或已核还款交易行")
            if "利息" in line and "本金" not in line and "本息" not in line and receipt and record.get("settled_scope") != "利息":
                reject("仅载收到利息，范围须登记为利息")
        elif kind == "换条":
            renewed = re.search(r"换条|重新(?:出具|立|出条)|重立|(?:截至|尚欠|结欠|结转|结算后)",line)
            if not renewed or not re.search(r"借条|借据|结算|对账|协议", title):
                reject("换条须引用续立凭证确认旧债或余额的正文")
            successor = record.get("successor_loan_id")
            if successor not in loans or successor in record["settled_loan_ids"]:
                reject("换条须关联事实表内独立的新凭证编号")
    if kind != "换条" and record.get("successor_loan_id"):
        reject("仅换条可填写新凭证编号")
    stated, amount = record.get("amount_stated"), record.get("closed_amount")
    if type(stated) is not bool or (stated and (type(amount) not in (int,float) or amount <= 0)) or (not stated and amount is not None):
        reject("金额标记和记载数额不一致")
    if stated and not re.search(r"(?:[\d一二三四五六七八九十百千万亿零壹贰叁肆伍陆柒捌玖拾佰仟萬億]+[万千百]?元|[¥￥]\d)",line):
        reject("引文未载清偿数额，不能从借条票面或其他往来推算")


def reconcile_loans(facts, fields, complete, ask, module):
    targets = module(AUDIT,"audit_targets")
    by_ref = {r["ref_id"]:r for r in facts["refs"]}
    excerpts = defaultdict(list)
    for e in fields:
        if e["ref"] in by_ref:
            excerpts[e["ref"]].append(e["quote"])
    loans = {l["loan_id"]:l for l in facts["loans"]}
    deliveries = {d["delivery_id"]:d for d in facts["deliveries"]}
    docs_to_check = {d["doc_id"] for d in targets.settlement_targets(facts)}
    if not loans and not docs_to_check and not facts.get("settlements"):
        return
    task = """复核当前卷的财务出处。只返回对象，包含以下四个数组：
    disputes:[{delivery_id,ref,quote,by}]，仅收双方对实际交付有明确争执的款项，引用否认交付的原话。
    differences:[{loan_id,sources:[{by,ref,quote}]}]，逐笔比较约定款和有凭证的交付；有差额时引用直接解释该差额的陈述。
    例如预扣费用引用当事人对差额缘由的说明；现金交付被否认则分别引用借条或交付主张及否认。保留各方说法。
    所有quote均为摘录内的连续原字串。by写当事人或文书上的归属。无来源的原因留空供待核。
    historical_loans:[{loan_id,agreed_amount,ref}]，仅其他往来借款，独立于本案诉争。若已有编号沿用，否则用H加序号。
    settlements:[{settlement_id,doc_id,settle_kind,settled_loan_ids,settled_scope,ref,amount_stated,closed_amount,successor_loan_id}]。
    settle_kind只能取结清、部分清偿、换条，性质未明用null；settled_scope填本金、利息、本息或null。
    ref按行为分类引用原件正文。优先登记应审清单内文书。借款人收到借款只入交付，债权人收到还款才入清偿，收据名称不决定方向。常规转账在repayments登记，勿再逐笔抄入settlements。
    结清须引已发生事实；部分清偿引实收款项（利息收条范围为利息）；换条须引续立凭证尚欠余额，successor_loan_id用loans中对应新条编号。
    正文未载清偿金额，amount_stated=false且closed_amount=null。原借条票面金额不能冒作批注载明的清偿额。
    还款已发生但关联借款不明时，仅部分清偿或性质未明可用settled_loan_ids=[]，并填review_reason。性质未明均须写原因。
    旧债续立凭证的differences引用新条余额正文解释没有新增交付。有反诉的旧交易属于本案。
    历史借款的ref引用该笔借款本金原文，结清关联该历史编号。未来还款安排和未结清表述保留在原摘录。
    送审的已有结清记录也要逐条复核并保留有据记录。"""
    # 同件借条的票面和背书往往分两段。摘录只有说明行时，仍可回查同件原文。
    source_rows = {k:r for k,r in by_ref.items() if r["doc_id"] in docs_to_check}
    evidence = [{"ref":r,"doc_id":by_ref[r]["doc_id"],"quotes":q} for r,q in excerpts.items()]
    documents = {d["doc_id"]:d for d in facts["documents"]}
    data = {"loans":facts["loans"],"deliveries":facts["deliveries"],"repayments":facts["repayments"],"documents":facts["documents"],
            "历史借款候选":facts.get("historical_loans",[]),"结清候选":facts.get("settlements",[]),
            "结清文书待核":sorted(docs_to_check),"结清文书原文":list(source_rows.values()),"摘录":evidence}

    def cited(s):
        if not s.get("by") or not s.get("quote") or not any(s["quote"] in q for q in excerpts.get(s.get("ref"),[])):
            raise ValueError("说明须注明陈述人，并从该ref摘录逐字引用："+str(s.get("ref")))

    def validate(x):
        for k in ("disputes","differences","historical_loans","settlements"):
            if not isinstance(x.get(k),list):
                raise ValueError("缺数组 "+k)
        history = {l["loan_id"]:l for l in x["historical_loans"]}
        if len(history)!=len(x["historical_loans"]):
            raise ValueError("历史借款编号重复")
        for h in history.values():
            if h.get("ref") not in (source_rows.keys()|excerpts.keys()) or not isinstance(h.get("agreed_amount"),(int,float)):
                raise ValueError(f"历史借款需要有效ref及数字agreed_amount，收到 {h}")
            if h["loan_id"] in loans and loans[h["loan_id"]]["ref"]!=h["ref"]:
                raise ValueError("不同借款不可共用编号")
        for d in x["disputes"]:
            if d["delivery_id"] not in deliveries:
                raise ValueError("交付编号不存在")
            cited(d)
        for d in x["differences"]:
            if d["loan_id"] not in loans:
                raise ValueError("差额只能归到本案借款")
            for s in d["sources"]:
                cited(s)
        for s in x["settlements"]:
            ref=by_ref.get(s.get("ref"))
            ids = s.get("settled_loan_ids")
            if not ref or ref["doc_id"]!=s["doc_id"] or not isinstance(ids,list):
                raise ValueError(f'{s.get("settlement_id")}：须引用本件文书且提供借款编号数组，收到 {s.get("doc_id")} / {s.get("ref")}')
            if not ids and not (s.get("settle_kind") in ("部分清偿",None) and s.get("review_reason")):
                raise ValueError(f'{s.get("ref")}：须关联具体借款，归属不明的收款须写待核原因')
            if s.get("settle_kind") not in ("结清","部分清偿","换条",None):
                raise ValueError("settle_kind须使用结清、部分清偿、换条，或null")
            if targets.closure_statement(ref["quote"]) and "已还清" in ref["quote"] and s.get("settle_kind") is None:
                raise ValueError("已还清的批注须登记为结清")
            check_settlement(s, ref, documents[s["doc_id"]], targets, s["doc_id"] in docs_to_check, loans, facts["repayments"])
            if not set(s["settled_loan_ids"])<=history.keys()|loans.keys():
                raise ValueError("结清记录引用了不存在的借款")
            if s["doc_id"] in {by_ref[h["ref"]]["doc_id"] for h in history.values()} and not any(
                    k in history and by_ref[history[k]["ref"]]["doc_id"]==s["doc_id"] for k in s["settled_loan_ids"]):
                raise ValueError("同份历史借条的批注须关联该历史借款")
        if not docs_to_check<={s["doc_id"] for s in x["settlements"]}:
            raise ValueError("结清或背书文书未登记："+str(docs_to_check-{s["doc_id"] for s in x["settlements"]}))

    x = ask(complete,resource(AUDIT/"SKILL.md"),task,data,validate,repair=True)
    historical = {l["loan_id"] for l in x["historical_loans"]}
    facts["historical_loans"] = x["historical_loans"]
    facts["settlements"] = x["settlements"]
    facts["loans"] = [l for l in loans.values() if l["loan_id"] not in historical]
    for k in ("deliveries","repayments","allocations"):
        previous = [r for r in facts[k] if r.get("loan_id") in historical]
        if previous:
            facts["historical_"+k] = previous
            facts[k] = [r for r in facts[k] if r.get("loan_id") not in historical]
    for d in x["disputes"]:
        entry=deliveries[d["delivery_id"]]
        entry["denial_source"]=d
        if entry["status"]!="有凭证":
            entry["status"]="有争议"
    reasons = {d["loan_id"]:d["sources"] for d in x["differences"]}
    for settlement in facts["settlements"]:
        if settlement.get("settle_kind")=="换条":
            ref=by_ref[settlement["ref"]]
            source=dict(by=documents[ref["doc_id"]]["name"],ref=ref["ref_id"],quote=ref["quote"])
            sources=reasons.setdefault(settlement["successor_loan_id"],[])
            if not any(s["ref"]==source["ref"] for s in sources):
                sources.append(source)
    for l in facts["loans"]:
        sources=reasons.get(l["loan_id"],[])
        l["delta_sources"]=sources
        l["delta_reason"]="；".join(s["by"]+"："+s["quote"] for s in sources) or None
    linked = {a.get("delivery_id") for a in facts["allocations"]}
    for d in facts["deliveries"]:
        if d.get("loan_id") in loans and d["delivery_id"] not in linked:
            facts["allocations"].append({k:d[k] for k in ("delivery_id","loan_id","amount","ref")})
