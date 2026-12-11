"""在本机 CPU 上运行随包的中英文 PP-OCR 模型，返回原图像素坐标。"""
import math
from functools import lru_cache
from threading import Lock


# 同一引擎的 OpenCV/ONNX 会话和检测器有可变状态。页与页之间复用权重，串行访问。
_engine_lock = Lock()


@lru_cache(maxsize=1)
def _engine():
    # 延迟加载可缩短工作台启动时间，读取纯文字材料时无需分配模型内存。
    from onnxruntime import disable_telemetry_events
    from rapidocr_onnxruntime import RapidOCR

    disable_telemetry_events()
    # text_score 为识别结果的过滤下限。低分也要返回，供页面保留识别稿和待核标记。
    return RapidOCR(text_score=0.0, intra_op_num_threads=2, inter_op_num_threads=1)


def recognize(image):
    """image 为 PIL 图片；polygon 为该图左上角原点的四点行框，score 为引擎的行分数。"""
    try:
        with _engine_lock:
            rows, _ = _engine()(image)
    except Exception as exc:
        # 给导入层一个明确的失败信号。由它保留页码、标注待核，不能将运行失败当作空白页。
        raise RuntimeError("本地 OCR 引擎未能读取该图像。") from exc

    lines = []
    for polygon, text, confidence in rows or ():
        if not text.strip():
            continue
        score = float(confidence)
        if not math.isfinite(score):
            score = 0.0
        lines.append({"text": text, "score": min(1.0, max(0.0, score)),
                      "polygon": [[float(x), float(y)] for x, y in polygon]})
    return lines
