"""刑事业务规则。仅交易标识完全相同时登记候选同源组，不按姓名或金额求和。"""
from collections import defaultdict
import json
import re
from pathlib import Path

def reference_notes(active):
    resource = json.loads(Path(__file__).with_name("审查参考.json").read_text(encoding="utf-8"))
    return [dict(node=n,note=resource["nodes"][n]["note"],checked=resource["checked"],
                 sources=[resource["sources"][k] for k in resource["nodes"][n]["references"]])
            for n in active if n in resource["nodes"]]

def transactions(rows):
    groups = defaultdict(list)
    for row in rows:
        if row["transaction_id"]:
            groups[row["transaction_id"]].append(row["id"])
    return dict(groups)

def stage_context(index):
    markers = ("移送审查起诉","移送起诉","审查起诉阶段","提起公诉","开庭审理","立案侦查","侦查阶段","审判阶段")
    return [dict(ref=rid,marker=m) for rid,row in index.items() if row["zone"]=="正文"
            for m in markers if m in row["text"]][:20]

def people(rows):
    roles = defaultdict(list)
    for row in rows:
        if row["speaker"] and row["role"]:
            roles[row["speaker"],row["role"]].append(row["id"])
    return [dict(person=k[0],reported_role=k[1],basis=refs) for k,refs in roles.items()]


def check_attribution(finding, evidence):
    """账号可发送消息，登记人也可否认亲自发送；两个命题可以同时成立。"""
    pair = finding.get("conflict")
    if not pair or not re.search(r"主体|身份|发信|发送|操作|使用者",pair["aspect"]+pair["difference"]):
        return finding
    quotes = [evidence[pair[k]]["quote"] for k in ("left","right")]
    for account, denial in (quotes, quotes[::-1]):
        if (re.search(r"(?:账号|帐号|账户|用户名).{0,18}(?:发送|发出|称|留言)",account)
            and re.search(r"不是我发|并非本人|否认.{0,10}(?:发|操作)|未发送|没有发",denial)
            and not re.search(r"本人|亲自|实际操[作者]|指认|持机人",account)):
            return dict(node=finding["node"],scope="该消息的实际发送人",proposition="能否将该账号的消息归属于特定自然人",
                        basis=[],against=[pair["right"] if denial==quotes[1] else pair["left"]],
                        trigger=[pair["left"] if account==quotes[0] else pair["right"]],
                        verdict="支撑不足",issue="证据缺口",quality="仅就所列两处引文核对。",
                        reason="消息定位到账号。另有当事人否认亲自发送，两项记载可以同时成立；这两处材料尚不足以确定实际发送人。",
                        action="核对发信时点识别实际使用人的材料。",acceptance="列出能够联系具体人、消息和时点的依据，或记录仍缺的环节。")
    return finding
