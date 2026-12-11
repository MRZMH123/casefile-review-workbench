"""第二层执行已核验计划：从材料块摘录数据、回查原文并生成人物和事件概览。

输入是已经脱敏、带页段锚点的原文。PDF/OCR 在此入口之前完成。
运行时用固定返回值模拟赛方 API，展示流程与断言；模型效果需要另用真实接口评测。
"""
from dataclasses import dataclass
import re
from typing import NamedTuple, Tuple


@dataclass(frozen=True)
class Span:
    ref: str   # 由本机解析器分配的“材料 / 卷页 / 页内段号”，模型只能引用。
    kind: str  # 如“身份”“问”“答”“陈述”“记录”。
    text: str


@dataclass(frozen=True)
class SourceUnit:
    case: str
    document: str
    context: Tuple[Span, ...]  # 只携带必要上下文，例如笔录首页的被询问人。
    body: Tuple[Span, ...]     # 一个完整问答或一行流水；跨页问答仍属于同一单元。


class MentionId(NamedTuple):
    """本机分配的提及键。位置是原文段内的 Python 字符索引，左闭右开。"""
    case: str
    document: str
    ref: str
    start: int
    end: int


@dataclass(frozen=True)
class ConfirmedIdentity:
    """来自人工复核的分组，本地调用方提供。模型的返回格式没有这个入口。"""
    entity_id: str
    members: Tuple[MentionId, ...]
    document: str  # 人工确定同一身份所引用的本案材料、页段和原句。
    ref: str
    quote: str


MENTION_KINDS = {"人员", "组织", "物品", "其他", "待定"}
EVENT_FIELDS = ("speaker", "actor", "action", "time_text", "place_text", "target", "amount_text")


def field_in_quote(field, value, quote):
    """复用同一字面校验来接受字段和关联原页。quote 是逐字引文，value 是候选值。"""
    if field == "action":
        # 尝试每一次出现，避免把“没有驾车”中的“驾车”作为肯定行为。
        # 只检查紧邻的直接否定。更复杂的转述、作用范围仍保留原句供复核。
        negation = re.compile(r"(?:没有|并非|不曾|未曾|并未|并不|从未|没|未|不)\s*$")
        return any(not negation.search(quote[:match.start()])
                   for match in re.finditer(re.escape(value), quote))
    if field == "amount_text":
        # 避免把 1800 元末尾三位当成 800 元，或把 1.80 / 1,800 中的一部分当成独立金额。
        number_chars = "零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟萬億点"
        for match in re.finditer(re.escape(value), quote):
            left, right = quote[:match.start()], quote[match.end():]
            if value[0].isdigit() or value[0] in number_chars:
                if left and (left[-1].isdigit() or left[-1] in number_chars + "-－−"
                             or re.search(r"\d[.,，．]$", left)):
                    continue
            if value[-1].isdigit() or value[-1] in number_chars:
                if right and (right[0].isdigit() or right[0] in number_chars
                              or re.match(r"[.,，．]\d", right)):
                    continue
            return True
        return False
    return value in quote


def validate_mention(unit, candidate, anchors, cited):
    """绑定一次具体出现。原文中有两个“苹果”时，禁止用 find('苹果') 代替偏移。"""
    fields = {"ref", "start", "end", "text", "kind", "role", "basis"}
    if not isinstance(candidate, dict) or set(candidate) != fields:
        raise ValueError("提及字段与抽取约定不符")
    ref, start, end = candidate["ref"], candidate["start"], candidate["end"]
    if not isinstance(ref, str) or ref not in cited:
        raise ValueError("提及超出这条事件已核对的页段")
    source, surface = anchors[ref].text, candidate["text"]
    # 切片必须与未改写的页段完全一致。绝不把错位词自动移到第一个同名词。
    if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source)
            or not isinstance(surface, str) or not surface.strip() or source[start:end] != surface):
        raise ValueError("提及字符位置与词面不符")
    if not isinstance(candidate["kind"], str) or candidate["kind"] not in MENTION_KINDS:
        raise ValueError("未知的候选类别")
    if not isinstance(candidate["role"], str) or not candidate["role"].strip():
        raise ValueError("缺少句中角色，可填写待定")
    basis = candidate["basis"]  # 验证支持该词义的上下文也确实覆盖“这一次”出现。
    if not isinstance(basis, str) or not basis.strip():
        raise ValueError("提及缺少上下文依据")
    def covers(excerpt):
        # 引文起点须落在 [end - len(excerpt), start]，完整覆盖该次提及。
        return source.find(excerpt, max(0, end - len(excerpt)), start + len(excerpt)) >= 0

    if not any(covers(quote) for quote in cited[ref]):
        raise ValueError("提及不在本条事件引用的原句内")
    if not covers(basis):
        raise ValueError("词义依据没有覆盖该处提及")
    key = MentionId(unit.case, unit.document, ref, start, end)
    return dict(candidate, id=key)


