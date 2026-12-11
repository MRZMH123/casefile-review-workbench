"""第二层的文书与交易边界。位置始终使用导入器给出的原始 ref。"""
import re
from pathlib import Path
from dataclasses import replace

from 第一层准确性评测.reading_core import Span


ROLE = re.compile(r"^\s*(原告|被告|答辩人|被答辩人|受送达人)(?:[（(](原告|被告)[）)])?\s*[:：]\s*([\u4e00-\u9fff·]{2,8})(?=[，,；;。\s]|$)")
DOCS = {"起诉状": "原告", "民事起诉状": "原告", "答辩状": "答辩人", "民事答辩状": "答辩人", "送达回证": ""}
BOUNDARY = re.compile(r"^(?:此致|附件?[:：]|证据(?:[一二三四五六七八九十\d]+|名称[:：])|卷内文件目录)|^.{0,24}(?:笔录|清单|通知书|判决书|裁定书|起诉状|答辩状|回证|借条|协议书|电子回单|交易明细|合同|决定书|证明书)$")
ROLE_WORD = re.compile(r"被答辩人|答辩人|受送达人|原告|被告")
TRANSFER = re.compile(r"^\s*\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?\s+\d{1,2}:\d{2}(?::\d{2})?\s+(?:转入|转出|汇入|汇出)\s+[+\-−]?\s*[\d,.]+")
BANK_FIELD = re.compile(r"^\s*(付款人(?:名称|户名)?|收款人(?:名称|户名)?|交易金额|交易时间|附\s*言|回单编号)\s*[:：]")
RECEIPT_FIELDS = {"付款人", "收款人", "交易金额", "交易时间"}
RECEIPT_TITLE = re.compile(
    r"(?:[\u4e00-\u9fff]{0,24}(?:银行|信用社)(?:股份有限公司)?(?:[\u4e00-\u9fff]{1,12}[支分]行)?)?"
    r"(?:(?:国内|境内|跨行|行内|网上|手机|柜面|转账|汇款|业务|交易))*电子回单"
)


def receipt_title(text):
    value = "".join(text.split())
    return not value.startswith(("证据", "附件", "材料", "说明", "附有", "详见")) and bool(RECEIPT_TITLE.fullmatch(value))


def bank_field(text):
    field = BANK_FIELD.match(text)
    return re.sub(r"\s|名称|户名", "", field[1]) if field else None


def transaction_unit(unit):
    """只有带时间、方向和金额的流水正文，或有四个结构化字段的回单才触发分批。"""
    if not unit.body:
        return False
    first = unit.body[0].text
    if TRANSFER.match(first):
        return True
    if not (receipt_title(first) or bank_field(first) == "付款人"):
        return False
    return RECEIPT_FIELDS.issubset(bank_field(s.text) for s in unit.body)


def single(unit):
    return unit.body[0].text if len(unit.body) == 1 and not unit.context else ""


def with_identities(units):
    """身份仅在识别出的文书范围内有效。只发送角色与姓名的原文前缀。"""
    title = "".join(Path(units[0].document).stem.split()) if units else ""
    active = title if title in DOCS else ""
    headers = []
    for unit in units:
        line = single(unit)
        compact = "".join(line.split())
        if compact in DOCS or BOUNDARY.search(compact) or (len(unit.body) == 1 and not unit.body[0].text.strip()):
            active = compact if compact in DOCS else ""
            headers = []
        match = ROLE.match(line) if active else None
        if match:
            kind = "文书署名身份" if match[1] == DOCS[active] else "文书身份"
            headers.append(Span(unit.body[0].ref, kind, match[0]))
        elif active and headers and not unit.context:
            unit = replace(unit, context=tuple(headers))
        yield unit


