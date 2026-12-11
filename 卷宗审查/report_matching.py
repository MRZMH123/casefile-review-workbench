"""将审查报告的争点卡回查至同案卷内原文，单独保存预分类依据。"""
import re
import unicodedata
from collections import defaultdict

from .case_store import mapped_source_headers
from .filing import document_filings


def docket(text):
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    match = re.match(r"^(?:案件编号|案号):?(\(\d{4}\)[\u4e00-\u9fff\d]{2,24}?\d+号)", compact)
    return match[1] if match else None


def file_dockets(saved):
    found = defaultdict(set)
    for unit in saved.get("_source_case", {}).get("units", []):
        for span in unit["body"]:
            number = docket(span["text"])
            if number:
                found[unit["document"]].add(number)
    return {name: next(iter(values)) for name, values in found.items() if len(values) == 1}


def report_cards(saved, issue):
    reports = saved.get("evidence_audit", {}).get("report_sources", [])
    board = saved["board"]
    return {card["evidence_id"]: board["evidence"][card["evidence_id"]] for card in board["cards"]
            if card["issue_id"] == issue and board["evidence"][card["evidence_id"]]["document"] in reports}


def source_choices(saved, issue=None):
    headers = file_dockets(saved)
    wanted = {headers.get(row["document"]) for i in ([issue] if issue else saved["board"]["issues"])
              for row in report_cards(saved, i).values()} - {None}
    if not wanted:
        return []
    groups = defaultdict(set)
    for cid, revision, document, span in mapped_source_headers():
        number = docket(span["text"])
        if number:
            groups[cid, revision, document].add(number)
    return [dict(case_id=cid, revision=rev, document=name, docket=next(iter(numbers)))
            for (cid, rev, name), numbers in groups.items() if len(numbers) == 1 and numbers <= wanted]


def canonical_title(title):
    title = re.sub(r"\s+", "", unicodedata.normalize("NFKC", title))
    return re.sub(r"^证据[一二三四五六七八九十百\d]+[、:：.]*", "", title)


def signed_filing(doc_id, docs, refs):
    """提交依据取自署名或同时含材料名称、举证人签章的清单。"""
    filing = docs[doc_id]
    names = filing["submitter"].strip()
    if not names:
        return []
    signature = re.compile(r"^(?:答辩人|具状人|起诉人|举证人|提交人)(?:签章|签名|签字)?[:：]\s*"
                           + re.escape(names) + r"(?:$|[\s（(])")
    title = canonical_title(filing["document"])
    for ref, row in refs.items():
        if not signature.match(row["quote"].strip()):
            continue
        if row["doc_id"] == doc_id:
            return [ref]
        source = docs[row["doc_id"]]
        if source["parties"] != filing["parties"] or not re.search("目录|清单", source["document"]):
            continue
        for index, item in refs.items():
            if item["doc_id"] == row["doc_id"] and title in [canonical_title(s) for s in item["quote"].split("\t")]:
                return [index, ref]
    return []


def citation(ref, quote, refs, docs):
    row = refs[ref]
    filing = docs[row["doc_id"]]
    return dict(ref=ref, document=row["document"], anchor=row["anchor"], quote=quote, original=row["quote"],
                doc_id=row["doc_id"], title=filing["document"], parties=filing["parties"], submitter=filing["submitter"])


