"""执行上传模块的五项诈骗审查规则；所有证据编号由本地分配。"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from 卷宗审查.case_store import database_path
from 卷宗审查.settings import MODEL
from ..meta_review import ask, require
from . import fraud_review as business
from .validation import phrase, technical, validate_finding
import re

PACKAGE = Path(__file__).resolve().parent


def original_quote(text, quote):
    if quote in text:
        return quote
    # PDF 视觉断行会在一个词中间插入空白。只在唯一匹配时回填原字符。
    compact = "".join(quote.split())
    if not compact:
        return None
    positions = [i for i, ch in enumerate(text) if not ch.isspace()]
    body = "".join(text[i] for i in positions)
    start = body.find(compact)
    if start < 0 or body.find(compact, start+1) >= 0:
        return None
    return text[positions[start]:positions[start+len(compact)-1]+1]


class FraudReview:
    def __init__(self, complete, index):
        self.complete = complete
        self.index = index
        graph = json.loads((PACKAGE / "ontology.jsonld").read_text(encoding="utf8"))["@graph"]
        self.nodes = {node["id"]: node for node in graph}
        self.warnings = []
        self.rule_checks = []

    def ask(self, stage, payload, field):
        skill = (PACKAGE / "skills" / ("fraud-" + stage) / "SKILL.md").read_text(encoding="utf8")
        if stage == "compare":
            skill += "\n逐个判断给定节点内的具体事实，同一主张合并列出引文编号，理由及三性说明简明。避免逐页重复同一判断。"
        signature = json.dumps([MODEL, skill, field, payload], ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(signature.encode()).hexdigest()
        cache = database_path().parent / "诈骗专项批次" / (digest + ".json")
        if cache.is_file():
            return json.loads(cache.read_text(encoding="utf8"))
        def check(value):
            require(isinstance(value.get(field), list), "返回数组 " + field)
        rows = ask(self.complete, skill, payload, check)[field]
        cache.parent.mkdir(parents=True, exist_ok=True)
        temp = cache.with_suffix("." + uuid4().hex + ".tmp")
        try:
            temp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
            temp.replace(cache)
        finally:
            temp.unlink(missing_ok=True)
        return rows

    def extract_batch(self, part):
        i, batch = part
        rows, seen, unresolved, warnings = [], set(), [], []
        sources = {rid:self.index[rid]["text"] for chunk in batch for rid,_,_ in chunk["body"]}
        payload = dict(nodes=list(self.nodes.values()), chunks=batch)
        def accept(item):
            if not isinstance(item,dict):
                return False
            quote, rid = item.get("quote"), item.get("rid")
            if not isinstance(quote,str) or not quote.strip():
                return False
            located = original_quote(sources[rid],quote) if isinstance(rid,str) and rid in sources else None
            if located is None:
                matches = [(r,hit) for r,s in sources.items() if (hit := original_quote(s,quote)) is not None]
                if len(matches) != 1:
                    return False
                rid, located = matches[0]
            quote = located
            if not isinstance(item.get("fact"),str) or not item["fact"].strip():
                return False
            if needs_check(item):
                return False
            linked = item.get("nodes")
            if not isinstance(linked,list):
                linked = []
            nodes = list(dict.fromkeys(n for n in linked if isinstance(n,str) and n in self.nodes))
            key = (rid,quote,item["fact"])
            if key in seen:
                return True
            seen.add(key)
            row = {k:str(item.get(k) or "") for k in ("fact","scope","speaker","role","material","kind","transaction_id")}
            for field in ("maker","provider","collector","party","event_time","amount","currency","event_actor","event_state"):
                value = phrase(item.get(field))
                row[field] = value if value and value in sources[rid] else ""
            submission = item.get("submission")
            if isinstance(submission,dict):
                side, cite = phrase(submission.get("side")), phrase(submission.get("quote"))
                if side in ("控方","辩方","原告方","被告方","申请方","其他提交方") and cite and cite in sources[rid]:
                    row["submission"] = dict(side=side,quote=cite)
            observations = item.get("quality_checks")
            row["quality_checks"] = {}
            if isinstance(observations, dict):
                for dimension in ("真实性","合法性","关联性"):
                    check = observations.get(dimension)
                    if isinstance(check,dict):
                        cite, note = phrase(check.get("quote")), phrase(check.get("note"))
                        if cite and cite in sources[rid] and note:
                            row["quality_checks"][dimension] = dict(quote=cite,note=note)
            if row["transaction_id"] not in quote:
                row["transaction_id"] = ""
            row.update(id="E"+str(len(rows)+1),rid=rid,quote=quote,nodes=nodes,
                       direction=item.get("direction") if item.get("direction") in ("支持","反驳","背景") else "背景")
            rows.append(row)
            return True
        try:
            response = self.ask("extract",payload,"items")
        except ValueError:
            # 长批的 JSON 可能被模型截断。按原行拆开重读，保留同一文件的上下文与编号。
            lines = [(chunk, line) for chunk in batch for line in chunk["body"]]
            if len(lines) < 2:
                raise
            middle = len(lines)//2
            recovered = [self.extract_batch((i, [dict(chunk, body=[line]) for chunk,line in half]))
                         for half in (lines[:middle], lines[middle:])]
            return tuple([entry for result in recovered for entry in result[k]] for k in range(3))
        def needs_check(r):
            # 仅把容易越过原文的归属或状态推论送回本分支核查。
            fact = phrase(r.get("fact")) if isinstance(r,dict) else ""
            quote = phrase(r.get("quote")) if isinstance(r,dict) else ""
            overreach = (re.search(r"实名|登记|开户|指令|拟付款|申请", quote)
                         and re.search(r"实际操作|本人发送|已到账|已交付|法院已排除", fact)
                         and fact not in quote)
            multiple_claims = len(re.findall(r"(?:称|表示|主张|辩称|陈述)(?:其|自己|已|只|并|未|没有)?", quote)) > 1 and len(re.findall(r"称|主张|表示|辩称",fact)) > 1
            return multiple_claims or overreach
        candidates = [r for r in response if not accept(r)]
        if candidates:
            numbered = {f"C{i}":r for i,r in enumerate(candidates,1)}
            try:
                repaired = self.ask("check",dict(candidates=numbered,chunks=batch,nodes=list(self.nodes)),"items")
            except ValueError as exc:
                repaired = []
                warnings.append(f"第 {i} 批局部核查调用未完成：{exc}")
            fixed = set()
            for r in repaired:
                cid = r.get("candidate_id") if isinstance(r,dict) else None
                if isinstance(cid,str) and cid in numbered and accept(r):
                    fixed.add(cid)
            for cid,r in numbered.items():
                if cid in fixed:
                    continue
                r = r if isinstance(r,dict) else {}
                rid = phrase(r.get("rid"))
                unresolved.append(dict(batch=i, fact=phrase(r.get("fact")), candidate_quote=phrase(r.get("quote")),
                                            rid=rid if rid in sources else "", first=next(iter(sources)), last=next(reversed(sources))))
            if len(fixed) < len(numbered):
                warnings.append(f"第 {i} 批有 {len(numbered)-len(fixed)} 项候选摘录需局部核对，详见候选清单。")
        if not response:
            warnings.append(f"第 {i} 批未提取命题，可在 S0 查看完整材料。")
        return rows, unresolved, warnings

    def map_evidence(self, rows):
        edges = []
        for offset in range(0,len(rows),12):
            part = rows[offset:offset+12]
            compact = [{k:r[k] for k in ("id","quote","fact","scope","kind","nodes","direction","semantic_units")} for r in part]
            payload = dict(nodes=list(self.nodes.values()),records=compact)
            mappings = self.ask("map",payload,"mappings")
            returned = {m["id"] for m in mappings if isinstance(m,dict) and isinstance(m.get("id"),str) and isinstance(m.get("links"),list)}
            missing = [row for row in compact if row["id"] not in returned]
            if missing:
                mappings += self.ask("map",dict(payload,records=missing),"mappings")
            allowed = {r["id"] for r in part}
            by_id = {}
            for m in mappings:
                if isinstance(m,dict) and isinstance(m.get("id"),str) and m["id"] in allowed and isinstance(m.get("links"),list):
                    valid = [v for v in m["links"] if isinstance(v,dict) and isinstance(v.get("node"),str) and v["node"] in self.nodes
                             and v.get("direction") in ("支持","反驳","背景") and isinstance(v.get("reason"),str) and v["reason"].strip()]
                    if valid or not m["links"]:
                        by_id[m["id"]] = valid
            for r in part:
                links = by_id.get(r["id"])
                if links is None:
                    links = [dict(node=n,direction="背景",reason="映射未返回完整依据，保留初选节点供对照。") for n in r["nodes"]]
                    self.warnings.append(r["id"]+" 映射不完整，原摘录保留。")
                dedup = {v["node"]:v for v in links}
                for n,v in dedup.items():
                    edges.append(dict(evidence=r["id"],rid=r["rid"],feature=r["fact"],node=n,
                                      direction=v["direction"],reason=v["reason"], verified_mapping=links is not None and r["id"] in by_id))
        return edges

    def plan_actions(self, findings):
        planned = [dict(node=f["node"],scope=f["scope"],proposition=f["proposition"],issue=f["issue"],basis=f["basis"],against=f["against"],trigger=f["trigger"],
                        action=f["action"] or self.nodes[f["node"]]["action"],acceptance=f["acceptance"] or "记录复核结果及原文。",
                        kind="卷内复核" if f["verdict"]=="技术未判定" else "核对建议") for f in findings if f["issue"]!="无"]
        for offset in range(0,len(planned),35):
            batch = {"Q"+str(i+1):a for i,a in enumerate(planned[offset:offset+35],offset)}
            eligible = {k:a for k,a in batch.items() if a["issue"] != "判断待复核"}
            suggestions = self.ask("action",dict(issues=eligible),"actions") if eligible else []
            for v in suggestions:
                if not isinstance(v,dict) or not isinstance(v.get("id"),str) or v["id"] not in eligible:
                    continue
                if v.get("kind") in ("卷内复核","待补充") and all(isinstance(v.get(k),str) and v[k].strip() for k in ("action","acceptance")):
                    batch[v["id"]].update({k:v[k] for k in ("kind","action","acceptance")})
        return planned

    def compare(self, rows, edges):
        findings = []
        lookup = {r["id"]:r for r in rows}
        for node_id in self.nodes:
            part = [dict(lookup[e["evidence"]],direction=e["direction"],nodes=[node_id]) for e in edges if e["node"]==node_id]
            if not part:
                initial = [r["id"] for r in rows if node_id in r["nodes"]]
                initial = list(dict.fromkeys(initial + self.nodes[node_id].get("anchors",[])))
                if initial:
                    findings.append(technical(node_id,self.nodes[node_id]["label"],initial,"摘录曾关联本项，但正式映射未覆盖。请对照初选材料。"))
                continue
            allowed = {r["id"]:r for r in part}
            payload = dict(nodes=[self.nodes[node_id]],evidence=[{k:r[k] for k in
                           ("id","rid","scope","fact","quote","material","direction","kind","transaction_id")} for r in part])
            checks = []
            for rule in self.nodes[node_id].get("rules",[]):
                if rule=="transaction-reference":
                    for tid,ids in business.transactions(part).items():
                        if len(ids)>1:
                            checks.append(dict(rule=rule,evidence=ids,reason="相同交易标识 "+tid+"，不能按摘录条数累加金额。"))
                elif rule=="source-scope":
                    same = defaultdict(list)
                    for r in part:
                        same[r["rid"]].append(r["id"])
                    checks.extend(dict(rule=rule,evidence=ids,reason="同一原文位置的多个命题，核对是否独立印证。")
                                  for ids in same.values() if len(ids)>1)
            payload["procedural_mentions"] = [dict(marker=m["marker"],rid=m["ref"],
                                                       text=self.index[m["ref"]]["text"][:240])
                                                  for m in business.stage_context(self.index)]
            payload["source_checks"] = checks
            self.rule_checks.extend(dict(c,node=node_id) for c in checks)
            try:
                raw = self.ask("compare",payload,"findings")
            except ValueError as exc:
                self.warnings.append(f"{node_id} 比对未完成：{exc}")
                raw = []
            checked = []
            retry = []
            for item in raw:
                finding = validate_finding(item,node_id,allowed)
                if not finding:
                    continue
                checked.append(finding)
                if finding["verdict"]=="技术未判定" or finding["issue"]=="证据冲突":
                    retry.append((len(checked)-1,item))
            if retry:
                audit = dict(payload,review_candidates=[item for _,item in retry],
                             instruction="只逐条复核所列候选。按候选顺序在每个 finding 附 candidate_index（从1起）。核实正反方向、同次事件、不可共存的事实，以及每份材料能证明的范围；仅有一张部分签收单并不否定另有交付。")
                try:
                    revised = self.ask("compare",audit,"findings")
                except ValueError:
                    revised = []
                for item in revised:
                    idx = item.get("candidate_index") if isinstance(item,dict) else None
                    if type(idx) is int and 1 <= idx <= len(retry):
                        replacement = validate_finding(item,node_id,allowed)
                        if replacement and replacement["verdict"] != "技术未判定":
                            checked[retry[idx-1][0]] = replacement
            checked = [business.check_attribution(f,allowed) for f in checked]
            findings.extend(checked or [technical(node_id,self.nodes[node_id]["label"],list(allowed),
                                                "已定位材料，本次比对没有返回可回查的判断。")])
        return findings

