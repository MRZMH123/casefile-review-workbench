"""第三层：按具体待证事实组织证据。面向界面输出四列、本案原文标记及修正历史。

一张卡的键是 (issue_id, evidence_id)。同一份材料可以与多个事实有不同的证明关系。
support/oppose 描述证明方向，conflict/review 描述疑点，两种属性可以同时存在。
证据的真实、合法或应否采信仍由审查人员判断。
"""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4


# COLUMNS 将四个列名映射到界面中文名称；DIRECTIONS 列出证明方向，unknown 表示方向待定。
COLUMNS = {
    "support": "支持当前主张",
    "oppose": "支持相反主张",
    "conflict": "材料之间有冲突",
    "review": "来源或程序待核",
}
DIRECTIONS = ("support", "oppose", "unknown")


def _declarative(text, fallback):
    """只让界面说明使用陈述语气。逐字引文单独保留，包括笔录中的问句。"""
    # text 是待展示的候选说明；fallback 是缺少陈述式说明时的固定文案。
    if not isinstance(text, str) or not text.strip():
        return fallback
    text = text.strip()
    if any(token in text for token in ("?", "？", "是否", "能否", "有无", "如何", "为什么", "什么", "哪里", "哪一", "何时", "谁")):
        return fallback
    return fallback if text.rstrip("。！").endswith(("吗", "么", "呢")) else text


def _text(value, field):
    # value 是待检查的字段值，field 是出错时显示的字段名称。
    if not isinstance(value, str) or not value.strip():
        raise ValueError(field + " 需要非空文本")
    return value


def _peers(values):
    # values 是全部冲突对端的证据编号，v 是其中一个编号。
    if not isinstance(values, (list, tuple)):
        raise ValueError("冲突材料应使用证据 ID 列表")
    return list(dict.fromkeys(_text(v, "冲突证据 ID") for v in values))


def _card(board, cards, issue_id, evidence_id):
    """证据 ID 只能由第二层提供。给另一端补卡时使用中立方向，不推断立场。"""
    # board 是本案看板，cards 是正在构建的卡片索引。issue_id 指待证事实，evidence_id 指一处原文。
    # evidence 是从证据台账取出的单条原文记录，case_id 是案件编号。
    if issue_id not in board["issues"]:
        raise ValueError("待证事实不在本案：" + str(issue_id))
    evidence = board["evidence"].get(evidence_id)
    if not evidence or evidence.get("case_id") != board["case_id"]:
        raise ValueError("证据不在本案：" + str(evidence_id))
    # document 是材料名，ref 是材料内的页段编号，quote 是逐字原文。
    for field in ("document", "ref", "quote"):
        _text(evidence.get(field), field)
    key = (issue_id, evidence_id)
    # key 是“争点编号、证据编号”组成的卡片键；direction 是证明方向，reason 是归列理由。
    # conflicts_with 存相冲突的证据编号，concern 存来源或程序疑点标记。
    # source_id 是同源组编号。原件与复制件可有不同 evidence_id，却共用同一个 source_id。
    if key not in cards:
        cards[key] = {"issue_id": issue_id, "evidence_id": evidence_id, "direction": "unknown",
                      "conflicts_with": [], "concern": "", "reason": "",
                      "source_id": board["source_ids"].get(evidence_id, evidence_id)}
    return cards[key]


def _link(board, cards, card, peer_id):
    # card 是当前卡片，peer_id 是同一争点下与它冲突的证据编号，peer 是相应的对端卡片。
    if peer_id == card["evidence_id"]:
        raise ValueError("冲突需要两个不同的原文位置")
    peer = _card(board, cards, card["issue_id"], peer_id)
    # 建立双向边。法官从任一原文点进，都能看到另一处材料。
    # start 是本次写入关系的起点卡片，end 是它将指向的卡片。
    for start, end in ((card, peer), (peer, card)):
        if end["evidence_id"] not in start["conflicts_with"]:
            start["conflicts_with"].append(end["evidence_id"])


def _clear_conflict(cards, card):
    # peer_id、peer 依次取出每条冲突关系的对端编号和卡片，便于同时移除两端的记录。
    for peer_id in card["conflicts_with"]:
        peer = cards[(card["issue_id"], peer_id)]
        peer["conflicts_with"].remove(card["evidence_id"])
    card["conflicts_with"] = []