def bank_units(units):
    """只组合相邻、有明确字段的交易。新付款人、重复字段或第二个交易行另起单元。"""
    i = 0
    while i < len(units):
        unit = units[i]
        line = single(unit)
        if re.match(r"^\s*(?:账[号户]|银行账号)\s*[:：]", line) and re.search(r"户名\s*[:：]", line):
            yield unit
            i += 1
            while i < len(units) and TRANSFER.match(single(units[i])):
                tx = units[i]
                i += 1
                body = tx.body
                if i < len(units) and re.match(r"^\s*附\s*言\s*[:：]", single(units[i])):
                    body += units[i].body
                    i += 1
                yield replace(tx, context=(Span(unit.body[0].ref, "账户表头", line),), body=body)
            continue
        title = receipt_title(line)
        start = i + int(title)
        labels, group = set(), []
        for pos in range(start, min(len(units), start + 6)):
            tag = bank_field(single(units[pos]))
            if not tag:
                break
            if tag in labels or (not group and tag != "付款人"):
                break
            labels.add(tag)
            group.extend(units[pos].body)
        if RECEIPT_FIELDS <= labels:
            yield replace(unit, body=(unit.body if title else ()) + tuple(group))
            i = start + len(group)
        else:
            yield unit
            i += 1


def occurrences(text, needle):
    pos = text.find(needle)
    while pos >= 0:
        yield pos
        pos = text.find(needle, pos + 1)


def align_mention(mention, sources):
    if not isinstance(mention, dict):
        return mention
    ref, word, basis = (mention.get(k) for k in ("ref", "text", "basis"))
    start, end = mention.get("start"), mention.get("end")
    if not (isinstance(ref, str) and ref in sources and isinstance(word, str) and word.strip()
            and type(start) is int and type(end) is int):
        return mention
    text = sources[ref]
    if not isinstance(basis, str) or not basis.strip() or word not in basis or basis not in text:
        raise ValueError("词义依据没有覆盖该处提及")
    offsets = list(occurrences(basis, word))
    role_positions = None
    if ROLE_WORD.fullmatch(word):
        role_positions = {m.start() for m in ROLE_WORD.finditer(text) if m[0] == word}
    positions = set()
    for pos in occurrences(text, basis):
        for offset in offsets:
            if role_positions is None or pos + offset in role_positions:
                positions.add(pos + offset)
    if start in positions and end == start + len(word):
        return mention
    if len(positions) != 1:
        raise ValueError("提及字符位置无法由词面和依据唯一确定")
    pos = next(iter(positions))
    return dict(mention, start=pos, end=pos + len(word))


def contextual_record(unit, row):
    """仅补能核验的身份/回单出处与位置，不改写模型给的姓名、动作或金额。"""
    citations = list(row["citations"])
    refs = {c["ref"] for c in citations}
    body = [c["quote"] for c in citations if any(s.ref == c["ref"] for s in unit.body)]
    headers = [(s, ROLE.match(s.text)) for s in unit.context if s.kind in ("文书身份", "文书署名身份")]
    for field in ("speaker", "actor", "target"):
        value = row.get(field)
        if not isinstance(value, str) or not value or any(value in quote for quote in body):
            continue
        matching = [(s,m) for s,m in headers if m and m[3] == value]
        if not matching:
            continue
        allowed = []
        for s,m in matching:
            roles = {r for r in (m[1], m[2]) if r}
            ambiguous = any(other and other[3] != value and roles.intersection((other[1],other[2]))
                            for _,other in headers)
            # “被答辩人”不能用作“答辩人”的身份依据。
            terms = {t for quote in body for t in ROLE_WORD.findall(quote)}
            if not ambiguous and (terms & roles or (field == "speaker" and s.kind == "文书署名身份")):
                allowed.append(s)
        if len(allowed) != 1:
            raise ValueError("身份栏无法唯一对应本条陈述的角色：" + field)
        header = allowed[0]
        if header.ref not in refs:
            citations.append({"ref": header.ref, "quote": header.text})
            refs.add(header.ref)
    # 同张回单的转账动作可由标题和已经引用的两端、金额共同定位。
    first = unit.body[0] if unit.body else None
    tags = {m[1][:3] for quote in body if (m := BANK_FIELD.match(quote))}
    if (first and first.ref not in refs and receipt_title(first.text)
            and row.get("action") in ("转账", "汇款") and row["action"] in first.text
            and {"付款人", "收款人", "交易金"} <= tags):
        citations.append({"ref": first.ref, "quote": first.text})
    sources = {s.ref: s.text for s in unit.context + unit.body if s.ref in {c["ref"] for c in citations}}
    result = dict(row, citations=citations)
    if isinstance(row.get("mentions"), list):
        result["mentions"] = [align_mention(m, sources) for m in row["mentions"]]
    return result