def plan_chunks(units, limit):
    """把相邻、同材料、同上下文的单元装入一个小块；每个原文单元都经过这里。"""
    pending, size = [], 0
    for unit in units:
        # 一页 OCR 失败时单独保留其状态，同份材料的可读正文仍正常处理。
        if not unit.body or any(not s.text.strip() for s in unit.context + unit.body):
            if pending:
                yield tuple(pending)
                pending, size = [], 0
            yield (unit,)
            continue
        body_size = sum(len(s.text) for s in unit.body)
        if pending and ((unit.document, unit.context) != (pending[0].document, pending[0].context)
                        or size + body_size > limit):
            yield tuple(pending)
            pending, size = [], 0
        if not pending:
            size = sum(len(s.text) for s in unit.context)
        pending.append(unit)
        size += body_size
    if pending:
        yield tuple(pending)


def validate(chunk, records):
    """检查格式、出处和字段字面依据。语义正确率仍需用人工标注检验。"""
    fields = {"speaker", "actor", "action", "time_text", "citations"}
    if not isinstance(records, list):
        raise ValueError("应返回记录列表")
    anchors = {s.ref: s for s in chunk[0].context}
    primary_refs = set()
    for unit in chunk:
        anchors.update((s.ref, s) for s in unit.body)
        primary_refs.update(s.ref for s in unit.body)
    validated = []
    for row in records:
        # 早期记录只有事件字段，仍可阅读；没有提及位置就不凭姓名生成身份。
        optional = {"mentions", "place_text", "target", "amount_text"}
        if not isinstance(row, dict) or not fields <= set(row) <= fields | optional:
            raise ValueError("字段与抽取约定不符")
        if not isinstance(row["citations"], list) or not row["citations"]:
            raise ValueError("缺少引用")
        cited = {}
        excerpts = []
        statements = []  # 陈述类原句集合，和提供背景的身份、问句分开。
        for item in row["citations"]:
            if not isinstance(item, dict) or set(item) != {"ref", "quote"}:
                raise ValueError("引用必须包含 ref 和 quote")
            ref, quote = item["ref"], item["quote"]
            if not isinstance(ref, str) or ref not in anchors:
                raise ValueError("引用超出本次发送的材料块")
            if not isinstance(quote, str) or not quote.strip() or quote not in anchors[ref].text:
                raise ValueError("原文片段无法逐字定位")
            cited.setdefault(ref, []).append(quote)
            excerpts.append(quote)
            if ref in primary_refs and anchors[ref].kind in {"答", "陈述", "记录"}:
                # 输入已切成完整答复或交易行；拒绝把“没有驾车”截成“驾车”。
                if quote != anchors[ref].text:
                    raise ValueError("须引用完整的原文答复、陈述或交易行")
                statements.append({"ref": ref, "quote": quote})
        # 问句能提供时间，首页能给出身份；二者都不能单独证明发生过某行为。
        if not statements:
            raise ValueError("缺少答复、陈述或记录的原文")
        # 单条摘录属于一个语义单元，禁止拼接同一块里两组无关的问答。
        if not any(cited.keys() <= {s.ref for s in unit.context + unit.body} for unit in chunk):
            raise ValueError("同一条摘录引用了多个独立单元")
        for key in EVENT_FIELDS:
            value = row.get(key)  # 早期抽取可缺地点、对象和金额，新请求会由 Schema 要求显式 null。
            # 问句可以补充时间背景，但不能把询问人说出的金额挂成答复人确认的金额。
            sources = [s["quote"] for s in statements] if key in ("action", "amount_text") else excerpts
            if value is not None and (not isinstance(value, str) or not value.strip()
                                      or not any(field_in_quote(key, value, quote) for quote in sources)):
                raise ValueError("字段缺少字面依据：" + key)
        # 展示句由本机从已验证的完整原句生成，否定、推测、转述的原貌得以保留。
        mentions = row.get("mentions", [])
        if not isinstance(mentions, list):
            raise ValueError("mentions 必须是列表")
        checked = [validate_mention(chunk[0], m, anchors, cited) for m in mentions]
        values = {key: row.get(key) for key in EVENT_FIELDS}
        validated.append(dict(values, citations=row["citations"], display_quotes=statements,
                              document=chunk[0].document, case=chunk[0].case, mentions=checked))
    return validated


