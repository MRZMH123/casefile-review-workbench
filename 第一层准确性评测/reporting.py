"""把机器评分转为人可复核的 Markdown，数字完全来自 scoring.py 的原始计数。"""

import html
import json


METRIC_NAMES = {"events": "严格事件", "citations": "事件的引用锚点", "mention_spans": "提及位置",
                "mention_types": "提及位置与类别", "pending": "原文待核位置"}
FIELD_NAMES = {"speaker": "陈述人", "actor": "行为人", "action": "行为", "time_text": "事件时间原文",
               "place_text": "地点", "target": "行为对象", "amount_text": "金额原文"}
ARM_NAMES = {"baseline": "基础提示词", "skill": "启用 Skill", "replay": "固定回放"}
RATE_KEYS = ("precision", "recall", "f1")


def _cell(value):
    """模型返回的原文字段可以带分隔符、HTML 或换行，须限制在单一表格单元里。"""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    value = html.escape(value, quote=False).replace("\\", "\\\\").replace("|", "\\|")
    for symbol in ("`", "*", "_", "[", "]"):
        value = value.replace(symbol, "\\" + symbol)
    return value.replace("\r\n", " ↵ ").replace("\n", " ↵ ").replace("\r", " ↵ ")


def _percent(value):
    return "—" if value is None else "{:.1%}".format(value)


def _change(before, after):
    return "—" if before is None or after is None else "{:+.1f}".format(100 * (after - before))


def _table(lines, headings):
    lines.extend(["", "| " + " | ".join(headings) + " |", "| " + " | ".join(["---"] * len(headings)) + " |"])


def _row(lines, values):
    lines.append("| " + " | ".join(_cell(value) for value in values) + " |")


def _event_text(events):
    texts = []
    for event in events:
        parts = [label + "=" + _literal(event[key]) for key, label in FIELD_NAMES.items()]
        parts.append("引用=" + "、".join(event["citations"]))
        texts.append("，".join(parts))
    return " / ".join(texts) or "∅"


