"""以卷内单个字段为单位保留出处；原文摘录与事实认定分别存放。"""
from collections import defaultdict
from decimal import Decimal
import re


LABELS = {
    "付款方":"付款人", "付款人名称":"付款人", "付款人":"付款人", "转出方":"付款人",
    "收款方":"收款人", "收款人名称":"收款人", "收款人户名":"收款人", "收款人":"收款人", "转入方":"收款人",
    "交易金额":"金额", "转账金额":"金额", "金额":"金额",
    "交易日期":"交易时间", "交易时间":"交易时间", "转账时间":"交易时间",
    "附言":"附言", "转账说明":"附言", "用途":"用途",
    "付款账号":"付款账号", "收款账号":"收款账号", "账号":"账号",
}
LABEL = re.compile("("+"|".join(sorted(LABELS,key=len,reverse=True))+r")\s*[：:]")
SIGNATURE = re.compile(r"^(?:答辩人|具状人|反诉人|借款人|担保人|保证人|证人|举证人签章)[（(：:]")
LEDGER = re.compile(r"^\s*\d{4}[./年-]\d{1,2}[./月-]\d{1,2}日?(?:\s|\t).*(?:[+＋−-]\s*\d|入账|转入|支出|借方|贷方)")
QUALIFIED = re.compile(r"即便|即使|退一步(?:讲|说)|假[如设]|倘若|如果|据称|据说|听说|未(?:亲眼)?见(?:到|过)|没有(?:亲眼)?看到|不足以证明|无法证实")
CN_DIGITS = dict(zip("零壹贰叁肆伍陆柒捌玖",range(10)))
CN_UNITS = {"拾":10,"佰":100,"仟":1000,"万":10000,"萬":10000,"亿":100000000,"億":100000000}


def money_values(text):
    """只解析独立金额字段，不从流水号、日期或账户中取数。"""
    compact = re.sub(r"[\s,，]","",str(text))
    numbers = set()
    for match in re.finditer(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)(万|亿)?(?![\d.])",compact):
        magnitude = {"万":10000,"亿":100000000}.get(match[2],1)
        numbers.add(Decimal(match[1])*magnitude)
    for match in re.finditer(r"([零壹贰叁肆伍陆柒捌玖拾佰仟万萬亿億]+)[元圆](?:([零壹贰叁肆伍陆柒捌玖])角)?(?:零?([壹贰叁肆伍陆柒捌玖])分)?",compact):
        whole = block = group = digit = 0
        for c in match[1]:
            if c in CN_DIGITS:
                digit = CN_DIGITS[c]
            elif CN_UNITS[c] < 10000:
                group += (digit or 1)*CN_UNITS[c]
                digit = 0
            elif CN_UNITS[c] == 10000:
                block += (group+digit)*10000
                group = digit = 0
            else:
                whole += (block+group+digit)*100000000
                block = group = digit = 0
        numbers.add(Decimal(whole+block+group+digit)+Decimal(CN_DIGITS.get(match[2],0))/10+
                    Decimal(CN_DIGITS.get(match[3],0))/100)
    return numbers


def components(text):
    matches = list(LABEL.finditer(text))
    if not matches or text[:matches[0].start()].strip():
        return []
    out = []
    for i,m in enumerate(matches):
        end = matches[i+1].start() if i+1<len(matches) else len(text)
        quote = text[m.start():end].rstrip(" \t　；;")
        value = text[m.end():m.start()+len(quote)].strip()
        out.append((LABELS[m[1]],value,quote))
    return out


