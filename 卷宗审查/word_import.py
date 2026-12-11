"""将 DOCX 正文转成可回查的段落和表格行。只在内存中读取必要的 OOXML 部件。"""
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
import zlib


_WORD_NAMESPACES = (
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
)
_DOC_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_ALT = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"


class _WordTree(ET.TreeBuilder):
    """限制实际解析的节点与嵌套深度，拒绝带 DTD 的 XML。"""
    def __init__(self):
        super().__init__()
        self.depth = self.count = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 128 or self.count > 600_000:
            raise ValueError("Word 文件结构过大或嵌套过深，请分卷后导入。")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)

    def doctype(self, name, pubid, system):
        raise ValueError("Word 文件含无法处理的 XML 文档类型声明。")


def _xml(archive, name, limit):
    part = archive.getinfo(name)
    if part.flag_bits & 1:
        raise ValueError("Word 文件受密码保护，请在 Word 中另存为未加密的 DOCX。")
    if part.file_size > limit:
        raise ValueError("Word 正文结构超过导入上限，请分卷后导入。")
    with archive.open(part) as source:
        return ET.parse(source, parser=ET.XMLParser(target=_WordTree())).getroot()


def read_docx(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """返回 (原文位置, 可见正文) 列表及导入说明。空文本代表有内容须人工核对。"""
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError("文件可能已加密或实际为旧版 Word 格式，请打开后另存为未加密的 DOCX。")
    try:
        with ZipFile(BytesIO(data)) as archive:
            parts = archive.namelist()
            if len(parts) > 20_000 or len(parts) != len(set(parts)):
                raise ValueError("Word 包含过多或重名的内部部件，请重新另存为 DOCX。")
            content_types = _xml(archive, "[Content_Types].xml", 2 * 1024 * 1024)
            mains = [item.get("PartName", "").lstrip("/") for item in content_types
                     if item.get("ContentType") == _DOC_TYPE]
            if len(mains) != 1:
                raise ValueError("文件不是有效的 DOCX 正文文档，请另存为 .docx 后导入。")
            root = _xml(archive, mains[0], 48 * 1024 * 1024)
    except (BadZipFile, KeyError, OSError, ET.ParseError, RuntimeError, NotImplementedError, zlib.error):
        raise ValueError("无法读取 Word 文件，请检查文件是否损坏、加密或扩展名有误。") from None

    ns = next(("{" + uri + "}" for uri in _WORD_NAMESPACES if root.tag == "{" + uri + "}document"), None)
    if not ns or (body := root.find(ns + "body")) is None:
        raise ValueError("DOCX 缺少可识别的 Word 正文。")
    rows = []
    notes = {}
    revision_note = "文档含修订。已按当前正文读取插入内容、跳过删除内容；修订历史请对照原件。"
    object_note = "图片、文本框、嵌入对象或特殊结构保留了待核位置，请对照原件。"
    incomplete = {"drawing", "pict", "object", "altChunk", "sym", "subDoc"}

    def children(parent, tags):
        # 允许已知包装层（控件、修订等），不重复读取备用显示分支或删除版本。
        for child in parent:
            tag = child.tag.removeprefix(ns)
            if tag in tags or tag in incomplete or child.tag == _ALT:
                yield child
            elif tag in {"ins", "moveTo", "del", "moveFrom"}:
                notes[revision_note] = None
                if tag in {"ins", "moveTo"}:
                    yield from children(child, tags)
            elif tag in {"sdt", "sdtContent", "customXml"}:
                yield from children(child, tags)

    def paragraph_text(paragraph):
        pieces = []
        missing = False

        def visit(element):
            nonlocal missing
            tag = element.tag.removeprefix(ns)
            if tag in incomplete or element.tag == _ALT or tag.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/math}"):
                missing = True
                return
            if tag in {"del", "moveFrom", "delText"}:
                notes[revision_note] = None
                return
            if tag in {"ins", "moveTo"}:
                notes[revision_note] = None
            if tag == "r":
                props = element.find(ns + "rPr")
                if props is not None and any(
                    prop.tag in {ns + "vanish", ns + "webHidden"} and
                    prop.get(ns + "val", "true").lower() not in {"false", "0", "off"}
                    for prop in props
                ):
                    notes["已跳过标记为隐藏的 Word 文字。"] = None
                    return
            if tag == "t":
                pieces.append(element.text or "")
            elif tag in {"br", "cr"}:
                pieces.append("\n")
            elif tag in {"tab", "ptab"}:
                pieces.append("\t")
            elif tag == "noBreakHyphen":
                pieces.append("‑")
            elif tag == "softHyphen":
                pieces.append("\u00ad")
            elif tag in {"p", "r", "ins", "moveTo", "sdt", "sdtContent", "customXml",
                         "hyperlink", "fldSimple", "smartTag", "dir", "bdo"}:
                for child in element:
                    visit(child)

        visit(paragraph)
        return "".join(pieces), missing

    def add(ref, text, missing):
        if text.strip():
            rows.append((ref, text))
        if missing:
            rows.append((ref + "（未提取内容）", ""))
            notes[object_note] = None

    para_no = table_no = block_no = 0
    for block in children(body, {"p", "tbl"}):
        block_no += 1
        if block.tag == ns + "p":
            para_no += 1  # 空白段也参与编号，保持与原件的段落顺序一致。
            add(f"正文第{para_no}段", *paragraph_text(block))
        elif block.tag == ns + "tbl":
            table_no += 1
            for row_no, row in enumerate(children(block, {"tr"}), 1):
                if row.tag != ns + "tr":
                    add(f"表{table_no}第{row_no}行", "", True)
                    continue
                cells = []
                missing = False
                for cell in children(row, {"tc"}):
                    if cell.tag != ns + "tc":
                        missing = True
                        continue
                    texts = []
                    for p in children(cell, {"p", "tbl"}):
                        if p.tag == ns + "p":
                            value, skipped = paragraph_text(p)
                            texts.append(value)
                            missing |= skipped
                        else:
                            missing = True  # 嵌套表格或对象不能合并到普通单元格文字中。
                    cells.append("\n".join(texts))
                add(f"表{table_no}第{row_no}行", "\t".join(cells), missing)
            notes["Word 表格按原行读取，同一行的单元格以制表符分隔；合并、错位或嵌套的表格请核对原件。"] = None
        else:
            add(f"正文第{block_no}个内容块", "", True)

    # 附属部件对证据完整性可能有影响。仅识别其存在，不获取外链或嵌入资源。
    extras = set()
    for item in content_types:
        kind = item.get("ContentType", "").lower()
        for suffix, label in ((".header+xml", "页眉"), (".footer+xml", "页脚"),
                              (".footnotes+xml", "脚注"), (".endnotes+xml", "尾注"),
                              (".comments+xml", "批注")):
            if kind.endswith(suffix):
                extras.add(label)
    if extras:
        label = "、".join(sorted(extras))
        notes["文档含" + label + "，这些附属内容须对照原件核对。"] = None
        rows.append(("Word 附属内容（" + label + "）", ""))
    if not rows:
        rows.append(("Word 正文", ""))
        notes["未提取到正文文字，请核对原件。"] = None
    return rows, list(notes)
