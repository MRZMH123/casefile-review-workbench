"""在各个争点内部对读原文。只有定位与短引均能在本机核对的建议才写入看板。"""
from concurrent.futures import ThreadPoolExecutor


def assess(issues, numbered, complete, ask):
    def process(issue):
        selected = {numbered[n]["ref"]: n for n in issue["items"]}
        rows = dict(enumerate(selected.values(), 1))
        data = {"争点":issue["label"], "原文":[{"row":i,"text":numbered[n]["quote"]} for i,n in rows.items()]}
        def check(value):
            if not all(isinstance(value.get(k),list) for k in ("conflicts","tasks")):
                raise ValueError("conflicts 和 tasks 均须为数组")
        out = ask(complete,"对读同一争点的原文。仅记录同一主体、同一交易和同一口径下不能同时成立的陈述。"
                  "不同人的金额、分成口径差异或单纯缺乏印证均不足以建立矛盾对。"
                  "证据缺口可以提出具体补核任务。没有相应发现用空数组。原文行只使用输入的整数。"
                  "返回 JSON 对象，conflicts:[{a:行号,qa:从该行逐字短引,b:另一行号,qb:从另一行逐字短引,reason:不相容之处}]，"
                  "tasks:[{row:行号,quote:从该行逐字短引,what:要核查什么,why:用途,acceptance:验收标准}]。"
                  "短引取连续6到25字，不改写，不带省略号。",data,check)
        def anchored(entry, id_key, quote_key):
            raw=entry.get(id_key)
            if type(raw) is int or (isinstance(raw,str) and raw.isascii() and raw.isdigit()):
                n=rows.get(int(raw))
                quote=entry.get(quote_key)
                if n and isinstance(quote,str):
                    compact="".join(quote.split())
                    if len(compact)>=2 and compact in "".join(numbered[n]["quote"].split()):
                        return n
            return None
        conflicts, notes, tasks = [], {}, []
        skipped=0
        for pair in out["conflicts"]:
            if not isinstance(pair,dict):
                skipped+=1
                continue
            a,b = anchored(pair,"a","qa"),anchored(pair,"b","qb")
            reason=pair.get("reason")
            if not a or not b or a==b or not isinstance(reason,str) or not reason.strip():
                skipped+=1
                continue
            key=tuple(sorted((a,b)))
            if key not in notes:
                conflicts.append(key)
                notes[key]=reason
        for item in out["tasks"]:
            n=anchored(item,"row","quote") if isinstance(item,dict) else None
            if not n or not all(isinstance(item.get(k),str) and item[k].strip() for k in ("what","why","acceptance")):
                skipped+=1
                continue
            tasks.append(dict(ref=numbered[n]["ref"],what=item["what"],why=item["why"],acceptance=item["acceptance"]))
        return dict(conflicts=conflicts,tasks=tasks,conflict_notes=notes,unverified_candidates=skipped)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for issue, findings in zip(issues,pool.map(process,issues)):
            issue.update(findings)

