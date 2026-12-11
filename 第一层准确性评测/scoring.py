"""对第二层最终可见的摘录评分。只用标准库，支持 Python 3.8 及以上版本。

一次事件由正文锚点、七个原文字段及引用锚点集合确定。引用计数按事件分别计算。
字符位置按原始段落内的 Python [start, end) 计数。同一案件内的 ref 须唯一。
"""

from collections import defaultdict
from typing import NamedTuple


FIELDS = ("speaker", "actor", "action", "time_text", "place_text", "target", "amount_text")
METRICS = ("events", "citations", "mention_spans", "mention_types", "pending")


class _Event(NamedTuple):
    primary: tuple
    values: tuple
    citations: tuple

    def readable(self):
        return dict(primary_refs=list(self.primary), citations=list(self.citations),
                    **dict(zip(FIELDS, self.values)))


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _metric(matched, predicted, expected):
    # 空分母返回 None，导出 JSON 后显示 null。只有一侧有事件时 F1 为 0。
    return {"matched": matched, "predicted": predicted, "expected": expected,
            "precision": _ratio(matched, predicted), "recall": _ratio(matched, expected),
            "f1": _ratio(2 * matched, predicted + expected)}


def _field_score(correct, aligned, expected, present_correct, present_expected):
    return {"correct": correct, "aligned": aligned, "expected": expected,
            "accuracy": _ratio(correct, aligned), "coverage_accuracy": _ratio(correct, expected),
            "present_correct": present_correct, "present_expected": present_expected,
            "present_accuracy": _ratio(present_correct, present_expected)}


def _gold_event(row):
    return _Event((row["ref"],), tuple(row[k] for k in FIELDS),
                  tuple(sorted(set(row["citations"]))))


def _actual_event(row):
    # display_quotes 是本机从正文验证的答复/记录。首页身份和提问仅能提供辅助出处。
    primary = tuple(sorted({c["ref"] for c in row["display_quotes"]}))
    citations = tuple(sorted({c["ref"] for c in row["citations"]}))
    return _Event(primary, tuple(row[k] for k in FIELDS), citations)


def _align_events(expected, actual, errors):
    exact = expected & actual
    pairs = [(event, event) for event in exact]
    missing, extra = defaultdict(list), defaultdict(list)
    for event in expected - exact:
        missing[event.primary].append(event)
    for event in actual - exact:
        extra[event.primary].append(event)

    for ref in sorted(set(missing) | set(extra)):
        gold, predicted = missing[ref], extra[ref]
        # 相同正文可以包含多条陈述。先扣除完全相同的摘录，再只对唯一剩余配对比较字段。
        # 多种配对均有可能时，保留整组供复核，避免一条输出给多条金标重复得分。
        if len(ref) == 1 and len(gold) == len(predicted) == 1:
            pairs.append((gold[0], predicted[0]))
            kind = "event_mismatch"
        elif not predicted:
            kind = "missing_event"
        elif not gold:
            kind = "extra_event"
        else:
            kind = "ambiguous_event_alignment"
        errors.append({"kind": kind, "primary_refs": list(ref),
                       "expected": [e.readable() for e in sorted(gold, key=repr)],
                       "actual": [e.readable() for e in sorted(predicted, key=repr)]})
    return exact, pairs


def score_case(expected, overview, log):
    """对一份卷宗逐项比较。只在同一份卷宗内对齐位置，保留漏检、多报及不一致。"""
    errors = []
    gold = {_gold_event(row) for row in expected["events"]}
    predicted = {_actual_event(row) for row in overview["statements"]}
    exact, pairs = _align_events(gold, predicted, errors)
    metrics = {"events": _metric(len(exact), len(predicted), len(gold))}
    metrics["citations"] = _metric(
        sum(len(set(g.citations) & set(p.citations)) for g, p in pairs),
        sum(len(p.citations) for p in predicted), sum(len(g.citations) for g in gold))
    fields = {}
    for i, key in enumerate(FIELDS):
        correct = sum(g.values[i] == p.values[i] for g, p in pairs)
        # 地点、金额常可为空。额外给出“原卷实际写明该字段”的命中数。
        present_correct = sum(g.values[i] is not None and g.values[i] == p.values[i] for g, p in pairs)
        fields[key] = _field_score(correct, len(pairs), len(gold), present_correct,
                                   sum(g.values[i] is not None for g in gold))

    # gold 中的 role 是给人看的补充标注。词义按“所在位置 + 类别”比较。
    gold_mentions = {(m["ref"], m["start"], m["end"]): m["kind"] for m in expected["mentions"]}
    actual_mentions = {tuple(m["id"][2:5]): m["kind"] for m in overview["mentions"]}
    same_span = gold_mentions.keys() & actual_mentions.keys()
    same_type = sum(gold_mentions[k] == actual_mentions[k] for k in same_span)
    metrics["mention_spans"] = _metric(len(same_span), len(actual_mentions), len(gold_mentions))
    metrics["mention_types"] = _metric(same_type, len(actual_mentions), len(gold_mentions))
    for ref, start, end in sorted(gold_mentions.keys() | actual_mentions.keys()):
        span = (ref, start, end)
        if gold_mentions.get(span) != actual_mentions.get(span):
            errors.append({"kind": "mention", "ref": ref, "start": start, "end": end,
                           "expected": gold_mentions.get(span), "actual": actual_mentions.get(span)})

    gold_pending = set(expected["pending"])
    actual_pending = {ref for block in log if block["status"] != "完成" for ref in block["refs"]}
    metrics["pending"] = _metric(len(gold_pending & actual_pending), len(actual_pending), len(gold_pending))
    for ref in sorted(gold_pending ^ actual_pending):
        errors.append({"kind": "pending", "ref": ref,
                       "expected": ref in gold_pending, "actual": ref in actual_pending})
    return {"metrics": metrics, "fields": fields, "errors": errors}


def summarize(case_scores):
    """按各卷的命中数、输出数和金标数计算微平均，允许输入空案例列表。"""
    cases = list(case_scores)
    metrics, fields = {}, {}
    for key in METRICS:
        rows = [c["metrics"][key] for c in cases]
        metrics[key] = _metric(*(sum(row[k] for row in rows)
                                 for k in ("matched", "predicted", "expected")))
    for key in FIELDS:
        rows = [c["fields"][key] for c in cases]
        fields[key] = _field_score(*(sum(row[k] for row in rows)
                                     for k in ("correct", "aligned", "expected", "present_correct", "present_expected")))
    return {"case_count": len(cases), "metrics": metrics, "fields": fields}
