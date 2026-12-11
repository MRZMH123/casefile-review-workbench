"""用卷内目录和实际正文标题建立文书范围，并将原文关联到所属文书。"""
import re
from collections import defaultdict

from .catalog_outline import ambiguous_starts, compact, outline, physical_page

GROUP_LABELS = {
    "investigation": "侦查文书", "interrogation": "讯问笔录",
    "interview": "询问笔录", "notice": "鉴定意见通知书", "other_source": "其他已定位文书",
}
TYPES = {"起诉意见书":"investigation", "到案经过":"investigation", "鉴定意见通知书":"notice",
         "询问笔录":"interview", "讯问笔录":"interrogation", "询问/讯问笔录":"other_source"}
OTHER = ("民事起诉状","刑事起诉书","起诉书","答辩状","举证清单","证据清单","鉴定意见书","辨认笔录","情况说明","判决书","裁定书")
ORG = r"[\u4e00-\u9fff]{2,40}(?:公安局|人民检察院|人民法院)"
ORD = r"第[一二三四五六七八九十百0-9]+次"
HEADER = re.compile(rf"(?P<org>{ORG})?(?P<seq>{ORD})?(?P<kind>{'|'.join((*TYPES,*OTHER))})(?:[（(]副本[)）])?")
NAME = re.compile(r"(?:被(?:询问/讯问|讯问|询问)人|犯罪嫌疑人)(?:[（(]姓名[)）])?[：:]?([\u4e00-\u9fff·]{2,8}?)(?=性别|年龄|[,，、]|男[,，]|女[,，])")
FORM = re.compile(r"[\w（）()《》/－-]{2,60}")
DOCUMENT_ENDING = re.compile(r"(?:书|单|表|证|函|合同|协议|记录|清单|笔录|凭证|说明|回执|流水|决议|通知)$")
SUBMITTER = re.compile(r"(?:提交方|提交单位|提交人)[：:]([^：:，,；;。]{1,50})[。]?")


def heading(row):
    lines = [compact(s) for s in row["quote"].splitlines() if s.strip()]
    if not lines:
        return ""
    if len(lines)>1 and (re.fullmatch(ORG,lines[0]) or re.fullmatch(ORD,lines[0])):
        return lines[0]+lines[1]
    return lines[0]


def catalog(refs, suggest=None):
    files = defaultdict(list)
    for row in refs:
        files[row["document"]].append(row)
    documents = []
    for filename,rows in files.items():
        entries = outline(rows)
        titles = {e[0] for e in entries}
        headings = [heading(row) for row in rows]
        # 目录页码可能从正文开始计数。仅用可唯一对应的原件标题校准物理页偏移。
        observed = defaultdict(list)
        printed = defaultdict(list)
        for row, title in zip(rows,headings):
            if title in titles and not row.get("navigation") and physical_page(row) is not None:
                observed[title].append(physical_page(row))
        for title,start,_ in entries:
            printed[title].append(start)
        offsets = {pages[0]-printed[title][0] for title,pages in observed.items()
                   if len(pages)==len(printed[title])==1}
        offset = next(iter(offsets),0) if len(offsets)<=1 else None
        candidates, starts, doubtful = [], {}, set()
        def scope_at(number):
            if number is None or offset is None:
                return None
            logical_page = number-offset
            matches = [e for e in entries if e[1]<=logical_page<=(e[2] or e[1])]
            return matches[0] if len(matches)==1 else None
        for i,row in enumerate(rows):
            if row.get("navigation"):
                continue
            title = headings[i]
            number = physical_page(row)
            header = HEADER.fullmatch(title)
            if header:
                starts[i] = (header["kind"],header["org"] or "",header["seq"] or "","正文标题")
                continue
            listed = [e for e in entries if e[0]==title]
            if listed and any(e[1]==number for e in listed):
                starts[i] = (title,"","","目录与正文标题")
                continue
            if not FORM.fullmatch(title) or re.fullmatch(ORD,title) or title.isdigit():
                continue
            strong = bool(listed or DOCUMENT_ENDING.search(title))
            if not strong and (entries or len(title)<3 or (i and physical_page(rows[i-1])==number and number is not None)):
                continue
            if strong:
                doubtful.add(i)
            candidates.append(dict(ref=row["ref_id"],title=title,position=row["anchor"],目录中同名=title in titles,
                                   context=[r["quote"][:150] for r in rows[max(0,i-1):i+3]]))
        accepted = ambiguous_starts(candidates,suggest)
        current = None
        previous_scope = None
        for i,row in enumerate(rows):
            number = physical_page(row)
            scope = scope_at(number)
            if row.get("navigation"):
                current = None
                continue
            if row["ref_id"] in accepted:
                starts[i]=(accepted[row["ref_id"]],"","","AI建议、正文标题已核对")
            if i in starts:
                kind,issuer,seq,basis = starts[i]
                group = TYPES.get(kind,"other_source")
                if not seq and i and physical_page(rows[i-1])==number and re.fullmatch(ORD,headings[i-1]):
                    seq=headings[i-1]
                if kind=="询问/讯问笔录" and scope:
                    if scope[0].endswith("讯问笔录"):
                        group="interrogation"
                    elif scope[0].endswith("询问笔录"):
                        group="interview"
                subject = ""
                if kind.endswith("笔录"):
                    for j in range(i,min(i+16,len(rows))):
                        near=rows[j]
                        if j!=i and (j in starts or near["ref_id"] in accepted or physical_page(near)!=number
                                     or near["quote"].lstrip().startswith(("问：","答：","问:","答:"))):
                            break
                        who=NAME.search(compact(near["quote"]))
                        if who:
                            subject=who[1]
                            break
                title=" ".join(filter(None,[subject,seq,kind]))
                if scope and scope[0].endswith(kind) and not subject and not seq:
                    title=scope[0]
                current=dict(doc_id=f"D{len(documents)+1}",name=title,doc_type=kind,group=group,
                             start_ref=row["ref_id"],start_anchor=row["anchor"],issuer=issuer,speaker=subject,
                             file=filename,scope=scope,basis=basis)
                documents.append(current)
            elif i in doubtful or (scope!=previous_scope and (scope or (previous_scope and previous_scope[2]))):
                current=None
            if current:
                row["doc_id"]=current["doc_id"]
                for line in row["quote"].splitlines():
                    match=SUBMITTER.fullmatch(compact(line))
                    if match:
                        current.setdefault("submitter_refs",{})[row["ref_id"]]=match[1]
            previous_scope=scope
    for doc in documents:
        names=set(doc.get("submitter_refs",{}).values())
        if len(names)==1:
            doc["submitter"]=names.pop()
    return documents