def build_mention_index(events, confirmed_groups=(), source_text=None):
    """一次位置可以有多个候选解读。全文检索用词面，身份关联用有出处的人工决定。"""
    positions, term_index = {}, {}
    for event in events:
        for m in event.get("mentions", []):
            key = m["id"]
            if key not in positions:
                positions[key] = {"id": key, "text": m["text"], "readings": [], "entity_id": None}
                term_index.setdefault(m["text"], []).append(key)
            reading = {field: m[field] for field in ("kind", "role", "basis")}
            if reading not in positions[key]["readings"]:
                positions[key]["readings"].append(reading)
    for entry in positions.values():
        kinds = {r["kind"] for r in entry["readings"]}
        entry["kind"] = next(iter(kinds)) if len(kinds) == 1 else "待定"
        entry["status"] = "词义待核" if entry["kind"] == "待定" else "独立提及"
    for keys in term_index.values():
        people = [positions[key] for key in keys if positions[key]["kind"] == "人员"]
        if len(people) > 1:
            for entry in people:
                entry["status"] = "同名待核"

    # 当前示例只允许复核人员身份。原文位置、同名、同类别本身都不会触发归并。
    # source_text 由本机从本案全部输入页段构建，裁剪后的模型输出不能补写它。
    entities = {}
    for group in confirmed_groups:
        members = tuple(dict.fromkeys(group.members))
        if not group.entity_id.strip() or group.entity_id in entities or len(members) < 2:
            raise ValueError("人工身份分组需要唯一编号和至少两处不同提及")
        if any(key not in positions or positions[key]["kind"] != "人员" for key in members):
            raise ValueError("人工身份分组只接收本案中类别明确的人员提及")
        cases = {key.case for key in members}
        if len(cases) != 1 or any(positions[key]["entity_id"] is not None for key in members):
            raise ValueError("人员身份分组冲突")
        evidence = (source_text or {}).get((members[0].case, group.document, group.ref), "")
        if not group.quote.strip() or group.quote not in evidence:
            raise ValueError("人工身份分组的依据无法在本案原文定位")
        entities[group.entity_id] = {"members": members, "document": group.document,
                                     "ref": group.ref, "quote": group.quote}
        for key in members:
            positions[key].update(entity_id=group.entity_id, status="人工已关联")
    # 提及键放在值中，方便直接编码为 JSON；同一个词面可以查到多个位置。
    return {"mentions": list(positions.values()), "term_index": term_index, "entities": entities}


def build_overview(events, confirmed_groups=(), source_text=None):
    """合并同一条摘录的重复返回。两个人对同一日期的不同陈述要分别保留。"""
    events = list(events)  # 后续还要按提及建立位置索引，也支持一次性迭代器输入。
    people, dates, statements, seen = {}, {}, [], set()
    summaries, evidence = [], {}
    for e in events:
        refs = tuple(sorted((c["ref"], c["quote"]) for c in e["citations"]))
        key = (e.get("case"), e.get("document"), refs, tuple(e.get(field) for field in EVENT_FIELDS))
        if key in seen:
            continue
        seen.add(key)
        index = len(statements)
        statements.append(e)  # 展示层可按 citations 点击原页，保留说话人和原句。
        values = {field: e.get(field) for field in EVENT_FIELDS}
        # 简述沿用完整原句，跨页的“我”、时间和地点保留在同一条记录的结构化字段中。
        # 接口拿到的是同一组字段和来源，因此证据摘录与概览可一起复核。
        stated = " ".join(span["quote"] for span in e["display_quotes"])
        summaries.append(dict(values, text=stated, event_index=index,
                              document=e.get("document"), citations=e["citations"]))
        for citation in e["citations"]:
            source_id = (e.get("case"), e.get("document"), citation["ref"])
            item = evidence.setdefault(source_id, {"case": source_id[0], "document": source_id[1],
                                                   "ref": source_id[2], "excerpts": [], "event_indices": [],
                                                   "extracted_fields": {}})
            if citation["quote"] not in item["excerpts"]:
                item["excerpts"].append(citation["quote"])
            if index not in item["event_indices"]:
                item["event_indices"].append(index)
            # 仅在当前引文内出现的字段才挂到此页段；跨页借用的身份、时间回到各自出处。
            for field, value in values.items():
                if value is not None and field_in_quote(field, value, citation["quote"]):
                    candidates = item["extracted_fields"].setdefault(field, [])
                    if value not in candidates:
                        candidates.append(value)
        for name in sorted({e["speaker"], e["actor"]} - {None}):
            people.setdefault(name, []).append(index)
        if e["time_text"]:
            # 原文日期相同只建立检索索引。仅凭日期相同不能认定指向同一事件。
            dates.setdefault(e["time_text"], []).append(index)
    # people 是旧版的“姓名 → 陈述序号”检索表，不是实体表。所有事件的候选
    # 提及都传给新索引，即使同一事件被重复返回，也保留不同的词义候选供核对。
    return {"people": people, "dates": dates, "statements": statements,
            "event_summaries": summaries, "evidence": list(evidence.values()),
            **build_mention_index(events, confirmed_groups, source_text)}


