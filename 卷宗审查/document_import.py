"""把本机文档解析结果转换成原有的材料单元，供计划、摘录、排队和报告共用。"""
import hashlib
import json
import re
from pathlib import PurePath

from .pdf_import import read_pdf_lines
from .word_import import read_docx
from .legacy_word_import import read_doc
from .dialogue import same_dialogue, turns


MAX_UPLOAD = 64 * 1024 * 1024
_READERS = {".pdf": read_pdf_lines, ".docx": read_docx, ".doc": read_doc}
_QUESTION = re.compile(r"^\s*(?:问(?:题)?|提问|询问(?:人)?|审判员问|侦查员问|讯问人)\s*[:：]")
_ANSWER = re.compile(r"^\s*(?:答|回答|答复|被[询讯]问人(?:答)?|[甲乙丙丁]答)\s*[:：]")
_STATEMENT = re.compile(r"^\s*(?:(?:原告|被告|证人|[甲乙丙丁])(?:陈述|称|表示)|陈述\s*[:：])")


def validate_filename(filename):
    """原始文件名用于材料引用，允许无扩展名；文件格式由内容决定。"""
    if not filename.strip() or len(filename) > 255 or re.search(r"[/\\\x00-\x1f]", filename):
        raise ValueError("材料名称无效，请使用单独的文件名。")


def _file_format(filename, data):
    # 容器签名只负责选解析器，Word 解析器还会核对正文、目录及其内容类型。
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return ".docx"
    if data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        return ".doc"
    # 去掉可能的 Unicode BOM、UTF-16/32 的零字节和 JSON 允许的空白。
    # 优先匹配对象/数组开头，以免正文中提到 “%PDF-” 的卷宗误入 PDF 解析。
    start = re.match(rb"^(?:\xef\xbb\xbf|\xff\xfe|\xfe\xff)?[\x00 \t\n\r]*([\{\[])", data)
    if start:
        return ".json"
    if b"%PDF-" in data[:1024]:
        return ".pdf"
    # 文件头受损时，已知扩展名只用于给出对应格式的具体诊断。
    suffix = PurePath(filename).suffix.lower()
    if suffix in _READERS or suffix == ".json":
        return suffix
    raise ValueError("无法识别文件内容。请选择 Word（DOCX、DOC）、PDF 或卷宗 JSON。")


def _read_json(data):
    def invalid_constant(token):
        raise ValueError("JSON 含非法数值 " + token)

    try:
        # 普通材料的文字层使用解码后的原件，避免重新序列化改变金额、转义写法及位置。
        text = data.decode(json.detect_encoding(data))
        raw = json.loads(text, parse_constant=invalid_constant)
    except UnicodeDecodeError:
        raise ValueError("JSON 文本编码无法识别，请另存为 UTF-8 或 UTF-16。") from None
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 语法无效，位置为第 {exc.lineno} 行第 {exc.colno} 列。") from None
    except (ValueError, RecursionError):
        raise ValueError("JSON 含无效数值或嵌套过深。") from None
    return raw, text


def _workbench_dossier(raw):
    """识别整卷导出格式，损坏的快照应明确提示，普通 JSON 单独按原文作为材料。"""
    if not isinstance(raw, dict):
        return False
    case = raw.get("case", raw)
    wrapper = "case" in raw and ("issues" in raw or (
        set(raw) == {"case"} and isinstance(case, dict) and not {"id", "type"}.isdisjoint(case)))
    markers = {"units", "pdf_sources", "import_warnings", "import_edits"}
    shaped = isinstance(case, dict) and (not markers.isdisjoint(case)
                                        or {"id", "type"} <= case.keys() <= {"id", "type", "issues"})
    if not wrapper and not shaped:
        return False
    if (not isinstance(case, dict) or not isinstance(case.get("units"), list)
            or not isinstance(case.get("id"), str) or not case["id"].strip()
            or not isinstance(case.get("type", ""), str)):
        raise ValueError("已识别为工作台卷宗 JSON，请核对案件编号 id 和材料列表 units。")
    try:
        json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError("工作台卷宗 JSON 含无法传输的字符、数值或过深的嵌套。") from None
    return True


