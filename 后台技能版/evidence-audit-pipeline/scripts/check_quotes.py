#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_quotes.py —— 字段级引证校验器 v1

check_refs.py 查的是"refs 表里的出处存不存在"。
本脚本查的是另一件事：**每一个字段自己交的那句原文，是不是卷宗里的连续原文，
而且位置只有一个。**

四个问题，一条一条判：

  Q00  没交引文（quote 为空）
  Q01  引文过短，定不了位
  Q02  改写：原文里找不到这段连续的话（附逐字差异）
  Q03  拼接：能切成几段、每段都真实，但合起来不是一句
  Q04  不唯一：同一页里这句话出现多次，无法确定引的是哪一处
  Q05  页码不符：这句原文在卷内，但不在它说的那一页

设计上的三条硬规矩：

  1. 坐标由本脚本算，不读模型写的坐标。模型的坐标只用来对照，对不上就报。
     理由：模型按词块生成，不按字符计数；让它报 [14,16) 必然系统性偏移。
     它只要交"是哪几个字"，位置由程序 find 出来。
  2. 判"连续"用的是**去掉空白之后**的原文。理由：同一段记录跨行是正常的，
     换行不算拼接；但换行之外多一个字、少一个字，都算改写。
  3. 判"拼接"不许放宽。切出来的每段都真实，恰恰说明模型读过原文、只是把它们
     连成了一句——这种错最像真的，也最危险（"愿意"删掉，还款意愿就成了还款事实）。

用法：
  python check_quotes.py --md 01_raw/fulltext_pdf.md --data 03_table_external.json
  python check_quotes.py --md ... --data ... --json 09_checks/quotes.json --fix