def review_case(units, extract, limit=240, confirmed_groups=()):
    """extract 是可替换的调用函数。上限按原文字符演示，接赛方时用其 token 预算。"""
    units = list(units)
    if len({unit.case for unit in units}) > 1:
        raise ValueError("一次只能处理同一案件")
    # 同一材料可以反复携带身份证明页，但同一锚点必须始终指向相同原文。
    source_text = {}
    for unit in units:
        for span in unit.context + unit.body:
            key = (unit.case, unit.document, span.ref)
            if source_text.setdefault(key, span.text) != span.text:
                raise ValueError("同一材料锚点对应多份原文")
    accepted, log = [], []
    for chunk in plan_chunks(units, limit):
        spans = chunk[0].context + tuple(s for unit in chunk for s in unit.body)
        block = {"document": chunk[0].document, "refs": [s.ref for unit in chunk for s in unit.body],
                 "errors": [], "attempts": 0}
        log.append(block)
        if any(not s.text.strip() for s in spans) or not block["refs"]:
            block["status"] = "原文待核"
            continue
        # 完整单元本身若超限，应回到材料重新分段，避免暗中截断答复或截去表头。
        if sum(len(s.text) for s in spans) > limit:
            block["status"] = "超限待分段"
            continue
        for attempt in (1, 2):  # 一次正常调用，至多一次局部重试。成功块不会重跑。
            block["attempts"] = attempt
            try:
                records = extract(chunk)
                events = validate(chunk, records)
            except (ValueError, TimeoutError) as error:
                block["errors"].append(str(error))
                block["status"] = "待核"
                continue
            accepted.extend(events)  # 整块校验成功才采纳，避免半个失败响应进入摘要。
            block["status"] = "完成"
            break
    return build_overview(accepted, confirmed_groups, source_text), log


