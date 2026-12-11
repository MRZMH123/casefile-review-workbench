"""按网页核定案由选择执行器，不为识别失败的卷宗猜测路径。"""
import re

LENDING = re.compile(r"(?:民事[·：:\s]*)?民间借贷(?:合同)?(?:纠纷)?")
FRAUD = re.compile(r"(?:刑事[·：:\s]*)?(?:涉嫌)?(?:电信网络|电信|网络)?诈骗(?:罪|案|案件)?(?:一案)?(?:[（(](?:电信网络诈骗|电信网络|网络诈骗|普通诈骗)[）)])?")

CATEGORIZED_SKILLS = {"legal-meta-skill", "fraud-review"}

def audit_case(case, complete):
    case_type = case["type"].strip()
    if not case_type or case_type in ("待核", "案由待核", "未知", "未识别"):
        raise ValueError("请先核定案由")
    if LENDING.fullmatch(case_type):
        from .ordered_review import audit_case as review
    elif FRAUD.fullmatch(case_type):
        from .fraud_audit import audit_case as review
    else:
        from .meta_review import audit_case as review
    return review(case, complete)