def _apply_reassignment(board, cards, move):
    """改动的是争点与原文的关联。旧争点的冲突属于旧关系，不能随流水搬过去。"""
    # move 是改挂操作。old_issue 和 new_issue 是原、目标争点编号；eid 是 evidence_id 的简写。
    # assigned_direction 是此次人工操作确定的目标方向，carry_concern 表示是否带入来源疑点。
    old_issue, new_issue, eid = move["issue_id"], move["to_issue_id"], move["evidence_id"]
    if old_issue == new_issue or move["assigned_direction"] not in DIRECTIONS:
        raise ValueError("需要两个不同的争点和有效的目标方向")
    if not isinstance(move["carry_concern"], bool):
        raise ValueError("来源疑点必须明确标记")
    # 重新读卷后，模型可能不再建议原来的卡片。仍应从保存的人工记录恢复目标归属。
    # old 是源卡，new 是目标卡；before 与 destination_before 分别保存两张卡改挂前的状态。
    old = _card(board, cards, old_issue, eid)
    before = deepcopy(old)
    destination_before = deepcopy(cards.get((new_issue, eid)))
    new = _card(board, cards, new_issue, eid)
    _clear_conflict(cards, old)
    del cards[(old_issue, eid)]
    # 采用人工操作发生时记录的方向，防止下一次模型重新归类悄悄改写结果。
    # 目标卡片自己的冲突关系与来源疑点均保留。来源疑点随同一原始材料带入。
    new["direction"] = move["assigned_direction"]
    if move["carry_concern"]:
        new["concern"] = COLUMNS["review"]
    new["reason"] = move["reason"]
    board["history"].append({"move_id": move["move_id"], "operation": "reassign",
                             "reviewer": move["reviewer"], "at": move["at"],
                             "reason": move["reason"], "before": before,
                             "destination_before": destination_before, "after": deepcopy(new)})


def _apply_move(board, cards, move, seen):
    """重放一条人工操作。move_id 是幂等键，便于保存后恢复或请求重试。"""
    # seen 按 move_id（操作编号）保存已应用的操作。reviewer、reason 分别记录复核人和理由。
    # operation 表示操作类型，reassign 表示改挂争点；at 是操作时间，before/after 是前后状态。
    if move["case_id"] != board["case_id"]:
        raise ValueError("人工换队记录属于其他案件")
    move_id = _text(move["move_id"], "move_id")
    if move_id in seen:
        if seen[move_id] != move:
            raise ValueError("同一 move_id 对应了不同的修正记录")
        return
    _text(move["reviewer"], "复核人")
    _text(move["reason"], "修改理由")
    if move.get("operation") == "reassign":
        _apply_reassignment(board, cards, move)
        seen[move_id] = move
        board["moves"].append(deepcopy(move))
        return
    # target 取 column（目标列或调整动作），origin 取 from_column（拖出卡片的原列）。
    # clear_conflict 表示解除冲突，clear_review 表示清除来源或程序待核标记。
    target = move["column"]
    origin = move.get("from_column")
    if target in ("defendant", "plaintiff", "unattributed"):
        if origin is not None or move.get("peers"):
            raise ValueError("提交方归属单独核定")
        card = _card(board, cards, move["issue_id"], move["evidence_id"])
        eid = card["evidence_id"]
        overrides = dict(board.get("filing_overrides", {}))
        before = overrides.get(eid)
        overrides[eid] = target
        board["filing_overrides"] = overrides
        board["history"].append({"operation":"filing_party", "move_id":move_id, "reviewer":move["reviewer"],
                                 "at":move["at"], "reason":move["reason"], "evidence_id":eid,
                                 "before":before, "after":target})
        seen[move_id] = move
        board["moves"].append(deepcopy(move))
        return
    if origin is not None and origin not in COLUMNS:
        raise ValueError("未知的来源列")
    if target not in (*COLUMNS, "unknown", "clear_conflict", "clear_review"):
        raise ValueError("未知的目标列")
    # peers 是本次要和当前卡片并排对照的其他证据编号。
    peers = _peers(move.get("peers", []))
    if (target == "conflict") != bool(peers):
        raise ValueError("仅进入冲突列时需要提供对照证据 ID")
    card = _card(board, cards, move["issue_id"], move["evidence_id"])
    before = deepcopy(card)

    # 普通设置只改变一种属性。实际从某列拖走时，显式传入 from_column，
    # 例如从错误的冲突列拖向支持列，会同时摘掉该卡原来的冲突关系。
    if origin != target:
        if origin == "conflict":
            _clear_conflict(cards, card)
        elif origin == "review":
            card["concern"] = ""
        elif origin in DIRECTIONS and card["direction"] == origin:
            card["direction"] = "unknown"
    if target in DIRECTIONS:
        card["direction"] = target
    elif target == "conflict":
        _clear_conflict(cards, card)
        for peer_id in peers:
            _link(board, cards, card, peer_id)
    elif target == "clear_conflict":
        _clear_conflict(cards, card)
    elif target == "review":
        card["concern"] = COLUMNS["review"]
    elif target == "clear_review":
        card["concern"] = ""
    card["reason"] = move["reason"]
    seen[move_id] = move
    board["moves"].append(deepcopy(move))
    board["history"].append({"move_id": move_id, "reviewer": move["reviewer"],
                             "at": move["at"], "reason": move["reason"],
                             "before": before, "after": deepcopy(card)})


