"""第二至四层的 Python 入口。导入本包不会启动服务或调用模型。"""
from .layer2 import SourceCorrection, evidence_id, run_extraction
from .layer3 import COLUMNS, build_board, move_card, reassign_card
from .layer4 import generate_report, render_markdown
from .model_hooks import make_extractor, make_proposer
from .workflow import run_review

# __all__ = 本包公开的名称列表，列出总入口、各层函数和可供调用者使用的数据类型与常量。
__all__ = [
    "SourceCorrection", "evidence_id", "run_extraction", "COLUMNS", "build_board",
    "move_card", "reassign_card", "generate_report", "render_markdown",
    "make_extractor", "make_proposer", "run_review",
]
