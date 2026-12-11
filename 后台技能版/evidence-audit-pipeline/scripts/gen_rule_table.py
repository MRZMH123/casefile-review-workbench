#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_rule_table.py —— 第 3 步：生成表二（规则视角）

**纯程序。** 字段清单硬编码在本文件里，逐字来自 references/layers.md 第五节。
程序只做三件事：
  1. 算 layers.md 的 sha256，写进 _meta（规则文件一改，这张表就该重生成）
  2. 检查目标文件是否已存在且内容不同 —— 不同就报错，不许静默覆盖
  3. 输出 04_table_rule.json

为什么不许模型生成这张表：
  模型一参与就会"顺手发挥"，比如给某个字段加一个它觉得有用的枚举值。
  两张表对撞的前提是规则表稳定 —— 规则表会变，就不是规则，是发挥。

用法：
  python gen_rule_table.py --out 04_table_rule.json [--layers ../references/layers.md] [--force]
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

# --------------------------------------------------------------------------
# 字段清单（逐字对应 references/layers.md 第五节）
# layer: fact / audit / derived
# owner: model（要读人话） / program（要算准）
# --------------------------------------------------------------------------
FACT = [
    ("party_id", "string", True, "program", "R1-2", "主键，一旦分配不再变"),
    ("names", "array<object{value,ref}>", True, "model", "R1-2/R1-3",
     "卷内出现过的所有称法，一条一个 ref；不叫 aliases，因为别名预设了同一性"),
    ("identity_tokens", "array<object{kind,value,ref}>", True, "model", "R1-6",
     "身份证号、出生日期、住址、职业等可用于比对的身份要素"),
    ("procedural_roles", "array<enum>", True, "model", "R1-8",
     "本诉原告/本诉被告/反诉原告/反诉被告/第三人；可多个"),
    ("substantive_role", "enum", True, "model", "R1-8",
     "出借人/借款人/保证人/配偶/其他/未明。与诉讼地位分开记：同一人可以既是被告三又是保证人，"
     "压成一栏就分不出谁该承担什么责任"),
    ("appearance_stated", "enum", True, "model", "R1-9",
     "到庭/未到庭/未列当事人 —— 必须有出处，不许由代理人推出本人到庭"),
    ("relation_stated", "array<object{to_party_id,relation,ref}>", False, "model", "R1-9",
     "卷内明载的当事人间关系（「系被告一之妻」）。夫妻共同债务与保证责任都要用它；"
     "「卷内未载」本身是信息，写 null 不等于没这一栏"),
    ("occupation_stated", "string", False, "model", "R1-9",
     "卷内明载的职业。夫妻共同债务要看是否共同经营；空白与「无业」不是一回事"),
    ("loan_id", "string", True, "program", "R1-2", "借款笔次主键"),
    ("delivery_id", "string", True, "program", "R1-2", "交付主键"),
    ("delivery_amount", "number", True, "model", "R1-16",
     "这一笔钱本身的金额。与 allocations.amount 不是一回事：后者是「这笔钱里有多少归某笔借款」"),
    ("delivery_method", "enum", True, "model", "R1-16",
     "现金/转账/微信/支付宝/票据/其他。它决定举证难度，不是装饰——大额现金是常见争点"),
    ("delivery_status", "enum", True, "model", "R1-16",
     "有凭证/仅主张/有争议。派生层靠它分口径：非「有凭证」的不得计入 certified_sum，"
     "否则原告一张嘴说出来的钱会被算成到手金额"),
    ("supersedes", "object{ref,delta,delta_reason}", False, "model", "R1-3",
     "换条：新条指向旧条，并记差额与差额缘由"),
    ("doc_id", "string", True, "program", "R1-13", "文书主键（内容同一性）"),
    ("carrier", "object{carrier_id,carrier_type}", True, "model", "R1-13/R1-14",
     "载体：原件/复印件/照片/残片/电子件/打印件；一份文书可有多个载体"),
    ("delta", "number", False, "program", "R1-15", "约定金额与实际交付的差额"),
    ("delta_reason", "string", False, "model", "R1-15", "差额缘由；写不出就必须进 open_items"),
    ("calendar", "enum", True, "model", "R1-18", "公历/农历/不明"),
    ("dates", "object{agreed_at,actual_delivered_at,due_date,stated_at}", True, "model", "R1-19",
     "四类日期分开存：约定日/实际交付日/到期日/落款日；不许压成一个 date"),
    ("allocations", "array<object>", True, "model", "R1-16",
     "N:M 归属：delivery_id/repayment_id × loan_id × amount × basis(卷内明示|推定)"),
    ("payer_role", "object{payer,payee,payer_relation}", True, "model", "R1-20",
     "付款人、收款人、付款人与出借人的关系；第三方代付必填关系"),
    ("claims", "array<object{claim_id,by,stated_in,kind,item,amount,calc,ref}>", True, "model", "R1-23",
     "诉请逐项：谁提的、写在哪、什么项目、多少钱、怎么算。by（谁说的）与 stated_in（写在哪）"
     "必须分开——自认的效力取决于谁说的"),
    ("settlement_id", "string", True, "program", "R1-25",
     "结清类文书主键。结清不是借款的属性，是文书行为：一笔借款可被两份文书分别了结"
     "（先结利息再结本金），一份对账单也可一次了结多笔"),
    ("settle_kind", "enum", True, "model", "R1-25",
     "结清/部分清偿/换条/不明。**换条必须单列**——它是债务更新，不是清偿："
     "把结算借条记成「已结清旧债」，旧债会在账上凭空消失，新债又像凭空出现，两个数同时错"),
    ("settled_loan_ids", "array<string>", True, "model", "R1-25",
     "这份文书了结了哪几笔借款。可多笔（一份对账单据了清四笔），也可为零（文书与本案无关）"),
    ("closed_amount", "number|null", False, "model", "R1-25",
     "文书载明的了结金额。允许为 null，但 null 必须同时 amount_stated=false；"
     "两栏一起空着，等于这份文书根本没进结构"),
    ("amount_stated", "boolean", True, "model", "R1-25",
     "文书上到底写没写金额。写「全部本息结清」而不写数字，就是 false。"
     "**这一栏比金额本身更重要**：它区分「结了但算不出」与「没结」"),
    ("settled_scope", "enum", True, "model", "R1-25",
     "本息/本金/利息/不明。结利息与结本金的效力完全不同，不许合并成一栏"),
    ("successor_loan_id", "string|null", False, "model", "R1-25",
     "换条时新成立的是哪一笔。只在 settle_kind=换条 时填写，其余情形必须 null，"
     "否则新债会被当成一笔独立的新借款计入约定总额"),
]