def _finish(board, cards):
    """列只保存卡片键。点击卡片再用 evidence_id 找第二层提供的原文。"""
    # columns 按列名 name 存卡片键；unassigned 存尚未归列的卡片键，markers 存需标在原文处的疑点。
    columns = {name: [] for name in COLUMNS}
    unassigned, markers = [], []
    for (issue_id, eid), card in cards.items():
        key = {"issue_id": issue_id, "evidence_id": eid}
        direction = card["direction"]
        if direction != "unknown":
            columns[direction].append(key.copy())
        if direction == "unknown" and not card["conflicts_with"] and not card["concern"]:
            unassigned.append(key.copy())
        # source 是这张卡对应的原文记录；column 是疑点所在列，active 有值时显示标记。
        # 标记中的 label 是界面文字，document/ref 用于定位，peers 用于跳转到冲突对端。
        source = board["evidence"][eid]
        for column, active in (("conflict", card["conflicts_with"]), ("review", card["concern"])):
            if active:
                columns[column].append(key.copy())
                # UI 展示固定陈述标签，原卷内的问句可以作为原文保留，候选自由文本仅供查阅。
                markers.append(dict(key, label=COLUMNS[column], document=source["document"],
                                    ref=source["ref"], peers=list(card["conflicts_with"]) if column == "conflict" else []))
    board.update(cards=list(cards.values()), columns=columns, markers=markers, unassigned=unassigned)
    return board


def build_board(layer2, issues, proposals=(), *, moves=()):
    """从第二层输出和争点生成看板，然后按保存顺序重放人工修正。

    issues 的每项必填 id、label，可附补证提示 supplement。
    proposals 可以是字典序列或函数 provider(layer2, issues)，供调用方注入模型建议。
    每项必填 case_id、issue_id、evidence_id。可选 direction、conflicts_with、
    concern、reason、source_id。source_id 标记有出处的同源摘录或副本。
    一项争点可以没有卡片，第四层仍能检查其证据缺口。
    """
    # layer2 是第二层输出，issues 是待证事实集合，proposals 是候选证明关系或生成它们的函数。
    # moves 是按顺序保存的人工操作。issue_list 保留争点次序，issue_map 按争点编号查找。
    # issue 是一项待证事实，其 id 是争点编号，label 是名称，supplement 是补证方向。
    case_id = _text(layer2["case_id"], "case_id")
    issue_list = list(issues)
    issue_map = {}
    for issue in issue_list:
        key = _text(issue["id"], "争点 ID")
        _text(issue["label"], "争点名称")
        if key in issue_map:
            raise ValueError("争点 ID 重复：" + key)
        issue_map[key] = dict(issue)
    # suggestions 是实际得到的候选列表，row 是其中一条；此处 evidence 指整份证据台账。
    # source_ids 按证据编号查同源组；eid 是单条证据编号，group 是其所属来源组编号。
    suggestions = list(proposals(layer2, issue_list) if callable(proposals) else proposals)
    evidence = layer2["evidence"]
    source_ids = {}
    # 同一原页在多个争点中保持同一来源分组；没有分组依据时使用证据本身的 ID。
    for row in suggestions:
        if row.get("case_id") != case_id:
            raise ValueError("候选关系缺少当前案件标识，或属于其他案件")
        if row.get("source_id") is not None:
            eid = _text(row["evidence_id"], "证据 ID")
            group = _text(row["source_id"], "来源组 ID")
            if source_ids.setdefault(eid, group) != group:
                raise ValueError("同一证据的来源分组不一致")
    # case_type 是案由；history 保存每次变更的前后状态，moves 保存可重放的操作记录。
    board = {"case_id": case_id, "case_type": layer2["case_type"], "issues": issue_map,
             "evidence": evidence, "source_ids": source_ids, "history": [], "moves": []}
    # explicit 只记录候选列表明确给出的卡片键，用来发现重复提交的关系。
    cards, explicit = {}, set()
    for row in suggestions:
        key = (row["issue_id"], row["evidence_id"])
        if key in explicit:
            raise ValueError("同一争点、同一证据有多条候选，请先合并其方向和疑点")
        explicit.add(key)
        card = _card(board, cards, *key)
        direction = row.get("direction", "unknown")
        if direction not in DIRECTIONS:
            raise ValueError("证明方向应为 support、oppose 或 unknown")
        card["direction"] = direction
        if row.get("reason"):
            card["reason"] = _declarative(row["reason"], "该材料与待证事实的关系待复核。")
        if row.get("concern"):
            card["concern"] = COLUMNS["review"]
            # candidate_note 是卡片上展示的陈述式说明；原卷引文始终单独保存在台账内。
            card["candidate_note"] = _declarative(row["concern"], "材料来源或形成程序待核。")
        for peer in _peers(row.get("conflicts_with", [])):
            _link(board, cards, card, peer)
    seen = {}
    for move in moves:
        _apply_move(board, cards, move, seen)
    return _finish(board, cards)


