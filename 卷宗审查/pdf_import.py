"""读取 PDF 文字层和扫描图，保存物理行在原页显示方向上的归一化坐标。"""
import math
import re
from contextlib import closing
from threading import Lock

import pypdfium2 as pdfium
import pypdfium2.raw as pdfraw


# PDFium 的不同文档也不能从不同线程同时调用。OCR 运行时释放这把锁。
_PDF_LOCK = Lock()
_TRANSCRIPT = re.compile(r"^\s*(?:问|答|提问|回答|询问|答复|询问人|被询问人)\s*[:：]")
_OCR_MIN_SCORE = 0.90  # 供人工优先校对，是识读指标，不代表证据真实性。
_MAX_CHARS = 8_000_000
_MAX_LINES = 100_000


def _bounds(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def _corners(box):
    x1, y1, x2, y2 = box
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def _unit(value):
    return round(min(1.0, max(0.0, value)), 7)


def _display_box(converter, box):
    # 根页面 CropBox 的非零原点和 /Rotate 均由 PDFium 原生坐标转换处理。
    points = (converter.to_bitmap(x, y) for x, y in _corners(box))
    return tuple(_unit(p / 100000) for p in _bounds(points))


def _line(text, polygon, method, confidence=None):
    return {"polygon": polygon, "original_text": text, "method": method, "confidence": confidence,
            "needs_review": (confidence is not None and confidence < _OCR_MIN_SCORE) or "\ufffd" in text}


def _native_lines(page, textpage, converter):
    lines, chars = [], []
    box = previous = None
    clip = page.get_bbox()

    def finish():
        nonlocal box, previous
        value = "".join(chars).strip()
        if value and box:
            lines.append(_line(value, _corners(_display_box(converter, box)), "native"))
        chars.clear()
        box = previous = None

    for index in range(textpage.count_chars()):
        code = pdfraw.FPDFText_GetUnicode(textpage, index)
        if code in (10, 13):
            finish()
            continue
        if not code:
            continue
        char = chr(code) if code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else "\ufffd"
        if char.isspace():
            chars.append(char)
            continue
        obj = pdfraw.FPDFText_GetTextObject(textpage, index)
        if obj and pdfraw.FPDFTextObj_GetTextRenderMode(obj) in (
                pdfraw.FPDF_TEXTRENDERMODE_INVISIBLE, pdfraw.FPDF_TEXTRENDERMODE_CLIP):
            continue  # 隐形 OCR 文字层不冒充页面可见原文；下方扫描图由 OCR 识读。
        left, bottom, right, top = textpage.get_charbox(index)
        if right <= clip[0] or top <= clip[1] or left >= clip[2] or bottom >= clip[3]:
            finish()
            continue
        if previous:
            # PDFium 有时把同一高度的两栏用一个空格拼起来，保留两个独立文字框。
            last_right, last_height = previous
            if left - last_right > max(10.0, 2.2 * max(top - bottom, last_height)):
                finish()
        char = "\ufffd" if pdfraw.FPDFText_HasUnicodeMapError(textpage, index) == 1 else char
        chars.append(char)
        previous = right, top - bottom
        box = (left, bottom, right, top) if box is None else (
            min(left, box[0]), min(bottom, box[1]), max(right, box[2]), max(top, box[3]))
    finish()
    return lines


def _images(page, converter):
    regions = []
    for obj in page.get_objects(filter=[pdfraw.FPDF_PAGEOBJ_IMAGE]):
        box = obj.get_bounds()
        # 常见于用 Form XObject 封装的扫描件，子图位置要逐层换到根页坐标。
        parent = obj.container
        while parent is not None:
            box = parent.get_matrix().on_rect(*box)
            parent = parent.container
        rect = _display_box(converter, box)
        if rect[2] > rect[0] and rect[3] > rect[1]:
            regions.append(rect)
        if len(regions) > 16:
            return [(0, 0, 1, 1)]  # 扫描页有时由许多小图拼成，整页只识别一次。
    return list(dict.fromkeys(regions))


def _has_annotation(page):
    for index in range(pdfraw.FPDFPage_GetAnnotCount(page)):
        annotation = pdfraw.FPDFPage_GetAnnot(page, index)
        if annotation:
            try:
                if pdfraw.FPDFAnnot_GetSubtype(annotation) != pdfraw.FPDF_ANNOT_LINK:
                    return True
            finally:
                pdfraw.FPDFPage_CloseAnnot(annotation)
    return False


def _snapshot(doc, index, remaining):
    """只在持有 PDF 原生锁时执行。返回的 PIL 图独立持有像素。"""
    with closing(doc[index]) as page, closing(page.get_textpage()) as textpage:
        if textpage.count_chars() > remaining:
            raise ValueError("PDF 可提取文字超过 800 万字符，请分卷导入。")
        converter = pdfium.PdfPosConv(page, (0, 0, 100000, 100000, 0))
        lines = _native_lines(page, textpage, converter)
        regions = _images(page, converter)
        annotation = _has_annotation(page)
        if not lines and (regions or next(page.get_objects(max_depth=1), None)):
            regions = [(0, 0, 1, 1)]  # 也支持文字已转曲线的页。
        if not regions:
            return lines, None, [], annotation
        width, height = page.get_size()
        if min(width, height) <= 0 or not math.isfinite(max(width, height)):
            raise ValueError("PDF 页面尺寸无效。")
        scale = min(3.0, 3000 / max(width, height))  # 逐页渲染，限制超大扫描图的常驻内存。
        with closing(page.render(scale=scale, rev_byteorder=True)) as bitmap:
            with bitmap.to_pil() as view:
                image = view.convert("RGB")
        return lines, image, regions, annotation


def _recognize(image):
    from .local_ocr import recognize
    return recognize(image)


def _area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _merge_ocr(lines, candidate):
    """重叠的文字层与截图不会重复成为两条证据；同处读数不一致时保留待核。"""
    incoming = _bounds(candidate["polygon"])
    normalized = "".join(candidate["original_text"].split()).casefold()
    for line in lines:
        current = _bounds(line["polygon"])
        joint = (max(incoming[0], current[0]), max(incoming[1], current[1]),
                 min(incoming[2], current[2]), min(incoming[3], current[3]))
        if _area(joint) <= 0.55 * min(_area(incoming), _area(current)):
            continue
        previous = "".join(line["original_text"].split()).casefold()
        if normalized == previous:
            return
        # 小框与大框只部分重合时，另一部分 OCR 文字可能有独立意义，保留两稿供校对。
        candidate["needs_review"] = line["needs_review"] = True
    lines.append(candidate)


def _scan_regions(image, regions, lines):
    """OCR 使用原页渲染图的裁片；将词行四边形平移回渲染图，再归一化。"""
    width, height = image.size
    missed = False
    for x1, y1, x2, y2 in regions:
        box = (max(0, math.floor(x1 * width) - 2), max(0, math.floor(y1 * height) - 2),
               min(width, math.ceil(x2 * width) + 2), min(height, math.ceil(y2 * height) + 2))
        with image.crop(box) as patch:
            detected = _recognize(patch)
        found = False
        for item in detected:
            text = item["text"].strip()
            if not text:
                continue
            polygon = [[_unit((x + box[0]) / width), _unit((y + box[1]) / height)]
                       for x, y in item["polygon"]]
            if len(polygon) != 4 or _area(_bounds(polygon)) <= 0:
                continue
            _merge_ocr(lines, _line(text, polygon, "ocr", float(item["score"])))
            found = True
        missed |= not found
    return missed


def _column_split(lines):
    """识别有连续留白、纵向范围重叠的两栏。参差错开的行也不能与隔栏续行拼接。"""
    boxes = [_bounds(line["polygon"]) for line in lines]
    for split in (0.5, 0.4, 0.6):
        left = [box for box in boxes if box[2] < split - 0.025]
        right = [box for box in boxes if box[0] > split + 0.025]
        if min(len(left), len(right)) < 2:
            continue
        top = max(min(box[1] for box in left), min(box[1] for box in right))
        bottom = min(max(box[3] for box in left), max(box[3] for box in right))
        if bottom - top > 0.02 and not any(
                box[0] < split < box[2] and top < (box[1] + box[3]) / 2 < bottom for box in boxes):
            return split, min(box[1] for box in left + right), max(box[3] for box in left + right)
    return None


def _rows(lines, page_number):
    # 将左、右栏或表格同一基线的文本放在同一视觉带内，避免按 PDF 绘制先后顺序串行。
    bands = []
    for line in sorted(lines, key=lambda item: _bounds(item["polygon"])[1]):
        x1, y1, x2, y2 = _bounds(line["polygon"])
        if bands and min(y2, bands[-1][1]) - max(y1, bands[-1][0]) > 0.45 * min(
                y2 - y1, bands[-1][1] - bands[-1][0]):
            bands[-1][2].append(line)
        else:
            bands.append((y1, y2, [line]))
    # 明确的流水表头才采用行式排读；其他同高多框采用分区域待核，避免跨栏拼成陈述。
    header = re.compile(r"交易日期|交易时间|交易金额|对方户名|借方金额|贷方金额|交易对手|账户余额")
    table = any(len({word for line in band for word in header.findall(line["original_text"])}) >= 2
                for _, _, band in bands)
    columns = None if table else _column_split(lines)
    page_ref = f"第{page_number}页"
    result, paragraph = [], []

    def flush():
        if paragraph:
            result.append((f"{page_ref}·第{len(result)+1}段", "\n".join(
                line["original_text"] for line in paragraph), list(paragraph)))
            paragraph.clear()

    for n, (_, _, band) in enumerate(bands, 1):
        band.sort(key=lambda line: _bounds(line["polygon"])[0])
        split_band = False
        for column, line in enumerate(band, 1):
            x1, y1, x2, y2 = _bounds(line["polygon"])
            if columns and columns[1] <= (y1+y2)/2 <= columns[2] and (x2 < columns[0] or x1 > columns[0]):
                side = "左栏" if x2 < columns[0] else "右栏"
                label = f"{side}·第{n}行" if len(band) <= 1 else f"{side}·第{n}行·片{column}"
                split_band = True
            elif len(band) == 1:
                label = f"正文·第{n}行"
            elif table:
                label = f"表格第{n}行·第{column}栏"
            else:
                region = ("左栏", "右栏")[column-1] if len(band) == 2 else f"区域{column}"
                label = f"{region}·第{n}行"
            line.update(id=f"{page_ref}·{label}", page=page_number)
        if len(band) > 1 or split_band:
            flush()
            if table:
                result.append((f"{page_ref}·表格第{n}行", "\t".join(l["original_text"] for l in band), band))
            else:
                for line in band:
                    line["needs_review"] = True
                    result.append((line["id"], line["original_text"], [line]))
            continue
        line = band[0]
        if paragraph:
            previous = _bounds(paragraph[-1]["polygon"])
            current = _bounds(line["polygon"])
            gap = current[1] - previous[3]
            if _TRANSCRIPT.match(line["original_text"]) or gap > 1.4 * max(
                    previous[3] - previous[1], current[3] - current[1]):
                flush()
        paragraph.append(line)
        if line["original_text"].rstrip('”」』').endswith(("。", "！", "？", "?", "!", "；")):
            flush()
    flush()
    return result


def read_pdf_lines(data):
    if b"%PDF-" not in data[:1024]:
        raise ValueError("文件内容不是可识别的 PDF。")
    rows = []
    notes = {"PDF 按文件页序与原页物理行定位，坐标以旋转、裁切后的可见页左上角为原点。": None}
    size = line_count = 0
    try:
        with _PDF_LOCK:
            doc = pdfium.PdfDocument(data)
        try:
            with _PDF_LOCK:
                pages = len(doc)
            if not 0 < pages <= 5000:
                raise ValueError("PDF 没有页面或超过 5000 页，请检查或分卷导入。")
            for i in range(pages):
                with _PDF_LOCK:
                    lines, image, regions, annotation = _snapshot(doc, i, _MAX_CHARS-size)
                missed = False
                if image is not None:
                    with image:
                        try:
                            missed = _scan_regions(image, regions, lines)
                        except (ImportError, OSError, RuntimeError):
                            missed = True
                            notes["部分图片的本地 OCR 无法完成，已保留待核位置。"] = None
                    notes["扫描文字来自本机 OCR。置信分只供识读校对，手写、印章和图片细节请核对原件。"] = None
                size += sum(len(l["original_text"]) for l in lines)
                line_count += max(1, len(lines))
                if size > _MAX_CHARS or line_count > _MAX_LINES:
                    raise ValueError("PDF 文字或行数过多，请分卷导入。")
                groups = _rows(lines, i+1)
                rows.extend(groups)
                if not groups:
                    rows.append((f"第{i+1}页", "", []))
                    notes["无可识读文字的页面已保留页码，可人工补录。"] = None
                if (groups and missed) or annotation:
                    rows.append((f"第{i+1}页·图片或批注区域", "", []))
                    notes["未完整识读的图片或批注已另列为待核位置。"] = None
                if any(l["needs_review"] for l in lines):
                    notes["低置信度、重叠读数不一致或版面顺序不确定处已标为待核。"] = None
        finally:
            with _PDF_LOCK:
                doc.close()
    except pdfium.PdfiumError as exc:
        if getattr(exc, "err_code", None) == pdfraw.FPDF_ERR_PASSWORD or "password" in str(exc).lower():
            raise ValueError("PDF 受密码保护，请自行解锁后重试。") from None
        raise ValueError("PDF 无法完整读取，请检查文件是否损坏，或另存为新 PDF。") from None
    return rows, list(notes)


def read_pdf(data):
    """旧调用方继续获得 (页段定位, 文字) 对。"""
    rows, warnings = read_pdf_lines(data)
    return [(ref, text) for ref, text, _ in rows], warnings
