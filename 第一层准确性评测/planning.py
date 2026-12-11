"""第一层只编排受支持的本机操作。校验以本案目录为准，评分另用独立标注。"""
from collections import Counter, defaultdict, deque


OPS = {"extract_document", "flag_unreadable", "compose_overview"}
SUMMARY = ("compose_overview", None)


def _index_spans(spans):
    # 只发送定位与可读标志。材料的正文、金标和第二层结果均不进入规划请求。
    return [{"ref": s["ref"], "kind": s["kind"], "readable": bool(s["text"].strip())}
            for s in spans]


def build_request(case):
    materials = {}
    for unit in case["units"]:
        materials.setdefault(unit["document"], []).append({
            "context": _index_spans(unit["context"]), "body": _index_spans(unit["body"])})
    return {
        "case_id": case["id"], "case_type": case["type"],
        "goal": "安排第二层逐件抽取证据数据，汇总人物、时间、地点和有出处的事件简述，并保留待核位置。",
        "materials": [{"document": name, "units": units} for name, units in materials.items()],
    }


def _required_scopes(case):
    # 抽取任务按整份材料绑定，refs=[] 是“该材料全部可读单元”的固定含义。
    # 待核任务列出问题单元的正文锚点，第二层仍能定位同材料中的正常部分。
    required = {SUMMARY: frozenset()}
    for material in build_request(case)["materials"]:
        doc = material["document"]
        for unit in material["units"]:
            if unit["body"] and all(s["readable"] for s in unit["body"] + unit["context"]):
                required[("extract_document", doc)] = frozenset()
            else:
                key = ("flag_unreadable", doc)
                required[key] = required.get(key, frozenset()).union(s["ref"] for s in unit["body"])
    return required


def _topological(tasks, errors):
    # 同批次任务的排列及模型选用的 id 不计入正确性。这里只执行无环且覆盖完整的图。
    by_id = {}
    for task in tasks:
        if task["id"] in by_id:
            errors.append({"code": "duplicate_id", "detail": task["id"]})
            return []
        by_id[task["id"]] = task
    children = defaultdict(list)
    indegree = {}
    missing = set()
    for task in tasks:
        deps = set(task["depends_on"])
        missing.update(deps - by_id.keys())
        indegree[task["id"]] = len(deps)
        for parent in deps:
            children[parent].append(task["id"])
    if missing:
        errors.append({"code": "unknown_dependency", "detail": sorted(missing)})
        return []
    queue = deque(key for key in by_id if indegree[key] == 0)
    order = []
    while queue:
        key = queue.popleft()
        order.append(by_id[key])
        for child in children[key]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(order) != len(tasks):
        errors.append({"code": "dependency_cycle", "detail": sorted(k for k, v in indegree.items() if v)})
        return []
    # 在有向无环图中，汇总是唯一终点，即表示每个工作任务都是汇总的直接或间接前置。
    for task in tasks:
        if task["op"] == "compose_overview" and children[task["id"]]:
            errors.append({"code": "summary_has_successor", "detail": task["id"]})
        elif task["op"] != "compose_overview" and not children[task["id"]]:
            errors.append({"code": "missing_dependency", "detail": task["id"]})
    return order


def _string_list(value):
    return (isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
            and len(value) == len(set(value)))


def _typed_task(t):
    return (isinstance(t, dict) and set(t) == {"id", "op", "document", "refs", "depends_on"}
            and isinstance(t["id"], str) and bool(t["id"].strip()) and isinstance(t["op"], str)
            and (t["document"] is None or isinstance(t["document"], str))
            and _string_list(t["refs"]) and _string_list(t["depends_on"]))


def inspect_plan(case, raw, expected=None):
    """raw 是模型解码后的 JSON，expected 只在评测时传入，绝不决定能否执行。"""
    errors = []
    is_obj = isinstance(raw, dict)
    raw_tasks = raw.get("tasks") if is_obj else None
    if not is_obj or set(raw) != {"case_id", "tasks"} or not isinstance(raw_tasks, list):
        errors.append({"code": "invalid_format", "detail": "需要 case_id 和 tasks 列表"})
    same_case = is_obj and raw.get("case_id") == case["id"]
    if not same_case:
        errors.append({"code": "wrong_case", "detail": case["id"]})
    items = raw_tasks if isinstance(raw_tasks, list) else []
    tasks, observed = [], Counter()
    required = _required_scopes(case)
    for i, task in enumerate(items):
        if not _typed_task(task):
            errors.append({"code": "invalid_task", "detail": i})
            continue
        tasks.append(task)
        op, doc = task["op"], task["document"]
        key = (op, doc)
        refs = frozenset(task["refs"])
        observed[(op, doc, refs)] += 1
        if op not in OPS:
            errors.append({"code": "unknown_operation", "detail": op})
        elif key not in required:
            errors.append({"code": "unexpected_task", "detail": [op, doc]})
        elif refs != required[key]:
            errors.append({"code": "scope_mismatch", "detail": {
                "operation": op, "document": doc, "missing_refs": sorted(required[key] - refs),
                "unexpected_refs": sorted(refs - required[key])}})
    counts = Counter((task["op"], task["document"]) for task in tasks)
    for (op, doc) in required:
        if counts[(op, doc)] == 0:
            errors.append({"code": "missing_task", "detail": [op, doc]})
        elif counts[(op, doc)] > 1:
            errors.append({"code": "duplicate_task", "detail": [op, doc]})
    ordered = _topological(tasks, errors)
    doc_order = []
    if not errors:
        for t in ordered:
            doc = t["document"]
            if (t["op"] == "extract_document" or
                    (t["op"] == "flag_unreadable" and ("extract_document", doc) not in required)):
                doc_order.append(doc)
    result = {"valid": not errors, "errors": errors, "document_order": doc_order,
              "tasks": tasks, "score": None}
    if expected is not None:
        gold = Counter((t["op"], t["document"], frozenset(t["refs"])) for t in expected["tasks"])
        hits = sum((observed & gold).values()) if same_case else 0
        n, k = len(items), sum(gold.values())
        result["score"] = {"matched": hits, "predicted": n, "expected": k,
                           "precision": hits / n if n else None, "recall": hits / k if k else None,
                           "f1": 2 * hits / (n + k) if n + k else None,
                           "exact": not errors and hits == n == k}
    return result