TASK = """你在为当前待证事实核对报告和一份原卷。报告内部编号与原卷编号独立。逐张输出 rows，
每项含 card、category（目录条目/原文对应/主张分歧/补证线索/待核事项）、links（每项含 ref 和从该段逐字连续复制的 quote）、
review（简短具体的待核问题）、duplicate_of（同一报告中完全相同的待核事项指向前一张卡，否则 null）。
目录项须引其所列原件正文；付款人、收款人与提交方分别识别。主张分歧须引同一争点的双方诉状或答辩中的
具体相反主张各一条，含金额或意思表示，不能用标题、身份栏或报告概括。区分客观证据矛盾与当事人主张分歧。
带独立证据编号及文书名称的目录行只核对文书归属，不能因为其证明力有限改作实体判断。
原文对应表示找到与当前事项直接或间接相关的具体原话或记载。review写其所能说明的事实及限度；
决定性的环节仍待查时用待核事项并写具体原因。只能核对到报告的其他争点时，保留待核并说明不对应之处。
主张分歧只用于争执当前事实本身。目录和原文对应用实质内容定位，勿只引标题、签名和身份栏。
每个 category 为主张分歧的 rows 数组元素内必填 conflict_issues（all_issues 的键组成的数组）及 review（争执的具体命题）。
按争议对象选择编号。双方对有无约定一致，但对同一事项的处理主张不同，可挂在该事项并在 review 说明分歧仅限处理主张。
即使当前卡分配在其他事项下，也须填真正发生分歧的编号。存在付款与付款用途分开选择。
卷内当事人写的证明目的和载体说明不能当作独立庭审笔录。已有材料待核时可用 filing_refs 数组点明其中仍与当前事实有关的原件正文。
仅当报告明列缺口、该材料在所核原卷仍缺时用补证线索，并附 gap 对象：what 从报告逐字摘具体缺失材料，
why 说明与当前事实的关系，acceptance 给可执行验收条件。若原卷已具备该材料，按原文对应处理。
优先引用文书正文、原始交易附言及双方原话。同一待核事项应引用同样的主要原文。
没有可靠匹配时保留该卡，links 留空。不推定真实性或作法律结论。"""