def move_card(board, issue_id, evidence_id, column, *, reviewer, reason, peers=(),
              from_column=None, case_id=None, move_id=None):
    """返回调整后的独立看板。将返回值的 moves 保存后，可随下次 build_board 重放。

    column 可用四个列名，或 unknown、clear_conflict、clear_review。
    peers 只在进入冲突列时提供。from_column 指定拖动来源；不传即保留其他属性。
    重试同一次请求可使用相同 move_id。原页和既有人工历史均保留。
    """
    # board 是原看板，issue_id、evidence_id 一起定位卡片；column 是目标列，from_column 是原列。
    # reviewer 是复核人，reason 是换列理由，peers 是冲突对端编号，case_id 是本案编号。
    # updated 是承接本次操作的新看板。下文 c 表示一张卡片，m 表示一条已保存的人工操作。
    updated = dict(board, history=list(board["history"]), moves=list(board["moves"]))
    cards = {(c["issue_id"], c["evidence_id"]): deepcopy(c) for c in board["cards"]}
    seen = {m["move_id"]: m for m in updated["moves"]}
    # identity 是本次采用的操作编号，timestamp 是写入操作记录的时间。
    identity = move_id if move_id is not None else uuid4().hex
    # 重试沿用首次操作的时间，使重复操作可按完整内容核对。
    timestamp = seen[identity]["at"] if identity in seen else datetime.now(timezone.utc).isoformat()
    move = {"case_id": case_id if case_id is not None else board["case_id"],
            "issue_id": issue_id, "evidence_id": evidence_id, "column": column,
            "reviewer": reviewer, "reason": reason, "peers": _peers(peers),
            "from_column": from_column, "move_id": identity, "at": timestamp}
    _apply_move(updated, cards, move, seen)
    return _finish(updated, cards)


def reassign_card(board, issue_id, evidence_id, to_issue_id, *, reviewer, reason, move_id=None):
    """将同一原文由一个争点改挂到另一个争点，例如把一笔流水从一月借款移至三月借款。

    若目标已有此证据，只保留一张卡，并采用已有目标卡的证明方向（含方向未知）。
    若目标尚无此证据，则沿用被移动卡片的方向。人工可随后用 move_card 改证明方向。
    原争点涉及这张卡的双向冲突全部解除；保留证据 ID、来源定位和修改理由。
    """
    # issue_id 是原争点编号，to_issue_id 是目标争点编号，两者共用同一个 evidence_id（证据编号）。
    # identity 为实际采用的 move_id（操作编号），reviewer 和 reason 是复核人及改挂理由。
    identity = move_id if move_id is not None else uuid4().hex
    move = {"operation": "reassign", "case_id": board["case_id"], "issue_id": issue_id,
            "to_issue_id": to_issue_id, "evidence_id": evidence_id, "reviewer": reviewer,
            "reason": reason, "move_id": _text(identity, "move_id")}
    seen = {m["move_id"]: m for m in board["moves"]}
    if identity in seen:
        # k、v 是本次改挂记录的字段名和字段值，用于和已记录的同编号操作逐项对照。
        # 成功重试时原卡已经移走；先按请求内容识别幂等操作，再查找被移动的卡。
        if any(seen[identity].get(k) != v for k, v in move.items()):
            raise ValueError("同一 move_id 对应了不同的归属修正")
        return board
    if issue_id == to_issue_id or to_issue_id not in board["issues"]:
        raise ValueError("目标必须是本案中另一个待证事实")
    cards = {(c["issue_id"], c["evidence_id"]): deepcopy(c) for c in board["cards"]}
    old = cards.get((issue_id, evidence_id))
    if old is None:
        raise ValueError("原争点下没有指定的证据卡")
    # old 是即将移出的卡片。target 用于取得改挂后的证明方向，有目标卡时采用目标卡。
    target = cards.get((to_issue_id, evidence_id), old)
    move.update(at=datetime.now(timezone.utc).isoformat(),
                assigned_direction=target["direction"], carry_concern=bool(old["concern"]))
    updated = dict(board, history=list(board["history"]), moves=list(board["moves"]))
    _apply_move(updated, cards, move, seen)
    return _finish(updated, cards)
