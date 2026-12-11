"""按已核交付和还款演算单笔借款的抵充情形。输出仅用于报告复核。"""
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


TRANSITION = date(2020, 8, 20)
CENT = Decimal("0.01")
# 两次发布之间有效；未维护的期间不能沿用相邻报价。
LPR_QUOTES = [(date(2020, 4, 20), date(2020, 5, 20), Decimal("3.85"),
               "https://www.chinamoney.com.cn/chinese/rdgz/20200420/1605377.html")]


def allocate(principal, start, payments, early, late):
    balance = Decimal(str(principal))
    unpaid = Decimal(0)
    ledger = []
    for when, amount, anchor in payments:
        cuts = [start] + ([TRANSITION] if start < TRANSITION < when else []) + [when]
        accrued = Decimal(0)
        periods = []
        for a,b in zip(cuts,cuts[1:]):
            rate = early if a < TRANSITION else late
            days = (b-a).days
            accrued += balance * rate * days / Decimal(36500)
            periods.append(dict(start=a.isoformat(),end_exclusive=b.isoformat(),days=days,annual_pct=str(rate)))
        unpaid += accrued.quantize(CENT, rounding=ROUND_HALF_UP)
        interest = min(amount,unpaid)
        redemption = min(balance,amount-interest)
        balance -= redemption
        unpaid -= interest
        ledger.append(dict(date=when.isoformat(),anchor=anchor,amount=str(amount),interest=str(interest),
                           principal=str(redemption),balance=str(balance),unapplied=str(amount-interest-redemption),
                           unpaid_interest=str(unpaid),periods=periods))
        start = when
    return ledger


def review_schedule(facts):
    loans = facts.get("loans", [])
    if len(loans) != 1 or facts.get("settlements") or facts.get("historical_loans"):
        return
    loan = loans[0]
    docs = {d["doc_id"]:d["name"] for d in facts["documents"]}
    refs = {r["ref_id"]:r for r in facts["refs"]}
    def source_date(record, pattern):
        ref = refs.get(record.get("ref"),{})
        dates = set()
        for r in refs.values():
            if not ref or r["doc_id"] != ref["doc_id"]:
                continue
            s = r.get("source_quote",r["quote"])
            for match in re.finditer(pattern + r"\s*(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})",s):
                try:
                    dates.add(date(*map(int,match.groups())))
                except ValueError:
                    return None
        if record.get("date"):
            try:
                dates.add(date.fromisoformat(record["date"]))
            except (ValueError,TypeError):
                return None
        return next(iter(dates)) if len(dates)==1 else None

    start = source_date(loan,r"(?:借款期限[^。；\n]{0,32}?自|起息日[：:]|签订日期[：:])")
    if start is None or start >= TRANSITION:
        return
    rates = {}
    for r in refs.values():
        if not re.search("借款合同|借据|借条",docs[r["doc_id"]]):
            continue
        s = r.get("source_quote",r["quote"])
        for m in re.finditer(r"(月|年)利率[为：:\s]*(\d+(?:\.\d+)?)[%％]",s):
            rates[Decimal(m[2]) * (12 if m[1]=="月" else 1)] = r["anchor"]
    if len(rates) != 1:
        return
    quote = next((q for q in LPR_QUOTES if q[0] <= start < q[1]), None)
    rows = facts.get("repayments", [])
    if not rows or not quote:
        return
    deliveries = facts.get("deliveries", [])
    tx_date = r"(?:交易(?:时间|日期)[：:]|收款人[：:][^。；\n]{1,30}?)"
    if not deliveries or any(source_date(d,tx_date) != start or not isinstance(d.get("amount"),(int,float))
                             or d["amount"] <= 0 for d in deliveries):
        return
    if any(r.get("repayment_id") and r.get("purpose") in ("本金","利息","费用") for r in facts.get("allocations",[])):
        return
    payments = []
    for r in rows:
        if r.get("status") != "有凭证" or not isinstance(r.get("amount"),(int,float)) or r["amount"] <= 0:
            return
        try:
            when = source_date(r,tx_date)
            ref = refs[r["ref"]]
        except (KeyError,TypeError,ValueError):
            return
        if when is None or when < start:
            return
        payments.append((when,Decimal(str(r["amount"])),ref["anchor"]))
    payments.sort()
    if payments[-1][0] < TRANSITION:
        return
    confirmed = sum((Decimal(str(d["amount"])) for d in deliveries if d.get("status")=="有凭证"),Decimal(0))
    disputed = sum((Decimal(str(d["amount"])) for d in deliveries if d.get("status")=="有争议"),Decimal(0))
    if not confirmed:
        return
    agreed, rate_anchor = next(iter(rates.items()))
    early, late = min(agreed,Decimal(24)), min(agreed,quote[2]*4)
    lines = ["分段利息与还款抵充（条件试算，人民币元）",
             f"{rate_anchor}约定利率折年{agreed}%。假定一审于规则切换后受理、当事人请求适用旧规，"
             f"从{start}至2020-08-19按年{early}%；从2020-08-20按年{late}%"
             f"（按合同成立时有效的一年期LPR {quote[2]}%的四倍封顶）。",
             "假定无其他付款、无优先费用或另行抵充约定，到期后沿用受保护的借期利率。"
             "按实际天数/365单利，计入区间首日、排除付款日，每笔应计息四舍五入到分，先息后本，在下段使用还后余额。"]
    scenarios = []
    bases = [("仅计有凭证交付",confirmed)]
    if disputed:
        bases.append(("另假定争议交付全部成立",confirmed+disputed))
    for label,base in bases:
        ledger = allocate(base,start,payments,early,late)
        scenarios.append(dict(basis=label,initial=str(base),payments=ledger))
        lines.append(f"{label}，起算本金 {base:,.2f} 元。")
        for row in ledger:
            lines.append("{date}（{anchor}）还款 {amount}，抵息 {interest}，抵本 {principal}，剩余本金 {balance}。".format(**row))
    return dict(text="\n".join(lines),scenarios=scenarios,lpr_source=quote[3],
                rule_source="https://cicc.court.gov.cn/html/1/218/62/84/12844.html")