def match_issue(saved, issue, primary, filename, classify):
    number = file_dockets(primary).get(filename)
    audit = primary.get("evidence_audit") or {}
    if not number or filename in audit.get("report_sources", []) or audit.get("mapping_skill") != "evidence-mapping-l3":
        raise ValueError("所选文件缺少可核对的原卷案号或第三层映射。")
    headers = file_dockets(saved)
    cards = {eid: row for eid, row in report_cards(saved, issue).items() if headers.get(row["document"]) == number}
    if not cards:
        raise ValueError("报告与所选原卷没有相同且唯一的案号。")
    facts = audit["facts"]
    docs = document_filings(facts)
    raw = {span["ref"]: span["text"] for unit in primary["_source_case"]["units"]
           if unit["document"] == filename for span in unit["body"]}
    refs = {r["ref_id"]: r for r in facts["refs"] if r["document"] == filename and r["doc_id"] in docs
            and raw.get(r["anchor"]) == r.get("source_quote",r["quote"])}
    refs = {k:dict(r,quote=r.get("source_quote",r["quote"])) for k,r in refs.items()}
    if not refs:
        raise ValueError("原卷编目没有能按文件及段号逐字核对的正文。")
    mapped_docs = {r["doc_id"] for r in refs.values()}
    signatures = {did: signed_filing(did, docs, refs) for did in mapped_docs}
    def substantive(link):
        value = re.sub(r"\s+", "", link["quote"])
        line = re.sub(r"\s+", "", link["original"])
        return (len(value) >= 3 and canonical_title(value) != canonical_title(link["title"])
                and not re.match(r"^(?:证据名称|证据形式|证据来源|证明内容|举证人签章|具状人|答辩人签名)[:：]", line)
                and link["ref"] not in signatures[link["doc_id"]])
    output = {}
    pending_facts = defaultdict(list)
    labels = {f"K{i}": eid for i, eid in enumerate(cards, 1)}
    for start in range(0, len(labels), 10):
        batch = list(labels)[start:start+10]
        rows = {k: cards[labels[k]] for k in batch}
        issue_label = saved["board"]["issues"][issue]["label"]
        query = issue_label + " ".join(row["quote"] for row in rows.values())
        grams = {query[i:i+2] for i in range(len(query)-1)}
        ranked = sorted(refs, key=lambda k: -sum(1 for i in range(len(refs[k]["quote"])-1)
                                                  if refs[k]["quote"][i:i+2] in grams))
        budget = 32000
        selected = {}
        for k in ranked:
            r = refs[k]
            if len(r["quote"]) <= budget:
                selected[k] = dict(doc=r["doc_id"], quote=r["quote"])
                budget -= len(r["quote"]) + 30
        data = dict(issue=issue_label, current_issue_id=issue,
                    all_issues={i: v["label"] for i,v in saved["board"]["issues"].items()},
                    cards={k: dict(document=r["document"], ref=r["ref"], quote=r["quote"])
                                               for k, r in rows.items()},
                    documents={did: docs[did] for did in sorted(mapped_docs)}, originals=selected,
                    bindings=[{k: b.get(k) for k in ("element","evidence_id","refs")} for b in audit.get("bindings", [])
                              if any(ref in selected for ref in b.get("refs", []))])

        def validate(result):
            proposals = result["rows"]
            if len(proposals) != len(batch) or {p["card"] for p in proposals} != set(batch):
                raise ValueError("每张报告卡须恰好返回一次。")
            for p in proposals:
                if p.get("category") not in ("目录条目", "原文对应", "主张分歧", "补证线索", "待核事项") or not isinstance(p.get("links"), list):
                    raise ValueError("预分类类别或引文格式不符。")
                if p["category"] == "主张分歧":
                    scope = p.get("conflict_issues")
                    if not isinstance(scope,list) or any(not isinstance(i,str) or i not in data["all_issues"] for i in scope):
                        raise ValueError(f'{p["card"]} 行内缺少有效 conflict_issues 数组，请从 all_issues 的键中选择争议对象对应的编号。')

        proposals = {p["card"]: p for p in classify(TASK, data, validate)["rows"]}
        for key in batch:
            p, row = proposals[key], rows[key]
            links = []
            invalid = False
            for link in p["links"]:
                ref = link.get("ref") if isinstance(link, dict) else None
                quote = link.get("quote") if isinstance(link, dict) else None
                if not isinstance(ref, str) or ref not in selected or not isinstance(quote, str) or not quote.strip() or quote not in refs[ref]["quote"]:
                    invalid = True
                    continue
                links.append(citation(ref, quote, refs, docs))
            category, column = "待核事项", "review"
            note = p.get("review") if isinstance(p.get("review"), str) else ""
            fields = row["quote"].split("\t")
            is_catalog = len(fields) >= 2 and re.fullmatch(r"[DE]\d+", fields[0].strip(), re.I)
            body_links = [x for x in links if substantive(x)]
            filings = {}
            gap = p.get("gap") or {}
            if (not invalid and p["category"] == "补证线索" and re.fullmatch(r"G[-\w]+", fields[0].strip(), re.I)
                    and isinstance(gap, dict) and all(isinstance(gap.get(k), str) and gap[k].strip()
                    for k in ("what", "why", "acceptance")) and gap["what"] in row["quote"]):
                column, category = "supplement", "报告列明补证"
            elif invalid or not links:
                note = "引文未能逐字回查至所选原卷，须核对报告引用的原始材料。"
            elif is_catalog or p["category"] == "目录条目":
                titles = [did for did in mapped_docs if len(fields) >= 2 and re.fullmatch(r"[A-Za-z]+\d+", fields[0].strip())
                          and canonical_title(docs[did]["document"]) == canonical_title(fields[1])]
                signed = signatures[titles[0]] if len(titles) == 1 else []
                if signed and not any(x["doc_id"] == titles[0] for x in body_links) and any(x["ref"] in signed for x in links):
                    # 在明确标有正文边界的原件中补回目录指向的正文。签章、目录名称均已经交叉核实。
                    inside = False
                    for ref, original in refs.items():
                        if original["doc_id"] != titles[0]:
                            continue
                        value = original["quote"].strip()
                        if value == "〔内容摘录〕":
                            inside = True
                        elif value.startswith("〔说明〕"):
                            break
                        elif inside:
                            link = citation(ref, original["quote"], refs, docs)
                            if substantive(link):
                                body_links.append(link)
                if signed and any(x["doc_id"] == titles[0] for x in body_links) and len(docs[titles[0]]["parties"]) == 1:
                    column = docs[titles[0]]["parties"][0]
                    category = "目录对应原件"
                    links = [x for x in body_links if x["doc_id"] == titles[0]]
                    links.extend(citation(k, refs[k]["quote"], refs, docs) for k in signed if k not in {x["ref"] for x in links})
                    note = "已核对文书正文及提交方。目录所载证明目的仍须结合具体内容评价。"
                else:
                    note = "目录名称、所引文书和提交方署名尚未全部对应。"
            elif p["category"] == "主张分歧":
                positions = [x for x in body_links if len(x["parties"]) == 1 and signatures[x["doc_id"]] and len(x["quote"].strip()) >= 8
                             and re.search("起诉|答辩|代理词|陈述", x["title"])]
                scope = p.get("conflict_issues")
                if not isinstance(scope,list) or issue not in scope:
                    note = "双方引文的分歧尚未定位到当前事实。"
                    if isinstance(scope,list):
                        other = [v["label"] for i,v in saved["board"]["issues"].items() if i in scope]
                        if other:
                            note = "双方分歧指向：" + "、".join(other) + "。请复核与当前事实的关联。"
                elif {x["parties"][0] for x in positions} == {"plaintiff", "defendant"}:
                    column, category, links = "conflict", "双方主张分歧", positions
                else:
                    note = "还需定位同一事项下双方各自的主张原文。"
            elif p["category"] == "原文对应":
                if re.fullmatch(r"G[-\w]+", fields[0].strip(), re.I) and "笔录" in row["quote"] and not any("笔录" in l["title"] for l in body_links):
                    note = "已有材料说明出示经过，仍须核对报告所指笔录本身。"
                else:
                    category = "原卷正文对应"
            explicit = p.get("filing_refs") if p["category"] == "待核事项" else []
            if not isinstance(explicit,list):
                explicit = []
            if not invalid and (column in ("plaintiff","defendant","conflict") or category == "原卷正文对应" or explicit):
                for x in body_links:
                    did = x["doc_id"]
                    if category == "目录对应原件" and did != titles[0]:
                        continue
                    if x not in links or len(x["parties"]) != 1:
                        continue
                    if explicit and x["ref"] not in explicit:
                        continue
                    signed = signatures[did]
                    if signed:
                        filings[did] = dict(party=x["parties"][0], title=x["title"], links=[
                            l for l in body_links if l in links and l["doc_id"] == did] + [
                            citation(k, refs[k]["quote"], refs, docs) for k in signed])
                if category == "原卷正文对应" and not filings:
                    note = "原文已定位，提交方仍待核实。" + note
            eid = labels[key]
            entry = dict(column=column, category=category, links=links, note=note, group=eid)
            entry["filings"] = filings
            if column == "supplement":
                entry["gap"] = {k:gap[k].strip() for k in ("what","why","acceptance")}
            duplicate = p.get("duplicate_of")
            fact = re.match(r"^\s*(RF\d+)\b", row["quote"])
            if fact and column == "review" and links and not invalid and p["category"] == "待核事项":
                siblings = pending_facts[row["document"], fact[1]]
                for prior in siblings:
                    other = output[prior]
                    common_refs = {x["ref"] for x in links} & {x["ref"] for x in other["links"]}
                    named = isinstance(duplicate, str) and labels.get(duplicate) == prior
                    common_docs = {x["doc_id"] for x in links} & {x["doc_id"] for x in other["links"]}
                    if common_refs or (named and common_docs):
                        entry["group"] = other["group"]
                        break
                siblings.append(eid)
            output[eid] = entry
    return dict(source_case_id=primary["case_id"], source_revision=primary["revision"], document=filename,
                docket=number, entries=output)


def match_case(saved, primary, filename, classify):
    number = file_dockets(primary).get(filename)
    headers = file_dockets(saved)
    targets = [i for i in saved["board"]["issues"] if number and any(
        headers.get(row["document"]) == number for row in report_cards(saved, i).values())]
    if not targets or filename in (primary.get("evidence_audit") or {}).get("report_sources", []):
        raise ValueError("请选取与报告案号一致的原卷。")
    matches = dict(saved.get("report_matches", {}))
    warnings = dict(saved.get("match_warnings", {}))
    selection = dict(source_case_id=primary["case_id"], source_revision=primary["revision"],
                     document=filename, docket=number)
    for issue in targets:
        try:
            matches[issue] = match_issue(saved, issue, primary, filename, classify)
            warnings.pop(issue, None)
        except (ValueError, TypeError, KeyError, RuntimeError, TimeoutError, ConnectionError) as exc:
            old = matches.get(issue, {})
            if not all(old.get(k) == v for k,v in selection.items()):
                matches.pop(issue, None)
            warnings[issue] = "该事实的原卷回查未完成，可用所选版本重试。" + str(exc)[:120]
    return dict(saved, report_matches=matches, match_warnings=warnings,
                report_original=selection)
