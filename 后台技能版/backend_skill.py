"""在后台调用中启用项目随附的证据审查方法。"""
from functools import lru_cache
from pathlib import Path

from 卷宗审查.settings import ConfigurationError

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "evidence-audit-pipeline"
MAPPING = ROOT / "evidence-mapping-l3"


@lru_cache(maxsize=24)
def resource(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ConfigurationError(f"后台技能缺少资源 {path.name}") from exc


def section(body, start, end):
    return body[body.index(start):body.index(end, body.index(start) + len(start))]


def bind_skill(complete):
    def guided(messages):
        return complete(messages)

    from .case_router import audit_case
    guided.audit_case = lambda case: audit_case(case, complete)
    def classify_report(task, data, validate):
        from .skill_review import ask
        rules = section(resource(MAPPING / "SKILL.md"), "## 4. 三步", "## 5. 产物格式")
        return ask(complete, rules, task, data, validate)
    guided.classify_report = classify_report
    return guided


def enable(app, get_complete):
    def with_skill():
        return bind_skill(get_complete())

    app.dependency_overrides[get_complete] = with_skill