def demo_disambiguation():
    """用固定模型响应测试机制，类别和角色是候选解释，核对出处不能证明释义正确。"""
    apple = Span("第1页/段1", "记录", "苹果工程师在吃苹果")
    first = Span("第2页/段1", "记录", "甲公司经办人李明提交了借据。")
    second = Span("第3页/段1", "记录", "乙公司经办人李明核对了回执。")
    note = Span("第4页/段1", "记录", "甲公司补记：到场的李明就是第2页提交借据的经办人。")
    unknown = Span("第5页/段1", "记录", "清单记载“春山”，所指未说明。")
    spans = (apple, first, second, note, unknown)
    units = [SourceUnit("消歧演示案", doc, (), (s,)) for doc, s in
             zip(("例句", "甲公司材料", "乙公司材料", "甲公司补记", "清单"), spans)]

    def candidate(span, start, text, kind, role, basis):
        return {"ref": span.ref, "start": start, "end": start + len(text), "text": text,
                "kind": kind, "role": role, "basis": basis}

    model = {
        apple.ref: [candidate(apple, 0, "苹果", "组织", "可能修饰工程师的组织名", "苹果工程师"),
                    candidate(apple, 7, "苹果", "物品", "吃的对象", "吃苹果")],
        first.ref: [candidate(first, first.text.index("李明"), "李明", "人员", "提交人", first.text)],
        second.ref: [candidate(second, second.text.index("李明"), "李明", "人员", "核对人", second.text)],
        note.ref: [candidate(note, note.text.index("李明"), "李明", "人员", "到场人", note.text)],
        unknown.ref: [candidate(unknown, unknown.text.index("春山"), "春山", "待定", "待定", unknown.text)],
    }

    def mock(chunk):
        span = chunk[0].body[0]
        return [{"speaker": None, "actor": None, "action": None, "time_text": None,
                 "citations": [{"ref": span.ref, "quote": span.text}], "mentions": model[span.ref]}]

    overview, _ = review_case(units, mock)  # 测试经过和真实适配器相同的调用入口。
    by_id = {entry["id"]: entry for entry in overview["mentions"]}
    apples = overview["term_index"]["苹果"]
    assert [(k.start, k.end, by_id[k]["kind"]) for k in apples] == [(0, 2, "组织"), (7, 9, "物品")]
    names = overview["term_index"]["李明"]
    assert len(names) == 3 and all(by_id[k]["status"] == "同名待核" for k in names)
    assert overview["entities"] == {} and by_id[overview["term_index"]["春山"][0]]["status"] == "词义待核"

    # 法官从补记中选原句，明确链接甲公司的两处提及。乙公司材料的同名人保持独立。
    confirmed = ConfirmedIdentity("复核人员-1", (names[0], names[2]), "甲公司补记", note.ref, note.text)
    reviewed, _ = review_case(units, mock, confirmed_groups=[confirmed])
    assert reviewed["entities"]["复核人员-1"]["members"] == (names[0], names[2])
    assert next(m for m in reviewed["mentions"] if m["id"] == names[1])["entity_id"] is None

    # 格式正确却指错一个字符、借前一个“苹果”的依据解释后一个，都应被拦截。
    for changes in ({"start": 6, "end": 8}, {"basis": "苹果工程师"}):
        bad = dict(model[apple.ref][1], **changes)
        def bad_mock(chunk):
            return [dict(mock(chunk)[0], mentions=[bad])]
        rejected, log = review_case([units[0]], bad_mock)
        assert not rejected["mentions"] and log[0]["status"] == "待核" and log[0]["attempts"] == 2

    # 即使重复返回同一事件，若同一位置有两个候选类别，也应保留二者供复核。
    disagreeing = dict(model[first.ref][0], kind="其他")
    def conflicting_mock(chunk):
        rows = mock(chunk)
        if chunk[0].body[0] == first:
            rows.append(dict(rows[0], mentions=[disagreeing]))
        return rows
    disputed, _ = review_case(units, conflicting_mock)
    disputed_name = next(m for m in disputed["mentions"] if m["id"] == names[0])
    assert disputed_name["status"] == "词义待核" and len(disputed_name["readings"]) == 2
    other_case = names[0]._replace(case="另一案")
    bad_source = ConfirmedIdentity("复核人员-2", tuple(names[:2]), "乙公司材料", note.ref, note.text)
    wrong_case = ConfirmedIdentity("复核人员-3", (other_case, names[1]), "甲公司补记", note.ref, note.text)
    for extract, groups in ((conflicting_mock, [confirmed]), (mock, [bad_source]), (mock, [wrong_case])):
        try:
            review_case(units, extract, confirmed_groups=groups)
        except ValueError:
            continue
        raise AssertionError("应拒绝无有效依据的人工身份分组")
    print("苹果两处：", [(k.start, k.end, by_id[k]["kind"]) for k in apples])
    print("李明检索：3 处来源；人工据补记关联甲公司的 2 处，乙公司记录保持独立。")


