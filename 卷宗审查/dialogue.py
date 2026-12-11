"""问答边界实验。原文位置、语义单元、模型阅读批次分别保留。"""
import re
from 第一层准确性评测.reading_core import plan_chunks
from .source_context import transaction_unit

QUESTION = r"(?:审判员问|审判长问|侦查员问|询问人|讯问人|问题?|提问|询问)"
ANSWER = r"(?:被[询讯]问人(?:答)?|(?:原告|被告|证人|[甲乙丙丁])答|回答|答复|答)"
Q = re.compile(r"^\s*" + QUESTION + r"\s*[:：]")
A = re.compile(r"^\s*" + ANSWER + r"\s*[:：]")
CHAT = re.compile(r"^\s*(?:\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?\s+)?\d{1,2}:\d{2}(?::\d{2})?\s+([^:：\s]{1,12})\s*[:：]")
NAMED = re.compile(r"^\s*((?:证人|原告|被告|法官|审判员)[\u4e00-\u9fff·]{2,6})[:：]")
DOC = re.compile(r"^(?:(?:民事|刑事)?(?:起诉状|答辩状|判决书)|送达回证|(?:庭审|询问|讯问)笔录|借条|证据[一二三四五六七八九十\d]+(?:[、：:].{1,25})?)$")
TOPIC = re.compile(r"^[一二三四五六七八九十]+、[^。！？；，,：:\n]{2,25}$")
CONT = re.compile(r"^\s*(?:[（(](?:接上页|续上页|接前页|续答)[）)]|答[（(]续[）)][:：])")
OPEN = {"“":"”", "‘":"’", "「":"」", "『":"』", '"':'"'}
TOKEN = re.compile(r"""[“”‘’「」『』"]|(?:^|(?<=[\n。！？!?；;]))[ \t　]*(?:""" + QUESTION + "|" + ANSWER + r")\s*[:：]")
SHORT = re.compile(r"(?:是的?|是这样|对的?|没错|同意|没有|不是|收到(?:了)?|记不清(?:了)?|不清楚|不知道|嗯)[。！.!]?$")
COMPOUND = re.compile(r"而且|并且|同时|以及|[，,、]\s*(?:且|还|也|又)|[？?].+[？?]")

def is_document(text):
    return bool(DOC.fullmatch("".join(text.split())))

def turns(text, quotes, classify):
    if is_document(text):
        quotes.clear()
    carried = bool(quotes)
    starts = [0]
    for mark in TOKEN.finditer(text):
        value = mark[0]
        if quotes and quotes[-1] == value:
            quotes.pop()
        elif value in OPEN:
            quotes.append(OPEN[value])
        elif not quotes and mark.start() and (Q.match(value) or A.match(value)):
            starts.append(mark.start())
    result = []
    for i, start in enumerate(starts):
        value = text[start:starts[i+1] if i+1 < len(starts) else len(text)]
        kind = classify(value)
        if value.strip() and carried and not i:
            kind = "陈述"
        elif A.match(value) or CONT.match(value):
            kind = "答"
        elif Q.match(value):
            kind = "问"
        elif CHAT.match(value) or NAMED.match(value):
            kind = "问" if value.rstrip().endswith(("？","?")) else "陈述"
        elif kind == "问" and not value.rstrip().endswith(("？","?")):
            kind = "陈述"
        result.append((value,kind))
    return result

def same_dialogue(body, span):
    """已标明的答复跨页时仍属原答复；换话题或文书后重新起组。"""
    prior = body[-1]
    if prior["kind"] == "答" and CONT.match(span["text"]):
        return True
    return (prior["kind"] == "问" and Q.match(prior["text"]) and
            (A.match(span["text"]) or Q.match(span["text"])))

def speaker(text):
    named = CHAT.match(text) or NAMED.match(text)
    return named[1] if named else None

def boundary_batches(units, limit):
    region = []
    last_speaker = None
    topic = answered = False
    for u in units:
        text = u.body[0].text if u.body else ""
        who = speaker(text)
        document_heading = is_document(text)
        file_changed = bool(region and region[-1].document != u.document)
        # “证据二”重置发言语境；单独的展品编号无需新开一次模型请求。
        exhibit_heading = document_heading and "".join(text.split()).startswith("证据")
        new_document = file_changed or (document_heading and not exhibit_heading)
        transaction = transaction_unit(u)
        explicit_question = Q.match(text)
        if file_changed or document_heading:
            last_speaker = None
            topic = answered = False
        heading = bool(TOPIC.fullmatch(text.strip()))
        score = 80 if answered and explicit_question else 0
        if not score:
            score = 40 * bool(who and last_speaker and who != last_speaker)
            score += 40 * bool(topic or heading)
        # 40 分保留独立的发言/事项锚点，允许同批阅读；80 分另起批次。
        if region and (new_document or transaction or score >= 80):
            yield from plan_chunks(region, limit)
            region = []
        region.append(u)
        if who:
            last_speaker = who
        topic = heading
        answered = any(s.kind == "答" for s in u.body)
    yield from plan_chunks(region, limit)

def check_reply(unit, row):
    """简短确认只在被引用的完整原问、原答可一一对应时接受。"""
    cited = {c["ref"]:c["quote"] for c in row["citations"]}
    qs = [s for s in unit.body if s.kind == "问"]
    for span in unit.body:
        label = A.match(span.text)
        if span.ref not in cited or not label or not SHORT.fullmatch(span.text[label.end():].strip()):
            continue
        if len(qs) != 1 or COMPOUND.search(qs[0].text):
            raise ValueError("短答对应的命题不唯一，须核对完整问答")
        if cited.get(qs[0].ref) != qs[0].text:
            raise ValueError("短答须同时引用完整原问")
