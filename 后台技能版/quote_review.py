"""核验逐字引文。在同一上传文件与文书分隔范围内追踪位置。"""
import re


def document_scopes(rows):
    scopes = {}
    current = {}
    for row in rows:
        name = row["document"]
        heading = re.sub(r"\s", "", row["quote"])
        if re.fullmatch(r"(?:民事|刑事)?(?:起诉状|反诉状|答辩状)|(?:原告|被告)?举证证据清单|送达回证|(?:原告|被告)?证据[一二三四五六七八九十百\d]+", heading):
            current[name] = row["ref_id"]
        scopes[row["ref_id"]] = (name, current.get(name))
    return scopes


def verify_batch(candidates, batch, rows, scopes, repair, offset=0):
    by_id = {r["ref_id"]: r for r in batch}
    accepted, pending, changes = [], [], []
    retry = []

    def accept(item, row, quote):
        start = row["quote"].find(quote)
        unique = row["quote"].find(quote, start + 1) == -1
        accepted.append(dict(item, ref=row["ref_id"], quote=quote, document=row["document"],
                             anchor=row["anchor"], start=start if unique else None,
                             end=start+len(quote) if unique else None))

    for index, item in enumerate(candidates, offset + 1):
        data = item if isinstance(item, dict) else {}
        ref = data.get("ref")
        row = by_id.get(ref) if isinstance(ref, str) else None
        quote = data.get("quote")
        locations = []
        reason = ""
        if not all(isinstance(data.get(k), str) and data[k].strip() for k in ("field","why","quote")) or "value" not in data:
            reason = "摘录缺少字段、值、逐字引文或理由"
        elif row and quote in row["quote"]:
            accept(data, row, quote)
            continue
        else:
            batch_scopes = {scopes[r["ref_id"]] for r in batch}
            span = re.fullmatch(r"(R\d+)\s*[-–—至~～]\s*(R\d+)", ref.strip()) if isinstance(ref,str) else None
            possible = {scopes[ref]} if isinstance(ref,str) and ref in scopes else set()
            search_rows = rows
            if span and all(key in by_id for key in span.groups()):
                keys = list(by_id)
                start, end = (keys.index(key) for key in span.groups())
                search_rows = batch[start:end + 1]
                if start <= end and len({scopes[r["ref_id"]] for r in search_rows}) == 1:
                    possible = {scopes[span[1]]}
            possible &= batch_scopes
            matches = [r for r in search_rows if scopes[r["ref_id"]] in possible and quote in r["quote"]]
            # 没有可识别的卷内文书边界时，只接受原位置，不猜测跨段出处。
            if len(possible)==1 and next(iter(possible))[1] and len(matches)==1 and matches[0]["quote"].find(quote,matches[0]["quote"].find(quote)+1)<0:
                match = matches[0]
                accept(data, match, quote)
                changes.append({"id":index, "old_ref":ref, "ref":match["ref_id"], "quote":quote})
                continue
            locations=[{k:r[k] for k in ("document","anchor","ref_id","quote")} for r in matches]
            reason = ("原编号属于另一文书" if not possible else "引文位置或文书边界不唯一" if matches else
                      "引文与所指原文不逐字相符" if row else "找不到所指原文编号")
        entry = {"id":f"skill-quote-{index}", "candidate":item, "reason":reason,
                 "document":row["document"] if row else (batch[0]["document"] if len({r["document"] for r in batch})==1 else ""),
                 "ref":row["ref_id"] if row else None, "anchor":row["anchor"] if row else None,
                 "original":row["quote"] if row else None,
                 "possible_locations":locations,
                 "field":data.get("field"),
                 "input_refs":[r["ref_id"] for r in batch] if not row else [row["ref_id"]],
                 "attempts":[]}
        if row and reason=="引文与所指原文不逐字相符":
            retry.append((entry,data,row))
        else:
            pending.append(entry)

    # 每次仅发回仍失败的条目，修复只能选取原报位置内的原话。
    # 不允许改变数字、否定词或事实命题；有实质差异的改写留给人工核对。
    for _ in range(2):
        if not retry:
            break
        requests = [{"id":e["id"], "candidate":data, "original":row["quote"]} for e,data,row in retry]
        fixed = repair(requests)
        remaining = []
        for e,data,row in retry:
            q = fixed.get(e["id"])
            e["attempts"].append(q)
            if (isinstance(q,str) and q.strip() and q in row["quote"] and
                    "".join(q.split())=="".join(data["quote"].split())):
                accept(data,row,q)
                changes.append({"id":e["id"],"ref":row["ref_id"],"old_quote":data["quote"],"quote":q})
            else:
                remaining.append((e,data,row))
        retry = remaining
    pending.extend(e for e,_,_ in retry)
    return accepted,pending,changes