def _json_rows(text):
    """合并相邻物理行，原行号与字面值可回查。超长单行留给现有的超限待核流程。"""
    if len(text) > 8_000_000:
        raise ValueError("单份 JSON 材料超过 800 万字符，请分卷导入。")
    rows, lines, first, size = [], [], 1, 0

    def flush(last):
        value = "".join(lines).rstrip("\r\n")
        if value.strip():
            ref = f"JSON 第{first}行" if first == last else f"JSON 第{first}至{last}行"
            rows.append((ref, value))
        lines.clear()

    last = 0
    for match in re.finditer(r"[^\r\n]*(?:\r\n?|\n|$)", text):
        line = match.group()
        if not line:
            break
        last += 1
        if lines and size + len(line) > 1000:
            flush(last - 1)
            first, size = last, 0
        lines.append(line)
        size += len(line)
    flush(last)
    notes = ["此 JSON 作为一份材料导入。页段按原文件行号定位，引用保留字段名称、数值及转义文本的原始写法。"]
    if any(len(value) > 1200 for _, value in rows):
        notes.append("JSON 含超过单块预算的长行，审查时会标为超限待分段；可在原件副本格式化换行后重新导入。")
    return rows, notes


def _kind(text):
    if not text.strip():
        return "待核"
    if _QUESTION.match(text):
        return "问"
    if _ANSWER.match(text):
        return "答"
    if _STATEMENT.match(text):
        return "陈述"
    if text.rstrip().rstrip("”’」』").endswith(("？", "?")):
        return "问"
    return "记录"


def _line_ranges(text, lines):
    """把段里的物理行逐一对回原始识别稿，重复文字也从上次结束的位置继续找。"""
    ranges, start = [], 0
    for line in lines:
        value = line["original_text"]
        pos = text.find(value, start)
        if pos < 0:
            # 部分表格会按单元格拼行；这种段落只保留整段的行集合，避免产生错误的精确位置。
            return [(0, len(text), item) for item in lines]
        start = pos + len(value)
        ranges.append((pos, start, line))
    return ranges


def import_document(filename, data):
    validate_filename(filename)
    if not data:
        raise ValueError("文件为空，请重新选择。")
    file_format = _file_format(filename, data)
    if file_format == ".json":
        raw, text = _read_json(data)
        if _workbench_dossier(raw):
            return {"format": "json", "dossier": raw}
        rows, warnings = _json_rows(text)
    else:
        rows, warnings = _READERS[file_format](data)
    pdf_source = None
    if file_format == ".pdf":
        pdf_source = {"sha256": hashlib.sha256(data).hexdigest(), "lines": {}, "refs": {}, "drafts": {}}
    units, quotes = [], []
    count = 0
    for row in rows:
        if pdf_source is None:
            ref, text = row
            ranges = []
        else:
            ref, text, lines = row
            ranges = _line_ranges(text, lines)
            for line in lines:
                if line["id"] in pdf_source["lines"]:
                    raise ValueError("PDF 原页行编号重复，请核对原件。")
                pdf_source["lines"][line["id"]] = line
        count += len(text)
        if count > 8_000_000 or len(units) > 100_000:
            raise ValueError("单份材料的文字或段落过多，请分卷导入。")
        # 同段有明确的问答轮次时分别定位，其余正文保留原段全文。
        pieces = ([(text, "记录")] if file_format == ".json" else
                  turns(text, quotes, _kind))
        start = 0
        for i, (piece, kind) in enumerate(pieces, 1):
            anchor = ref if len(pieces) == 1 else f"{ref}·片段{i}"
            span = {"ref": anchor, "kind": kind, "text": piece}
            if pdf_source is not None:
                end = start + len(piece)
                lines = [line for left, right, line in ranges if left < end and right > start]
                pdf_source["refs"][anchor] = [line["id"] for line in lines]
                pdf_source["drafts"][anchor] = piece
                if any(line["needs_review"] for line in lines):
                    # 识别稿保留供校对；现有规划器把空正文划为待核，不会把模糊金额送去排队。
                    span.update(kind="待核", text="")
                start = end
            if file_format != ".json" and units and same_dialogue(units[-1]["body"], span):
                units[-1]["body"].append(span)
            else:
                units.append({"document": filename, "context": [], "body": [span]})
    if not units:
        raise ValueError("未找到可定位的正文或页面。请检查原文件。")
    result = {"format": file_format[1:], "document": filename, "units": units, "warnings": warnings}
    if pdf_source is not None:
        result["pdf_source"] = pdf_source
    return result
