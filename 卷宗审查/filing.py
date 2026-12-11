"""从文书编目和当事人角色取提交方，供证据看板按争点展示。"""
import re
from collections import defaultdict


ROLE = {"原告": "plaintiff", "被告": "defendant"}


def document_filings(facts):
    names = defaultdict(set)
    for party in facts.get("parties", []):
        roles = party.get("procedural_roles") or []
        if isinstance(roles, str):
            roles = [roles]
        main_roles=set()
        for role in roles:
            match=re.fullmatch(r"(原告|被告)(?:第?[一二三四五六七八九十百\d]+)?",str(role).strip())
            if match:
                main_roles.add(ROLE[match[1]])
        for name in party.get("names", []):
            if isinstance(name, dict) and isinstance(name.get("value"), str):
                names[name["value"].strip()].update(main_roles)

    def identify(submitter):
        if not isinstance(submitter, str) or not submitter.strip():
            return []
        parts = re.split(r"[、,，；;]", submitter.strip())
        result = set()
        for part in parts:
            token = part.strip()
            if token in ROLE:
                result.add(ROLE[token])
                continue
            matches = names.get(token, set())
            if len(matches) != 1:
                explicit = re.fullmatch(r"(原告|被告)[：:\s]*(.+)", token)
                if explicit and ROLE[explicit[1]] in names.get(explicit[2], set()):
                    matches = {ROLE[explicit[1]]}
                else:
                    return []
            result.update(matches)
        return sorted(result)

    return {d["doc_id"]: {"parties": identify(d.get("submitter")), "document": d.get("name",""),
                           "submitter": d.get("submitter") or ""} for d in facts.get("documents", [])}


def filing_sources(saved):
    audit = saved.get("evidence_audit") or {}
    facts = audit.get("facts") or {}
    docs = document_filings(facts)
    from 后台技能版.case_router import CATEGORIZED_SKILLS
    if audit.get("skill") in CATEGORIZED_SKILLS:
        for doc in facts.get("documents", []):
            if doc.get("group"):
                docs[doc["doc_id"]].update(doc_id=doc["doc_id"],source_group=doc["group"], start_anchor=doc["start_anchor"],
                      issuer=doc.get("issuer",""),speaker=doc.get("speaker",""))
    refs = {(r["document"], r["anchor"]): docs[r["doc_id"]] for r in facts.get("refs", [])
            if r.get("doc_id") in docs}
    if audit.get("skill") in CATEGORIZED_SKILLS:
        for r in facts.get("refs", []):
            if r.get("navigation"):
                refs[r["document"],r["anchor"]] = dict(navigation=r["navigation"],parties=[])
    locations = {}
    overrides = saved["board"].get("filing_overrides", {})
    reports = set(audit.get("report_sources", []))
    for eid, source in saved["board"]["evidence"].items():
        entry = dict(refs.get((source["document"], source["ref"]), {}))
        if source["document"] in reports:
            entry.update(parties=[], secondary=True)
        if eid in overrides:
            role = overrides[eid]
            entry.update(parties=[role] if role in ROLE.values() else [], manual=True)
        if entry:
            locations[eid] = entry
    return locations