def source_fields(rows):
    """列出可从版面独立识别的事项。即使模型没有返回候选，这些位置仍有去向。"""
    items = []
    for row in rows:
        raw = row["quote"]
        parts = components(raw)
        label,tab,value=raw.partition("\t")
        if tab and re.sub(r"\s","",label) in {"案号","案由","原告","被告","卷宗类别","审理程序","立卷单位","归档编号"}:
            parts.append((re.sub(r"\s","",label),value.strip(),raw))
        if SIGNATURE.search(raw.strip()):
            kind="身份栏" if re.search(r"出生|住所|住址|身份证号|系.{0,8}之",raw) else "署名栏"
            parts.append((kind,raw,raw))
        if LEDGER.match(raw):
            parts.append(("流水记录",raw,raw))
        if re.search("已还清|本息结清|全部本息|两清|清偿完毕|结清证明",raw):
            parts.append(("结清相关原文",raw,raw))
        if QUALIFIED.search(raw):
            parts.append(("限定陈述",raw,raw))
        if re.match(r"^(证据名称|证据来源|证据形式|证明内容|提交时间|保管期限|受理民警|回执编号)[：:]",raw.strip()):
            parts.append(("文书栏原文",raw,raw))
        for kind,value,quote in parts:
            start = raw.index(quote)
            item = dict(field=kind,value=value,quote=quote,ref=row["ref_id"],document=row["document"],
                        anchor=row["anchor"],start=start,end=start+len(quote),why="原件字段逐字核对",origin="原文核对")
            if not value or raw.find(quote,start+1)>=0:
                item["review_reason"]="字段留空或字符位置重复"
            if kind=="金额" and len(money_values(value))!=1:
                item["review_reason"]="金额未能唯一解析或大小写金额不符"
            items.append(item)
    return items


def partition_fields(accepted, rows):
    explicit=source_fields(rows)
    by_ref=defaultdict(list)
    good,hold=[],[]
    sources={r["ref_id"]:r for r in rows}
    seen=set()
    def admit(item):
        key=(item["ref"],item["field"],item["quote"])
        if key not in seen:
            good.append(item)
            seen.add(key)
    def pending(item,reason):
        row=sources[item["ref"]]
        hold.append(dict(id=f"field-{item['ref']}-{len(hold)+1}",scope="field",candidate=item,reason=reason,
                         field=item["field"],ref=item["ref"],document=row["document"],
                         anchor=row["anchor"],original=row["quote"],possible_locations=[]))
    for item in explicit:
        by_ref[item["ref"]].append(item)
        if item.get("review_reason"):
            pending(item,item["review_reason"])
        else:
            admit(item)
    for item in accepted:
        raw=sources[item["ref"]]["quote"]
        value=str(item["value"]).strip()
        kind=LABELS.get(item["field"],item["field"])
        if kind=="原文记载" and item["value"] in ("@原文",raw) and item["quote"]==raw:
            admit(dict(item,value=raw,why="保留完整原段及陈述语境",origin="模型选段"))
            continue
        supported=False
        for source in by_ref[item["ref"]]:
            if source.get("review_reason") or source["field"]!=kind or item["quote"] not in source["quote"]:
                continue
            if value in (source["value"],source["quote"]):
                supported=True
            elif kind=="金额" and re.fullmatch(r"[¥￥]?\s*[\d ,，]+(?:\.\d+)?\s*[万亿]?元?",value):
                supported=money_values(value)==money_values(source["value"])
            if supported:
                break
        if not supported:
            pending(item,"字段值或标签缺少完整直接依据；请分项绑定原文并保留限定语")
    return good,hold,explicit


def receipt_bindings(facts,fields,pending=()):
    """同一份回单且只有一个连续交易区块时才合并；明细表的多笔交易保持分开。"""
    owners={r["ref_id"]:r["doc_id"] for r in facts["refs"]}
    names={d["doc_id"]:d["name"] for d in facts["documents"]}
    blocked={owners.get(item.get("ref")) for item in pending if item.get("field") in LABELS.values()}
    grouped=defaultdict(lambda:defaultdict(list))
    for f in fields:
        owner=owners.get(f["ref"])
        if owner and f.get("origin")=="原文核对" and f["field"] in set(LABELS.values()):
            grouped[owner][f["field"]].append({k:f[k] for k in ("ref","field","value","quote","anchor")})
    bindings={}
    for owner,parts in grouped.items():
        if owner in blocked or not re.search("回单|转账凭证|转账电子凭证|还款转账记录",names[owner]) or "明细" in names[owner]:
            continue
        if any(len(parts[k])!=1 for k in ("金额","交易时间")):
            continue
        if any(len(v)>1 for k,v in parts.items() if k!="账号"):
            continue
        order=[r["ref_id"] for r in facts["refs"] if r["doc_id"]==owner]
        positions=sorted({order.index(v["ref"]) for values in parts.values() for v in values})
        if positions[-1]-positions[0]+1!=len(positions):
            continue
        bindings[parts["金额"][0]["ref"]]=[v for values in parts.values() for v in values]
    return bindings
