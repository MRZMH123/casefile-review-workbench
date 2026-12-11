"""按具体待证命题校验证据引用。供串行执行、历史结果展示和本地演示使用。"""
import re

VERDICTS = {"已获充分支撑", "支撑不足", "因证据能力问题不予采信"}
ISSUES = {"证据冲突", "证据缺口", "证明力薄弱", "无"}

def strings(value, allowed):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(x for x in value if isinstance(x, str) and x in allowed))

def phrase(value):
    return value.strip() if isinstance(value, str) else ""

def conflict_pair(pair, basis, against, evidence):
    if not isinstance(pair, dict):
        return False
    left, right = pair.get("left"), pair.get("right")
    if left not in basis or right not in against or left == right:
        return False
    a, b = evidence[left], evidence[right]
    if a["quote"].strip() == b["quote"].strip():
        return False
    return all(phrase(pair.get(k)) for k in ("subject", "event", "aspect", "difference"))

def formal_decision(decision, evidence, refs):
    if not isinstance(decision, dict) or decision.get("evidence") not in refs:
        return False
    row = evidence[decision["evidence"]]
    clause, authority, target = (phrase(decision.get(k)) for k in ("clause", "authority", "target"))
    if not all((clause, authority, target)) or clause not in row["quote"] or target not in clause:
        return False
    if authority not in clause or not re.search(r"法院|法庭|检察院|检察机关|审判庭|侦查机关|公安局", authority):
        return False
    quote = row["quote"]
    start = quote.index(clause)
    lead = re.split(r"[。！？；]", quote[:start])[-1]
    if re.search(r"应当|申请|请求|建议|辩称|主张|不予排除|不应排除|不予支持|不予准许|不排除|未予排除|驳回|撤销|是否|拟排除|没有决定|未决定",lead+clause):
        return False
    return bool(re.search(r"(?:决定|裁定|依法|予以|应予|予以依法)排除|不予采信|决定.{1,24}排除", clause))

def technical(node, scope, refs, reason):
    return dict(node=node, scope=scope, proposition=scope, basis=[], against=[], trigger=list(refs),
                reason=reason, issue="判断待复核", verdict="技术未判定", quality="", action="核对所列原文和待证事实后重试或人工复核。", acceptance="取得针对本命题并有出处的判断。")

def validate_finding(f, node, allowed, legacy=False):
    if not isinstance(f, dict) or f.get("node") != node:
        return None
    scope = phrase(f.get("scope"))
    prop = phrase(f.get("proposition")) or scope
    basis, against, trigger = (strings(f.get(k), allowed) for k in ("basis","against","trigger"))
    refs = list(dict.fromkeys(basis + against + trigger))
    if not refs:
        return None
    def unresolved(reason):
        return technical(node, prop or "已映射材料", refs, reason)
    for field in ("basis", "against", "trigger"):
        ids = f.get(field, [])
        if not isinstance(ids,list) or any(not isinstance(e,str) or e not in allowed for e in ids):
            return unresolved("该命题含未定位的证据编号，须回查本节点原文。")
    if f.get("verdict") == "技术未判定":
        return unresolved(phrase(f.get("reason")) or "本次比对未完成。")
    if legacy and "模型未返回" in phrase(f.get("reason")):
        return unresolved("旧结果仅记录模型漏答，需要重新比对原文。")
    if not prop or not phrase(f.get("reason")) or phrase(f.get("verdict")) not in VERDICTS or phrase(f.get("issue")) not in ISSUES:
        return unresolved("比对结果缺少明确的命题、理由或有效判断类型。")
    if legacy:
        background = [e for e in basis if allowed[e].get("direction") == "背景"]
        trigger = list(dict.fromkeys(trigger + background))
        basis = [e for e in basis if e not in background]
    if set(basis) & set(against):
        return unresolved("同一摘录同时列为同一命题的正反依据，需要区分具体陈述。")
    if f["verdict"] == "因证据能力问题不予采信" and not formal_decision(f.get("decision"), allowed, refs):
        return unresolved("缺少可定位的正式决定、决定主体或被处理材料，尚不能列作已排除。")
    if f["verdict"] == "已获充分支撑" and not basis:
        return unresolved("该命题缺少可定位的支持依据，已有线索保留供核对。")
    pair = f.get("conflict")
    if isinstance(pair,dict):
        pair = {k:v for k,v in pair.items() if k in ("left","right","subject","event","aspect","difference")}
        for key in ("left","right"):
            values = pair.get(key)
            if isinstance(values,list):
                eligible = basis if key=="left" else against
                ids = strings(values,eligible)
                if ids and len(ids)==len(values):
                    pair[key+"_refs"] = ids
                    pair[key] = ids[0]
    if f["issue"] == "证据冲突" and not conflict_pair(pair, basis, against, allowed):
        return dict(unresolved("冲突双方或比较口径尚待核对，点开查看候选材料。"),
                    basis=basis, against=against, trigger=[e for e in trigger if e not in basis + against])
    result = {k:phrase(f.get(k)) for k in ("scope","reason","quality","action","acceptance","verdict","issue")}
    result.update(node=node,proposition=prop,basis=basis,against=against,trigger=[e for e in trigger if e not in basis+against])
    if result["issue"] == "证据冲突":
        result["conflict"] = {k:phrase(pair.get(k)) for k in ("left","right","subject","event","aspect","difference")}
        for key in ("left","right"):
            result["conflict"][key+"_refs"] = pair.get(key+"_refs",[pair[key]])
    if result["verdict"] == "因证据能力问题不予采信":
        result["decision"] = {k:phrase(f["decision"].get(k)) for k in ("clause","authority","target","evidence")}
    return result