AUDIT = [
    ("identity_state", "enum", True, "model", "R1-5",
     "confirmed_same|confirmed_diff|unresolved；认不出必须落 unresolved，不许沉默合并"),
    ("unresolved_alias", "array<object{name,reason,impact}>", True, "model", "R1-5",
     "认不出的称法清单；impact 用 unassessed，不许用结论决定建不建"),
    ("date_certainty", "enum", True, "model", "R1-19", "确指/约指/区间/不明"),
    ("same_amount_check", "object{is_parallel,is_split,is_repay_as_new,verdict}", True, "model", "R1-17",
     "同额组的三查；组员由程序填，判断由模型填"),
    ("revisions", "array<object{at,from,to,why}>", False, "program", "R1-21",
     "改判留痕：只追加不覆盖"),
    ("assertion_attribution", "object{asserted_by,stated_in}", True, "model", "R1-24",
     "主张的发出者与记载位置分开存。起诉状里转述被告的话，「谁说的」和「在哪写的」不是一回事"),
    ("carrier_review", "array<object{carrier_id,state,reason,impact}>", True, "model", "R1-14",
     "逐份非原件载体核可采性。G1 只有一个总状态，管不到「哪一份载体没核」——"
     "不逐份记，五份复印件共用一句「已核证据能力」就等于没核"),
]

