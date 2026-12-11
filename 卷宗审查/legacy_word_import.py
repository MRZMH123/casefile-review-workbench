"""在本机读取 Word 97–2003 二进制文档。doc-text 依据 Word 的正文结构读取。"""
from legacy_doc import ExtractionOptions, LegacyDocError, extract_text


_OLE_SIGNATURE = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")
_OPTIONS = ExtractionOptions(max_file_bytes=64 * 1024 * 1024, max_text_bytes=24 * 1024 * 1024)


def read_doc(data: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    """返回 (正文位置, 文字) 列表及导入提示。空串表示该处须核对原件。"""
    if not data.startswith(_OLE_SIGNATURE):
        raise ValueError("文件不是 Word 97–2003 二进制 DOC，请核实扩展名或另存为 DOCX。")
    try:
        result = extract_text(data, options=_OPTIONS)
    except LegacyDocError as error:
        detail = str(error).lower()
        if "encrypted" in detail or "encrypt" in detail:
            raise ValueError("DOC 文件受密码保护，请解锁后另存为未加密的 DOCX。") from None
        if "exceeds" in detail and "limit" in detail:
            raise ValueError("DOC 文件超过解析上限，请分卷后导入。") from None
        raise ValueError("DOC 文件损坏、受保护或含不支持的 Word 结构，请打开原件并另存为 DOCX。") from None

    notes = [
        "DOC 按提取后的正文段序定位，表格按行读取。页码、页眉页脚、脚注、批注、图片与附件需对照原件。",
        "旧版 DOC 的修订删除文字、隐藏文字或域指令可能出现在摘录中。提交前请与原件的最终显示版本核对。",
    ]
    if result.warnings:
        notes.append("部分 Word 结构未能完整解析，请核对原件，必要时另存为 DOCX 后导入。")
    if result.text.count("\n") >= 100_000:
        raise ValueError("DOC 正文段落过多，请分卷后导入。")

    rows = []
    has_placeholders = False
    for number, paragraph in enumerate(result.text.split("\n"), 1):
        if not paragraph.strip():
            continue
        ref = f"正文提取第{number}段"
        # doc-text 会为嵌入对象生成文字标签；整段进入待核，避免把标签或断开的句子当作原话。
        if "[嵌入文件]" in paragraph or "[嵌入文件：" in paragraph:
            has_placeholders = True
            rows.append((ref, ""))
        else:
            rows.append((ref, paragraph))
    if has_placeholders or result.metadata.get("has_embedded_objects"):
        notes.append("检测到嵌入对象，请核对附件和所在段落；含嵌入对象标签的段落已留作待核。")
    if not rows:
        rows.append(("DOC 正文（待核）", ""))
        notes.append("未提取到正文文字，请对照原件。仅含扫描图片的文档可先做文字识别。")
    return rows, notes