def demo():
    # 第 1 页声明“我”是谁；第 38 页只有问题，实际陈述出现在第 39 页。
    identity = Span("A/1/1", "身份", "被询问人：乙")
    question = Span("A/38/1", "问", "问：5月6日晚由谁驾车？")
    answer = Span("A/39/1", "答", "答：当晚由我驾车。")
    other = Span("B/812/1", "陈述", "甲称：5月6日晚由丙驾车。")
    units = [SourceUnit("演示案", "A", (identity,), (question, answer)),
             SourceUnit("演示案", "B", (), (other,))]

    def example(speaker, actor, sources):
        return {"speaker": speaker, "actor": actor, "action": "驾车", "time_text": "5月6日晚",
                "citations": [{"ref": s.ref, "quote": s.text} for s in sources]}

    calls = {"A": 0, "B": 0}

    def mock_api(chunk):
        doc = chunk[0].document
        calls[doc] += 1
        if doc == "A" and calls[doc] == 1:
            return [example("甲", "丙", [other])]  # 真实原句却属于另一块，应被拦下。
        if doc == "A":
            row = example("乙", "乙", [identity, question, answer])
            return [row, row]  # 模拟同一摘录被返回两次。
        return [example("甲", "丙", [other])]

    overview, log = review_case(units, mock_api)
    assert calls == {"A": 2, "B": 1} and log[0]["errors"] == ["引用超出本次发送的材料块"]
    assert [b["status"] for b in log] == ["完成", "完成"]
    assert overview["dates"]["5月6日晚"] == [0, 1]  # 两人所述驾驶人不同，两条陈述都保留。
    assert [(r["speaker"], r["actor"]) for r in overview["statements"]] == [("乙", "乙"), ("甲", "丙")]
    assert [c["ref"] for c in overview["statements"][0]["citations"]] == ["A/1/1", "A/38/1", "A/39/1"]
    # 边界测试：无法放入上下文的完整单元保留其锚点，且不会调用 API。
    _, oversized = review_case([units[0]], mock_api, limit=4)
    assert oversized[0]["status"] == "超限待分段" and oversized[0]["attempts"] == 0
    # 只有问句、没有答复的行为摘录，两次校验后仍未通过，原页标记为待核。
    pending, failures = review_case([units[0]], lambda _: [example("乙", None, [identity, question])])
    assert not pending["statements"] and failures[0]["attempts"] == 2 and failures[0]["status"] == "待核"
    denial = Span("A/40/1", "答", "答：我没有驾车。")
    unit = SourceUnit("演示案", "A", (identity,), (question, denial))
    denial_row = example("乙", None, [identity, question, denial])
    denial_row["action"] = "没有驾车"
    assert validate((unit,), [denial_row])[0]["display_quotes"] == [{"ref": "A/40/1", "quote": "答：我没有驾车。"}]
    denial_row["citations"][-1]["quote"] = "驾车"  # 即使逐字命中，也应拒绝断章取义。
    rejected, _ = review_case([unit], lambda _: [denial_row])
    assert not rejected["statements"]
    unreadable = SourceUnit("演示案", "B", (), (Span("B/811/1", "记录", ""),))
    recovered, statuses = review_case([unreadable, units[1]], mock_api)
    assert [s["status"] for s in statuses] == ["原文待核", "完成"] and len(recovered["statements"]) == 1
    # 同一结果既提供案情概览也提供证据数据。金额、地点须回到其真实来源。
    line = Span("流水/4/1", "记录", "3月4日，林舟在服务厅向程珊转账8000元。")
    bank = SourceUnit("借贷演示", "银行流水", (), (line,))
    transfer = {"actor": "林舟", "speaker": None, "action": "转账", "time_text": "3月4日",
                "place_text": "服务厅", "target": "程珊", "amount_text": "8000元",
                "citations": [{"ref": line.ref, "quote": line.text}], "mentions": []}
    merged, _ = review_case([bank], lambda _: [transfer])
    assert merged["event_summaries"][0]["place_text"] == "服务厅"
    assert merged["evidence"][0]["extracted_fields"]["amount_text"] == ["8000元"]
    invalid, failures = review_case([bank], lambda _: [dict(transfer, amount_text="80000元")])
    assert not invalid["event_summaries"] and failures[0]["status"] == "待核"
    # 只测千页调度：顺序、覆盖、唯一性和单块预算，不借此推断模型识别准确率。
    pages = [SourceUnit("演示案", "千页材料", (), (Span(f"C/{p}/1", "记录", f"模拟记录第{p}页"),))
             for p in range(1, 1001)]
    chunks = list(plan_chunks(pages, limit=240))
    refs = [s.ref for chunk in chunks for unit in chunk for s in unit.body]
    assert refs == [f"C/{p}/1" for p in range(1, 1001)] and len(set(refs)) == 1000
    assert len(chunks) > 1 and all(sum(len(s.text) for unit in c for s in unit.body) <= 240 for c in chunks)
    print("1000 个模拟页段的调度覆盖已验证。")
    print("处理进度：", log)
    print("人物索引：", overview["people"], "  日期索引：", overview["dates"])
    for row in overview["statements"]:
        print("陈述人", row["speaker"], "完整原句", row["display_quotes"], "全部依据", row["citations"])
    demo_disambiguation()
    print("全部演示断言通过。")


if __name__ == "__main__":
    demo()
