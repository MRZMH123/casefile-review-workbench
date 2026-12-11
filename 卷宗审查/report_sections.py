"""将已保存的审查记录排入报告，不重新推断案件事实或证据强度。"""
import re


def table(title, headers, rows, widths):
    return dict(title=title, headers=headers, widths=widths, rows=[
        ["—" if v is None or v == "" else str(v) for v in row] for row in rows])


def section_body(body, cited):
    """全案由和诈骗专项的段落在末尾附有〔原文定位〕。连续的此类记录可按列对读。"""
    rows = []
    for paragraph in re.split(r"\n\s*\n", body.strip()):
        match = re.fullmatch(r"(.+)〔([^〔〕]+)〕", paragraph, re.S) if cited else None
        if match:
            rows.append([match[1], match[2].replace("；", "；\n")])
            continue
        if rows:
            yield table("", ["审查记录", "原文定位"], rows, [66, 34])
            rows = []
        if paragraph:
            yield {"text": paragraph}
    if rows:
        yield table("", ["审查记录", "原文定位"], rows, [66, 34])


def lending_tables(audit, refnames):
    facts = audit.get("facts", {})
    issues = audit.get("issue_map", {})
    tables = {}

    def add(section, title, headers, rows, widths):
        block = table(title, headers, rows, widths)
        if block["rows"]:
            tables.setdefault(section, []).append(block)

    add("编目", "卷内文书目录", ["材料名称", "文书种类", "提交方", "目录页次", "正文起点"],
        ((d["name"], d.get("doc_type"), d.get("submitter"), d.get("catalog_page"),
          refnames([d.get("start_ref")])) for d in facts.get("documents", [])), [30, 18, 15, 12, 25])
    add("案件事实与当事人", "当事人与卷内称谓", ["姓名或称谓", "诉讼地位", "借贷关系中的身份", "原文定位"],
        (("、".join(n["value"] for n in p["names"]), "、".join(p.get("procedural_roles", [])),
          p.get("substantive_role"), refnames(n.get("ref") for n in p["names"]))
         for p in facts.get("parties", [])), [24, 18, 26, 32])
    add("案件事实与当事人", "借款约定、交付与还款明细", ["卷载日期", "事项", "金额（元）", "卷内状态", "原文定位"],
        ((v.get("date"), label, v.get("amount", v.get("agreed_amount")),
          "约定金额" if key == "loans" else v.get("status"), refnames([v.get("ref")]))
         for key, label in (("loans", "借款约定"), ("deliveries", "交付"), ("repayments", "还款"))
         for v in facts.get(key, [])), [18, 16, 18, 18, 30])

    names = {e["evidence_id"]: e["name"] for e in facts.get("evidence_items", [])}
    labels = {"undisputed": "无异议", "disputed": "有争议", "questionable": "存疑", "na": "不适用",
              "ok": "取证程序与形式合法", "inadmissible": "依法应排除", "relevant": "有关联",
              "irrelevant": "无关联", "unclear": "关联性存疑"}

    def assessment(record):
        status = record.get("status")
        return "\n".join(filter(None, (labels.get(status, status), record.get("note"))))

    add("三性审查", "逐份证据审查记录", ["证据名称", "真实性", "合法性", "关联性"],
        ((names.get(r["evidence_id"], r["evidence_id"]),
          *(assessment(r.get(k, {})) for k in ("authenticity", "legality", "relevance")))
         for r in issues.get("admissibility_review", [])), [22, 30, 24, 24])
    add("要件映射", "要件与证据对照", ["待证要件", "证据名称", "证明力初评", "映射理由", "原文定位"],
        ((b.get("element_label") or b["element"], names.get(b.get("evidence_id"), b.get("evidence_id")),
          b.get("grade"), b.get("reason"), refnames(b.get("refs", []))) for b in audit.get("bindings", [])),
        [17, 20, 12, 33, 18])
    prop_refs = {p["prop_id"]: p.get("ref") for p in issues.get("propositions", [])}
    add("争点图谱", "争点与所引材料", ["争点", "审查记录", "原文定位"],
        ((i["title"], i.get("note"), refnames(prop_refs.get(k) for k in i.get("prop_ids", [])))
         for i in issues.get("issues", [])), [30, 45, 25])
    add("后续处置", "处置建议明细", ["拟办事项", "理由", "验收标准", "原文定位"],
        ((a.get("what"), a.get("why"), a.get("acceptance"), refnames([a.get("ref")]))
         for a in audit.get("disposition", {}).get("actions", [])), [29, 28, 28, 15])
    return tables
