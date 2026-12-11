"""按本卷版面补录原句，并复查已登记的历史缺项和争点出处。"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re


REGISTER = Path(__file__).parent / "evidence-pipeline/references/review-register.json"
CHAT = re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2}\s+[^：:]{1,24}[：:]")
LEDGER = re.compile(r"^\d{4}年\d{1,2}月\s+营业额\s*[\d,.， ]+元")
FORM = re.compile(r"^(?:报警人|报警时间|报警内容|身份证号码)\s*[：:]|^卷内文件\s*\d+\s*件")
DOCKET = re.compile(r"^案\s*号\s*[：:\t]\s*(\S+)")


def structured_rows(rows):
    catalogs = set()
    for row in rows:
        raw = row["quote"].strip()
        table = re.fullmatch(r"(表\d+)第\d+行", row["anchor"])
        if table:
            key = row["document"], table[1]
            if "文件材料名称" in raw and "页次" in raw:
                catalogs.add(key)
            elif key in catalogs and re.match(r"^\d+\t", raw):
                yield row, "目录原行"
        if CHAT.match(raw):
            yield row, "聊天原句"
        elif LEDGER.match(raw) or FORM.search(raw):
            yield row, "卷内栏位原文"


def check_sources(rows, external, locations, register=None):
    if register is None:
        register = json.loads(REGISTER.read_text(encoding="utf8"))
    docs = defaultdict(list)
    for row in rows:
        docs[row["document"]].append(row)
    verified = {(x["document"], x["anchor"], x["quote"]) for x in external}
    added = []
    def cite(row, kind):
        quote = row["quote"]
        key = row["document"], row["anchor"], quote
        if key not in verified:
            verified.add(key)
            added.append(dict(ref=row["ref_id"], field=kind, value=quote, quote=quote,
                              document=row["document"], anchor=row["anchor"], start=0, end=len(quote),
                              origin="覆盖复核", why="逐字回查上传原文", **locations.get(row["ref_id"], {})))
    for row, kind in structured_rows(rows):
        cite(row, kind)

    items, issues = [], []
    for record in register:
        candidates = []
        for name, batch in docs.items():
            dockets = {m[1] for row in batch[:20] if (m := DOCKET.match(row["quote"].strip()))}
            if dockets and dockets != {record["docket"]}:
                continue
            # 一个案件可以上传多份文书。改名后的卷须同时命中案号和已登记原句。
            if name == record["filename"] or (record["docket"] in dockets and any(
                    record["quotes"].get(r["anchor"]) == hashlib.sha256(r["quote"].encode()).hexdigest()
                    for r in batch)):
                candidates.append(name)
        if not candidates:
            continue
        document = candidates[0] if len(candidates) == 1 else None
        positions = defaultdict(list)
        for row in docs.get(document, []):
            positions[row["anchor"]].append(row)
        found = {}
        for anchor, digest in record["quotes"].items():
            matched = positions[anchor]
            if len(matched) == 1 and hashlib.sha256(matched[0]["quote"].encode()).hexdigest() == digest:
                found[anchor] = matched[0]
        for kind, dest in (("items", items), ("issues", issues)):
            for task in record[kind]:
                hits = [found[k] for k in task["anchors"] if k in found]
                for row in hits:
                    cite(row, "复核台账原文")
                missing = [k for k in task["anchors"] if k not in found]
                dest.append(dict(task, document=document or "对应卷宗不唯一", missing=missing,
                                 refs=[r["ref_id"] for r in hits],
                                 status="原文待核" if missing else "原文已对齐"))
    return dict(items=items, issues=issues, additions=added)


def reconcile_issues(tracked, issue_map, facts):
    props = {p["prop_id"]: p for p in issue_map["propositions"]}
    anchors = {r["ref_id"]: r["anchor"] for r in facts["refs"]}
    for task in tracked:
        same = []
        for issue in issue_map["issues"]:
            related = {anchors.get(props[k]["ref"]) for k in issue["prop_ids"]
                       if props[k]["predicate"] == task["predicate"]}
            if (issue["title"] in (task["title"], task["previous_title"]) or
                    (not task["missing"] and set(task["key_anchors"]) <= related)):
                same.append(issue["issue_id"])
        task["restored"] = len(same) != 1
        task["board_id"] = task["id"] if task["restored"] else same[0]