def _literal(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _error_rows(error):
    """单字段错配按字段列示。无法对齐时展示原事件，避免猜测多条陈述的对应关系。"""
    kind, expected, actual = error["kind"], error["expected"], error["actual"]
    if kind == "pending":
        yield error["ref"], "原文待核标记", "有" if expected else "无", "有" if actual else "无"
    elif kind == "mention":
        position = "{} [{}，{})".format(error["ref"], error["start"], error["end"])
        yield position, "提及类别或位置", _literal(expected) if expected is not None else "∅", (
            _literal(actual) if actual is not None else "∅")
    else:
        anchor = "、".join(error["primary_refs"])
        if kind == "event_mismatch":
            for field, label in dict(FIELD_NAMES, citations="引用锚点").items():
                left, right = expected[0][field], actual[0][field]
                if left != right:
                    yield anchor, label, _literal(left), _literal(right)
        else:
            names = {"missing_event": "遗漏事件", "extra_event": "额外事件",
                     "ambiguous_event_alignment": "同一锚点有多条未能配对的陈述"}
            yield anchor, names[kind], _event_text(expected), _event_text(actual)


def markdown_report(report):
    arms = report["arms"]
    order = [key for key in ("baseline", "skill", "replay") if key in arms]
    order += [key for key in arms if key not in order]
    labels = [ARM_NAMES.get(key, key) for key in order]
    compare = "baseline" in arms and "skill" in arms
    paired = compare and set(arms["baseline"]["cases"]) == set(arms["skill"]["cases"])
    lines = ["# 第二层读卷与数据摘录评测", ""]
    if report["mode"] == "replay":
        lines.append("固定回放使用附带的模拟响应，数值用于复现校验、评分以及错例识别。")
    elif report.get("provider_kind") == "mock" or report.get("transport") == "mock_http":
        lines.append("本地模拟 HTTP 服务验证请求、解析和双组评分。表中的结果来自测试桩。")
    else:
        lines.append("通过 HTTP 调用了配置的端点。结果反映该端点在本批卷宗和提示词上的输出。"
                     "若端点连接本地模拟服务，本轮仅验证 HTTP 集成。")
    status = "完成" if report["run_status"] == "complete" else "有未完成的调用"
    lines.extend(["", "运行状态为{}。".format(status)])
    if report.get("model"):
        lines.append("请求的模型为 " + _cell(report["model"]) + "。")
    if report.get("skill_sha256"):
        lines.append("Skill 文件 SHA-256 为 `" + str(report["skill_sha256"]) + "`。")
    if compare and not paired:
        lines.append("两组纳入评分的卷宗集合不同，跨组差值标为 —。")
    if status != "完成":
        lines.append("请结合分案处理日志检查失败块及漏检。汇总以实际纳入评分的卷宗为准。")

    lines.extend(["", "## 逐项结果", "",
                  "各组先按卷宗去重、匹配，再累计命中数、输出数和金标数计算微平均。分母为零时显示 —。"])
    headers = ["指标"]
    for key, label in zip(order, labels):
        headers += [label + " 命中/输出/金标", label + " 精确率/召回率/F1"]
    if compare:
        headers.append("Skill 减基础提示词（百分点，依次为精确率/召回率/F1）")
    _table(lines, headers)
    for name, label in METRIC_NAMES.items():
        row = [label]
        data = {key: arms[key]["summary"]["metrics"][name] for key in order}
        for key in order:
            metric = data[key]
            row += ["{matched}/{predicted}/{expected}".format(**metric),
                    " / ".join(_percent(metric[k]) for k in RATE_KEYS)]
        if compare:
            row.append(" / ".join(_change(data["baseline"][k], data["skill"][k])
                                  for k in RATE_KEYS) if paired else "—")
        _row(lines, row)

    lines.extend(["", "## 已定位事件的字段", "",
                  "已对齐准确率以能唯一配对的事件数为分母。全部金标准确率计入漏检。原文有值一列仅统计金标明确给出该字段的事件。"])
    headers = ["字段"]
    for label in labels:
        headers += [label + " 正确/已对齐/全部金标", label + " 已对齐准确率/全部金标准确率",
                    label + " 原文有值时命中/应抽"]
    if compare:
        headers.append("Skill 减基础提示词（百分点，依次为两种准确率）")
    _table(lines, headers)
    for name, label in FIELD_NAMES.items():
        row = [label]
        data = {key: arms[key]["summary"]["fields"][name] for key in order}
        for key in order:
            field = data[key]
            row += ["{correct}/{aligned}/{expected}".format(**field),
                    _percent(field["accuracy"]) + " / " + _percent(field["coverage_accuracy"]),
                    "{present_correct}/{present_expected}".format(**field)]
        if compare:
            row.append(" / ".join(_change(data["baseline"][k], data["skill"][k])
                                  for k in ("accuracy", "coverage_accuracy")) if paired else "—")
        _row(lines, row)

    lines.extend(["", "## 逐案复核", "", "用案件编号和页段 ref 在 样本/cases.json 中定位原文。"
                  "∅ 表示该组缺少这条记录，null 表示记录中该字段为空。"])
    case_ids = sorted({case_id for arm in arms.values() for case_id in arm["cases"]})
    for case_id in case_ids:
        lines.extend(["", "### " + _cell(case_id), ""])
        discrepancies = []
        counts = []
        for arm, label in zip(order, labels):
            case = arms[arm]["cases"].get(case_id)
            if case is None:
                counts.append(label + "未纳入评分")
                continue
            score = case["score"]
            counts.append(label + "严格事件 {matched}/{predicted}/{expected}（命中/输出/金标）".format(
                **score["metrics"]["events"]))
            for error in score["errors"]:
                for values in _error_rows(error):
                    discrepancies.append([label, *values])
        lines.append("。".join(counts) + "。")
        if discrepancies:
            _table(lines, ["组别", "正文锚点或字符区间", "差异项", "金标", "实际输出"])
            for row in discrepancies:
                _row(lines, row)
        else:
            lines.append("已评分的条目与金标一致。")
    return "\n".join(lines) + "\n"