DERIVED = [
    ("actual_received", "object{v,formula}", True, "program", "R1-22",
     "Σ allocations.amount where loan_id=本笔；不许填，只能算"),
    ("id_checks_balance", "object{id_checks,balance}", True, "program", "R1-22",
     "ID 完整性与平账结果；不平必报，不许自动调平"),
    ("closure_state", "object{state,formula}", True, "program", "R1-25",
     "priced/unpriced/partial/refinanced/unresolved/open。仅部分清偿记 partial，结清但没写金额单列 unpriced，"
     "不许并进 uncomputable——「算了算不出」和「根本没法算」在庭上是两回事"),
]

LAYERS = [("fact", FACT), ("audit", AUDIT), ("derived", DERIVED)]

# --------------------------------------------------------------------------
# 不收录的字段：经对位与运行确认不属于通用 schema，登记在此，运行时自证
# --------------------------------------------------------------------------
NOT_INCLUDED = [
    ("evidence.prove_object_stated",
     "证据清单「证明内容」栏。它是要件映射层的输入（见 evidence-mapping-l3），不是需要新增的事实层字段——表一 catalog[] "
     "已经承载，对位时应判 A 或 B/noise，判成 rule_gap 是对位判粗了"),
    ("deliveries.funding_source",
     "资金来路。只在「套取信贷资金转贷」这类抗辩下才用，不是通用字段；按需写进 open_items"),
    ("party.other_cases",
     "另案文书。职业放贷要算「同一出借人一定期间案件数」，基数在别的案卷里，属跨案数据，"
     "本案 schema 不该收"),
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build(layers_path):
    fields = []
    for layer, rows in LAYERS:
        for name, typ, required, owner, rule, note in rows:
            fields.append({
                "field": name, "layer": layer, "type": typ,
                "required": required, "owner": owner, "rule": rule, "note": note,
            })
    counts = {layer: len(rows) for layer, rows in LAYERS}
    note = ("layers.md 第五节现列 %d 个字段（事实 %d／审查 %d／派生 %d）。"
            "另有 %d 个字段经对位确认不属通用 schema，登记在 not_included。"
            % (len(fields), counts["fact"], counts["audit"], counts["derived"],
               len(NOT_INCLUDED)))
    return {
        "source": "references/layers.md 第五节",
        "counts": counts,
        "count_note": note,
        "not_included": [{"field": k, "why": v} for k, v in NOT_INCLUDED],
        "fields": fields,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--layers", default=str(Path(__file__).parent.parent / "references" / "layers.md"))
    ap.add_argument("--force", action="store_true", help="确实要更新规则表时显式加")
    ap.add_argument("--snapshot", default="", help="把规则文件快照一份到 run 目录，血缘才有得核")
    args = ap.parse_args()

    lp = Path(args.layers)
    if not lp.exists():
        print("规则文件不存在：%s" % lp)
        sys.exit(2)

    body = build(lp)
    out = Path(args.out)

    src, src_path = lp, "references/layers.md"
    if args.snapshot:
        snap = Path(args.snapshot)
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_bytes(lp.read_bytes())
        src, src_path = snap, str(snap).replace("\\", "/")
        print("规则快照：%s" % src_path)

    if out.exists() and not args.force:
        old = json.loads(out.read_text(encoding="utf-8"))
        old_body = {k: v for k, v in old.items() if k != "_meta"}
        if old_body != body:
            print("规则表内容与上一版不同，拒绝覆盖：%s" % out)
            print("规则表会变，就说明它不是规则。确需更新请加 --force，并说明改了什么。")
            sys.exit(3)
        print("与上一版逐字相同，未改动：%s" % out)
        return

    result = {
        "_meta": {
            "step": "04",
            "producer": "program",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "inputs": [{"path": src_path, "sha256": sha256(src)}],
            "rule_version": "L1-R1",
        },
        **body,
    }
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已生成 %s" % out)
    print("字段 %d：事实 %d / 审查 %d / 派生 %d"
          % (len(body["fields"]), body["counts"]["fact"],
             body["counts"]["audit"], body["counts"]["derived"]))
    print("不收录字段：%d 条（写入 not_included，附理由）" % len(body["not_included"]))
    print("依据 layers.md sha256：%s…" % sha256(lp)[:16])


if __name__ == "__main__":
    main()
