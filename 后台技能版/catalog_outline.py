"""按上传文件定位导航页、目录条目及正文标题；不把印刷页码直接当成 PDF 物理页。"""
import re

TOC_LINE = re.compile(r"(.{2,80}?)(?:[·.…•]{2,}|\t+|\s{3,})\s*(\d+)(?:\s*[-—至－]\s*(\d+))?")
COVER = {"封面","卷宗封面","案卷封面"}
DIRECTORY = {"目录","卷内目录","材料目录","卷宗目录"}
FOOTER = re.compile(r"(?:\d{1,5}|.{0,60}[·•]第\d+页|第\d+页(?:共\d+页)?)")


def compact(text):
    return "".join(text.split())


def physical_page(row):
    match = re.match(r"第(\d+)页",row["anchor"])
    return int(match[1]) if match else None


def outline(rows):
    entries = []
    mode = None
    previous_page = None
    for row in rows:
        for key in ("navigation","doc_id"):
            row.pop(key,None)
        page = physical_page(row)
        lines = [line.strip() for line in row["quote"].splitlines() if line.strip()]
        if not lines:
            continue
        first = compact(lines[0])
        if first in COVER:
            mode = "封面"
        elif first in DIRECTORY:
            mode = "目录"
        elif first == "答题要求与注意事项":
            mode = "试题说明"
        elif mode == "目录":
            if not any(TOC_LINE.fullmatch(line) for line in lines) and not FOOTER.fullmatch(first):
                mode = None
        elif page != previous_page:
            mode = None
        elif mode in ("封面","试题说明") and page is None:
            mode = None
        previous_page = page
        if mode:
            row["navigation"] = mode
        if mode == "目录":
            for line in lines:
                match = TOC_LINE.fullmatch(line)
                if match:
                    title,start,end = match.groups()
                    start = int(start)
                    end = int(end) if end else None
                    if not end or end>=start:
                        entries.append((compact(title),start,end))
    return entries


def ambiguous_starts(candidates, suggest):
    """模型只能选择本机已定位的正文行；返回值须与该行的独立标题逐字相符。"""
    found = {}
    if not suggest:
        return found
    for start in range(0,len(candidates),40):
        batch = candidates[start:start+40]
        allowed = {r["ref"]:r["title"] for r in batch}
        for item in suggest(batch):
            if not isinstance(item,dict):
                continue
            key,title=item.get("ref"),item.get("title")
            if isinstance(key,str) and isinstance(title,str) and key in allowed and compact(title)==allowed[key]:
                found[key]=allowed[key]
    return found