"""

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

PAGE_RE = re.compile(r"<!--\s*Page\s+(\d+)\s*-->")
ELLIPSIS_RE = re.compile(r"…+|\.{3,}|⋯+")

# 脱敏符号统一映射到 *：卷宗里常写成 \* 或 ××，换一种写法不改变文义。
# 注意：一律映射成"另一个字符"，不能删除——删除会让下标错位，坐标就算不准了。
PUNCT_MAP = str.maketrans({
    "“": '"', "”": '"', "「": '"', "」": '"', "『": '"', "』": '"', "＂": '"',
    "‘": "'", "’": "'", "＇": "'",
    "《": "<", "》": ">",
    "—": "-", "－": "-", "–": "-", "―": "-",
    "*": "*", "＊": "*", "×": "*", "＃": "*", "\\": "*",
})

# 身份栏：首部当事人记载。主体类字段没引到这些段，就是引窄了
ROLE_HEAD_RE = re.compile(
    r"^\s*(原\s*告|被\s*告[一二三四五六]?|答辩人|被答辩人|申请人|被申请人|"
    r"上诉人|被上诉人|第三人|反诉原告|反诉被告|借款人|出借人|保证人)\s*[：:]"
)
# 落款：签名、捺印、盖章
SIG_RE = re.compile(r"(签名|签字|捺印|盖章|手印)")
# 独立成段的日期：整段只有一个日期（可带"落款""日期"两字）
DATE_ONLY_RE = re.compile(
    r"^[落款日期的：:\s]{0,6}"
    r"[0-9〇一二三四五六七八九十]{2,4}\s*年\s*"
    r"[0-9一二三四五六七八九十]{1,2}\s*月\s*"
    r"[0-9一二三四五六七八九十]{1,2}\s*日$"
)
# 表格行：多列并排
ROW_RE = re.compile(r"(\t|\s{2,}|\|)")

STATUS_LABEL = {
    "pass": "通过",
    "pass_normalized": "通过（跨行）",
    "pass_punct": "通过（标点样式不同）",
    "fail": "失败",
}
CODE_LABEL = {
    "Q00": "没交引文",
    "Q01": "引文过短",
    "Q02": "改写（找不到连续原文）",
    "Q03": "拼接（多段连成一句）",
    "Q04": "不唯一（同页多处）",
    "Q05": "页码不符",
}


# --------------------------------------------------------------------------
# 文本索引：把"原文"和"去掉空白的原文"两套坐标对上
# --------------------------------------------------------------------------
class TextIndex(object):
    def __init__(self, raw):
        self.raw = raw
        self.page_marks = [(m.start(), int(m.group(1))) for m in PAGE_RE.finditer(raw)]
        chars, pos = [], []
        for i, ch in enumerate(raw):
            if not ch.isspace():
                chars.append(ch)
                pos.append(i)
        self.norm = "".join(chars)
        self.norm_pos = pos
        self.segments = build_segments(raw)

    def page_at(self, pos):
        cur = None
        for p, no in self.page_marks:
            if p <= pos:
                cur = no
            else:
                break
        return cur

    def seg_at(self, pos):
        for idx, (s, e, kind, page) in enumerate(self.segments, 1):
            if s <= pos < e:
                return idx, kind, page
        return None, None, None

    def find(self, quote, level3=True, loose=True):
        """返回 [(start, end, level)]，坐标是原文 raw 的下标。

        四级：逐字 → 去空白（允许跨行）→ 归一引号样式 → 连脱敏符号个数也不计较。
        后两级只放行"写法差异"，不放行"字词差异"。
        """
        out = []
        if not quote:
            return out
        i = self.raw.find(quote)
        while i != -1:
            out.append((i, i + len(quote), "exact"))
            i = self.raw.find(quote, i + 1)
        if out:
            return out
        nq = re.sub(r"\s+", "", quote)
        if not nq:
            return out
        j = self.norm.find(nq)
        while j != -1:
            s = self.norm_pos[j]
            e = self.norm_pos[j + len(nq) - 1] + 1
            out.append((s, e, "normalized"))
            j = self.norm.find(nq, j + 1)
        if out or not level3:
            return out

        # 引号统一样式后再试一次。命中的位置仍然映射回原文坐标。
        pq = nq.translate(PUNCT_MAP)
        pnorm = self.norm.translate(PUNCT_MAP)
        k = pnorm.find(pq)
        while k != -1:
            s = self.norm_pos[k]
            e = self.norm_pos[k + len(pq) - 1] + 1
            out.append((s, e, "punct"))
            k = pnorm.find(pq, k + 1)
        if out or not loose:
            return out

        # 最后一档：脱敏符号几个都无所谓（\* 与 ×× 与 ***** 是同一个意思）
        anchor = self._loose_anchor(nq)
        if anchor:
            h = self.find(anchor[0], level3=False, loose=False)
            if h:
                out.append((h[0][0], h[0][1], "loose"))
        return out

    def _loose_anchor(self, nq):
        """先确认"把星号压成一个之后整句对得上"，再找一个不含星号的片段当锚。"""
        stq = re.sub(r"\*+", "*", nq.translate(PUNCT_MAP))
        stn = re.sub(r"\*+", "*", self.norm.translate(PUNCT_MAP))
        if stq not in stn:
            return None
        for L in (12, 10, 8, 6):
            for i in range(0, max(1, len(nq) - L + 1)):
                frag = nq[i:i + L]
                if "*" in frag or "×" in frag or "＊" in frag or "\\" in frag:
                    continue
                if self.norm.find(frag) != -1:
                    return (frag, L)
        return None

    # ---- 拼接判定 ----
    def split_fragments(self, quote, min_len=6):
        """尝试切成多段，每段都能在原文命中。切不动就返回 []（那多半是改写）。

        先按语义分隔符切（分号、句号、换行），切出来的碎片干净、好读；
        分不开时才退到"最长前缀"贪心。
        """
        if ELLIPSIS_RE.search(quote):
            parts = [p.strip() for p in ELLIPSIS_RE.split(quote)]
            parts = [p for p in parts if len(re.sub(r"\s+", "", p)) >= 3]
            if len(parts) >= 2:
                return [(p, self.find(p)) for p in parts]
            return []

        # 先按分隔符切
        parts = [p for p in re.split(r"[；;。\n]", quote) if len(re.sub(r"\s+", "", p)) >= 4]
        if len(parts) >= 2:
            tried = [(p, self.find(p)) for p in parts]
            if all(h for _, h in tried):
                return tried

        # 退到贪心：从前往后取最长能命中的前缀
        nq = re.sub(r"\s+", "", quote)
        frags, i = [], 0
        while i < len(nq):
            best = 0
            for L in range(len(nq) - i, min_len - 1, -1):
                if self.norm.find(nq[i:i + L]) != -1:
                    best = L
                    break
            if best == 0:
                return []
            frags.append(nq[i:i + best])
            i += best
        if len(frags) >= 2 and all(len(f) >= min_len for f in frags):
            return [(f, self.find(f)) for f in frags]
        return []

    # ---- 改写诊断 ----
    def diagnose(self, quote):
        nq = re.sub(r"\s+", "", quote)
        if len(nq) < 4:
            return "引文太短，无法比对"
        pq = nq.translate(PUNCT_MAP)
        pnorm = self.norm.translate(PUNCT_MAP)
        j = pnorm.find(pq[:6])
        if j == -1:
            return "开头『%s』在原文里也找不到，可能整句不是原文" % nq[:6]
        win = pnorm[j:j + max(len(pq) + 12, len(pq) * 2)]
        sm = difflib.SequenceMatcher(None, pq, win)
        diffs = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "replace":
                diffs.append("『%s』原文作『%s』" % (nq[i1:i2], win[j1:j2]))
            elif tag == "delete":
                diffs.append("多出『%s』" % nq[i1:i2])
            elif tag == "insert":
                diffs.append("少了『%s』" % win[j1:j2])
        if not diffs:
            return "差异不明显，可能是位置被空白打乱"
        return "；".join(diffs[:3])


def build_segments(raw):
    """按空行切段，Page 标记行也当切分点。返回 [(start, end, kind, page)]。"""
    segs = []
    start = None
    pos = 0
    cur_page = None
    for line in raw.splitlines(keepends=True):
        stripped = line.strip()
        m = PAGE_RE.fullmatch(stripped)
        if m:
            if start is not None:
                segs.append((start, pos, classify(raw[start:pos]), cur_page))
                start = None
            cur_page = int(m.group(1))
        elif not stripped:
            if start is not None:
                segs.append((start, pos, classify(raw[start:pos]), cur_page))
                start = None
        else:
            if start is None:
                start = pos
        pos += len(line)
    if start is not None:
        segs.append((start, len(raw), classify(raw[start:len(raw)]), cur_page))
    return segs


def classify(text):
    """段类型。误判的代价不对称：把首部判成正文，模型就不会回去引；
    把正文判成落款，只是少一条提示。所以宁严不宽。

    两条排除先走：以序号开头的（"三、""5 "）是叙述段，不是落款；
    长句里出现"签名"是叙述签名这件事，不是签名行本身。
    """
    t = text.strip()
    head = t.splitlines()[0] if t else ""
    if re.match(r"^([一二三四五六七八九十百]+、|\d+[.、\s])", head):
        return "row" if ROW_RE.search(head) else "body"
    if ROLE_HEAD_RE.match(head) and len(t) < 150:
        return "header"
    if SIG_RE.search(t) and len(t) < 24:
        return "footer"
    if DATE_ONLY_RE.match(t.replace(" ", "")):
        return "footer"
    if ROW_RE.search(head) and len(head) < 200:
        return "row"
    return "body"


# --------------------------------------------------------------------------
# 遍历：不绑定字段名，任何带 quote 的对象都查
# --------------------------------------------------------------------------
def collect(obj, path="", out=None):
    """只收"明确有这个字段"的对象。

    缺 quote 键的（比如表一的 not_found：那是"卷里没有"，本来就不该有引文）
    不算失职，不收。quote 写了个空串的，才算没交。
    """
    if out is None:
        out = []
    if isinstance(obj, dict):
        if "quote" in obj and not isinstance(obj.get("quote"), (dict, list)):
            out.append((path or "$", obj))
        elif isinstance(obj.get("quotes"), list) and obj["quotes"]:
            out.append((path or "$", obj))
        for k, v in obj.items():
            if k == "_meta":
                continue
            collect(v, "%s.%s" % (path, k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            collect(v, "%s[%d]" % (path, i), out)
    return out


def judge(idx, obj, min_len):
    quote = obj.get("quote") or ""
    page = obj.get("page")
    try:
        page = int(page) if page is not None else None
    except (TypeError, ValueError):
        page = None
    nq = re.sub(r"\s+", "", quote)

    if not nq:
        return dict(status="fail", code="Q00", detail="quote 为空，这个字段没有依据",
                    span=None, page_at=None, seg=None)

    hits = idx.find(quote)
    span = {"start": hits[0][0], "end": hits[0][1]} if hits else None
    page_at = idx.page_at(hits[0][0]) if hits else None
    seg, kind, _ = idx.seg_at(hits[0][0]) if hits else (None, None, None)

    if len(nq) < min_len:
        return dict(status="fail", code="Q01",
                    detail="去空白后只有 %d 字，定不了位（下限 %d）" % (len(nq), min_len),
                    span=span, page_at=page_at, seg=seg, seg_kind=kind)

    # 一、找不到连续原文
    if not hits:
        frags = idx.split_fragments(quote, max(4, min_len // 2))
        if frags and all(h for _, h in frags):
            names = "；".join("第%d段『%s』" % (i + 1, f[:14])
                             for i, (f, _) in enumerate(frags))
            return dict(status="fail", code="Q03",
                        detail="由 %d 段原文拼成，不是一句连续的话：%s；"
                               "改成分段引用（quotes 数组）即可通过" % (len(frags), names),
                        span=None, page_at=None, seg=None, fragments=[f for f, _ in frags])
        return dict(status="fail", code="Q02",
                    detail="原文里找不到这段连续的字（%s）" % idx.diagnose(quote),
                    span=None, page_at=None, seg=None)

    # 二、页码对不上
    same_page = [h for h in hits if idx.page_at(h[0]) == page]
    if page is not None and not same_page:
        where = sorted({idx.page_at(h[0]) for h in hits})
        return dict(status="fail", code="Q05",
                    detail="这句话在第 %s 页，不在它说的第 %s 页"
                           "（若 page 记的是该证据的起始页，请把 quote 换成起始页上的字，"
                           "或另记 content_page）" % (where, page),
                    span=span, page_at=page_at, seg=seg, seg_kind=kind)

    # 三、同页多处
    pool = same_page or hits
    if len(pool) > 1:
        locs = "、".join("%d–%d" % (h[0], h[1]) for h in pool[:4])
        return dict(status="fail", code="Q04",
                    detail="同一页里出现 %d 次（%s），无法确定引的是哪一处；多引前后各几个字即可唯一定位"
                           % (len(pool), locs),
                    span=span, page_at=page_at, seg=seg, seg_kind=kind)

    level = pool[0][2]
    ok_status = {"exact": "pass", "normalized": "pass_normalized",
                 "punct": "pass_punct", "loose": "pass_punct"}[level]
    ok_detail = {
        "exact": "原文命中（逐字）",
        "normalized": "原文命中（跨行，去空白后对上）",
        "punct": "原文命中，但引号／书名号／破折号样式与原文不同——字没改，样式改了",
        "loose": "原文命中，只有脱敏符号（*、×、\\）的个数或写法不同",
    }[level]
    return dict(status=ok_status, code="OK", detail=ok_detail,
                span={"start": pool[0][0], "end": pool[0][1]},
                page_at=idx.page_at(pool[0][0]), seg=seg, seg_kind=kind)


def judge_multi(idx, obj, min_len):
    """`quotes` 数组：一条记录挂多段原文，每段独立查。

    这是拼接的合法出口。一笔转账散在三行、一段对话分两轮，
    合并记录是必要的；但必须让每段各自命中，而不是粘成一句假原文。
    """
    sub = []
    for q in obj["quotes"]:
        sub.append(judge(idx, {"quote": q, "page": obj.get("page")}, min_len))
    bad = [r for r in sub if r["status"] == "fail"]
    if bad:
        i = sub.index(bad[0])
        return dict(status="fail", code=bad[0]["code"],
                    detail="第 %d 段没过：%s" % (i + 1, bad[0]["detail"]),
                    span=None, page_at=None, seg=None, fragments=obj["quotes"])
    return dict(status="pass", code="OK",
                detail="分段引用 %d 段，每段都在原文命中" % len(sub),
                span=None, page_at=None, seg=None)


# --------------------------------------------------------------------------
# 引窄检测：主体类字段有没有引到身份栏
# --------------------------------------------------------------------------

def narrow_hint(idx, obj, path):
    """引窄检测：主体类字段的引文落在正文，而那个人的身份记载就在首部。

    只提示，不判失败。理由：正文里引到名字本身不算错，但依据应当指向
    能证明"他是谁"的那一段。这条提示是给回炉用的线索，不是判决。
    """
    quote = obj.get("quote") or ""
    hits = idx.find(quote)
    if not hits:
        return None
    _, kind, _ = idx.seg_at(hits[0][0])
    if kind != "body":
        return None

    # 取这个对象里第一个像人名的值（角色词不算——"原告""被告"不是人）
    ROLE_WORDS = {"原告", "被告", "答辩人", "被答辩人", "申请人", "被申请人",
                  "上诉人", "被上诉人", "第三人", "本诉", "反诉", "借款人",
                  "出借人", "保证人", "债权人", "债务人"}
    name = None
    for k, v in obj.items():
        if k in ("quote", "page", "why", "quote_span", "note"):
            continue
        if isinstance(v, str) and re.fullmatch(r"[\u4e00-\u9fa5]{2,4}", v.strip()):
            if v.strip() in ROLE_WORDS:
                continue
            name = v.strip()
            break
    if not name:
        return None

    for s, e, k, _ in idx.segments:
        if k != "header":
            continue
        head = idx.raw[s:e].strip()
        if name in head:
            return ("引文落在正文；这个人（%s）的身份记载在首部『%s』——"
                    "主体类字段应引身份栏或落款，不要只在正文里找"
                    % (name, head[:26]))
    return None


# --------------------------------------------------------------------------
# 输出
# --------------------------------------------------------------------------
def wlen(s):
    return sum(2 if ord(c) > 127 else 1 for c in str(s))


def pad(s, n):
    s = str(s)
    return s + " " * max(0, n - wlen(s))


def render(results):
    print(pad("字段", 34) + pad("页", 5) + pad("段", 5) + pad("结果", 16) + "说明")
    print("-" * 104)
    for r in results:
        label = STATUS_LABEL[r["status"]]
        where = r.get("path", "")
        if len(where) > 32:
            where = "…" + where[-30:]
        print(pad(where, 34) + pad(r.get("page_at") or r.get("page") or "—", 5) +
              pad(r.get("seg") or "—", 5) + pad(label, 16) + r["detail"])

    total = len(results)
    ok = sum(1 for r in results if r["status"].startswith("pass"))
    bad = [r for r in results if r["status"] == "fail"]
    narrow = [r for r in results if r.get("narrow")]
    print("-" * 104)
    print("共 %d 条：通过 %d，失败 %d，引窄提示 %d" % (total, ok, len(bad), len(narrow)))
    if narrow:
        print("\n引窄（不算失败，但依据指错了段）：")
        for r in narrow[:6]:
            print("  %s → %s" % (r["path"], r["narrow"]))
        if len(narrow) > 6:
            print("  ……另有 %d 条" % (len(narrow) - 6))
    if bad:
        print("\n按类型：")
        by = {}
        for r in bad:
            by.setdefault(r["code"], []).append(r)
        for code in sorted(by):
            print("  %s %s × %d" % (code, CODE_LABEL[code], len(by[code])))
    return len(bad)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True, help="卷宗全文（带 <!-- Page N --> 标记）")
    ap.add_argument("--data", required=True, help="要查的 JSON（任何含 quote 的结构）")
    ap.add_argument("--json", default="", help="结果另存为 json")
    ap.add_argument("--min-len", type=int, default=8, help="引文最短字数（去空白后）")
    ap.add_argument("--fix", action="store_true",
                    help="把算出来的 span 写回 quote_span（只加字段，不改 quote）")
    ap.add_argument("--quiet", action="store_true", help="只输出汇总")
    args = ap.parse_args()

    raw = Path(args.md).read_text(encoding="utf-8")
    idx = TextIndex(raw)
    data = json.loads(Path(args.data).read_text(encoding="utf-8"))
    items = collect(data)

    results = []
    for path, obj in items:
        if "quote" not in obj and isinstance(obj.get("quotes"), list):
            r = judge_multi(idx, obj, args.min_len)
        else:
            r = judge(idx, obj, args.min_len)
        r["path"] = path
        r["page"] = obj.get("page")
        r["quote"] = (obj.get("quote") or "／".join(obj.get("quotes") or []))[:60]
        hint = narrow_hint(idx, obj, path)
        if hint:
            r["narrow"] = hint
        if args.fix and r.get("span"):
            obj["quote_span"] = r["span"]
        results.append(r)

    bad = render(results) if not args.quiet else sum(1 for r in results if r["status"] == "fail")

    if args.json:
        summary = {}
        for r in results:
            summary[r["code"]] = summary.get(r["code"], 0) + 1
        Path(args.json).write_text(json.dumps({
            "source": args.data,
            "total": len(results),
            "passed": sum(1 for r in results if r["status"].startswith("pass")),
            "failed": sum(1 for r in results if r["status"] == "fail"),
            "by_code": summary,
            "results": results,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.fix:
        Path(args.data).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        print("已回写 quote_span（只在定位成功的条目上）")

    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
