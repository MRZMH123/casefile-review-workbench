"""卷宗审查 HTTP 入口。本机调试可监听 127.0.0.1，对外服务使用独立的访问令牌。

plan 仅传目录给模型；review 读取已脱敏正文。换队和人工复核从服务端快照重算，
不需要模型密钥。服务地址和认证只从后端配置读取。
"""
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, model_validator

from 第一层准确性评测.model_io import load_skill, request_messages
from 第一层准确性评测.planning import build_request, inspect_plan
from 第一层准确性评测.reading_core import ConfirmedIdentity, MentionId
from .case_store import RevisionConflict, load_case, save_case
from .document_import import MAX_UPLOAD, import_document, validate_filename
from . import seal_store
from .layer3 import move_card, reassign_card
from .filing import filing_sources
from .report_view import review_rows, structured_report
from .report_export import docx_report, markdown_report, pdf_report
from .report_matching import file_dockets, match_case, match_issue, report_cards, source_choices
from .layer4 import generate_report, render_markdown
from .model_hooks import EvidenceGroupError, derive_issues, make_extractor, make_proposer, suggest_case_type
from .settings import ConfigurationError, config_status, get_complete
from .workflow import run_review
from .pipeline_board import board_inputs

app = FastAPI(title="卷宗证据审查", version="1.0")
# 网页、脚本和业务接口由同一服务提供；模型密钥只由服务器读取。
WEB_DIR = Path(__file__).resolve().parent / "web"
app.mount("/assets", StaticFiles(directory=WEB_DIR), name="web_assets")


@app.get("/", include_in_schema=False)
def workspace():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})


service_bearer = HTTPBearer(auto_error=False, scheme_name="ReviewServiceToken",
                            description="填写部署方提供的服务访问令牌")


async def authorize(request: Request, auth: Optional[HTTPAuthorizationCredentials] = Depends(service_bearer)):
    """自建服务令牌只校验调用方身份；上游模型凭据仅在模型适配器中使用。"""
    # peer 是 TCP 对端地址。部署时使用 --no-proxy-headers，保证中间件取得原始连接地址。
    token = os.environ.get("LEGAL_REVIEW_SERVICE_TOKEN", "")
    if token:
        if not auth or not hmac.compare_digest(auth.credentials.encode(), token.encode()):
            raise HTTPException(401, "需要有效的服务访问令牌。", headers={"WWW-Authenticate": "Bearer"})
    else:
        peer = request.client.host if request.client else ""
        try:
            local = ipaddress.ip_address(peer).is_loopback
        except ValueError:
            local = peer == "testclient"
        if not local:
            raise HTTPException(403, "对外服务须配置服务访问令牌。")


business = APIRouter(dependencies=[Depends(authorize)])


@app.exception_handler(ConfigurationError)
async def model_not_configured(request, exc):
    return JSONResponse({"detail": "上游模型配置不完整，请由服务管理员核对。"}, status_code=503)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # loc 是错误字段的位置。只回显定位和类型，防止响应带出卷宗原文或误填的令牌。
    errors = [{"loc": item["loc"], "type": item["type"]} for item in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpanInput(Input):
    ref: str = Field(min_length=1, description="材料中的原页段编号")
    kind: str = Field(min_length=1, description="身份、问、答、记录等原文类别")
    text: str = Field(description="逐字原文，识别失败可留空")


class UnitInput(Input):
    document: str = Field(min_length=1, description="本案材料名")
    context: List[SpanInput] = Field(default_factory=list, description="辅助理解的身份或表头")
    body: List[SpanInput] = Field(description="本次处理的完整问答或交易行")


class ImportEdit(Input):
    document: str
    ref: str
    before_kind: str
    before_text: str
    after_kind: str
    after_text: str


Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class PdfLine(Input):
    """原页左上角为原点。原始行文、置信分和位置不随人工改字变化。"""
    id: str = Field(min_length=1)
    page: int = Field(ge=1)
    polygon: List[tuple[Coordinate, Coordinate]] = Field(min_length=4, max_length=4)
    original_text: str
    method: Literal["native", "ocr"]
    confidence: Optional[Coordinate] = None
    needs_review: bool


class PdfSource(Input):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    lines: Dict[str, PdfLine]       # 行编号 → 识别结果及原页坐标
    refs: Dict[str, List[str]]      # 业务页段 → 对应的物理行号
    drafts: Dict[str, str]          # 分段时的原始文字，即使识别分数低也保留


class CaseInput(Input):
    seal_sources: Dict[str, Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(default_factory=dict)
    id: str = Field(min_length=1, description="案件编号")
    type: str = Field(min_length=1, description="案由")
    units: List[UnitInput] = Field(description="保留原文锚点的脱敏材料单元")
    import_warnings: List[str] = Field(default_factory=list, description="导入时的版式及内容覆盖提醒")
    import_edits: List[ImportEdit] = Field(default_factory=list, description="原文定位对应的导入校对历史")
    pdf_sources: Dict[str, PdfSource] = Field(default_factory=dict, description="按材料名保存的 PDF 指纹、原页行和识别稿")

    @model_validator(mode="after")
    def check_pdf_review(self):
        if not self.pdf_sources:
            return self  # 旧 JSON 和 Word 材料沿用原输入约定。
        spans, edits, document_refs = {}, {}, {}
        for unit in self.units:
            if unit.document in self.pdf_sources:
                for span in unit.context + unit.body:
                    key = (unit.document, span.ref)
                    if spans.setdefault(key, span) != span:
                        raise ValueError("同一 PDF 页段出现不同正文。")
                    document_refs.setdefault(unit.document, set()).add(span.ref)
        for edit in self.import_edits:
            if edit.document in self.pdf_sources:
                key = (edit.document, edit.ref)
                if key not in spans:
                    raise ValueError("PDF 校对记录缺少对应页段。")
                edits.setdefault(key, []).append(edit)
        for document, source in self.pdf_sources.items():
            refs = document_refs.get(document, set())
            if not refs or refs != source.refs.keys() or refs != source.drafts.keys():
                raise ValueError("PDF 行索引与本案页段不一致。")
            if any(key != line.id for key, line in source.lines.items()):
                raise ValueError("PDF 原页行编号不一致。")
            for ref, ids in source.refs.items():
                if any(key not in source.lines for key in ids):
                    raise ValueError("PDF 页段引用未登记的原页行。")
                pending = any(source.lines[key].needs_review for key in ids)
                text = "" if pending else source.drafts[ref]
                kind = "待核" if pending else None
                for edit in edits.get((document, ref), []):
                    if edit.before_text != text or (kind is not None and edit.before_kind != kind):
                        raise ValueError("PDF 人工校对记录无法衔接。")
                    text, kind = edit.after_text, edit.after_kind
                    if bool(text.strip()) == (kind == "待核"):
                        raise ValueError("PDF 人工校对的文字与页段类别不一致。")
                span = spans[document, ref]
                if span.text != text or (kind is not None and span.kind != kind):
                    raise ValueError("PDF 页段正文与识别稿或最新校对稿不一致。")
        return self


class IssueInput(Input):
    id: str = Field(min_length=1, description="待证事实编号")
    label: str = Field(min_length=1, description="待证事实的陈述式名称")
    supplement: Optional[str] = None
    mapping_complete: bool = Field(default=False, description="已完成该争点的证据匹配")
    evidence_groups: Optional[List[List[str]]] = Field(default=None, description="指定并排对照的证据编号组")


class CorrectionInput(Input):
    case_id: str = Field(description="所属案件编号")
    document: str = Field(description="选中的材料名")
    ref: str = Field(description="原句所在页段")
    records: List[Dict[str, Any]] = Field(description="该处人工采用的完整事件列表，空列表可撤销摘录")
    reviewer: str = Field(min_length=1, description="复核人")
    reason: str = Field(min_length=1, description="补录或撤销理由")


class MentionInput(Input):
    case: str = Field(description="案件编号")
    document: str = Field(description="材料名")
    ref: str = Field(description="原文页段")
    start: int = Field(ge=0, description="在页段原文中起始字符的位置，从 0 开始")
    end: int = Field(gt=0, description="在页段原文中结束的位置，不含该字符")


class IdentityInput(Input):
    entity_id: str = Field(min_length=1, description="人工确认后的人员标识")
    members: List[MentionInput] = Field(description="经确认指向该人的各处原文提及")
    document: str = Field(description="确认身份的依据材料")
    ref: str = Field(description="确认身份的依据页段")
    quote: str = Field(description="确认身份所依据的逐字原句")

    def as_group(self):
        members = tuple(MentionId(**m.model_dump()) for m in self.members)
        return ConfirmedIdentity(self.entity_id, members, self.document, self.ref, self.quote)


class PlanRequest(Input):
    case: CaseInput


class ClassificationRequest(Input):
    units: List[UnitInput] = Field(min_length=1)


class ReviewRequest(PlanRequest):
    issues: Optional[List[IssueInput]] = Field(default=None, description="省略时由第二层已读材料归纳，重审沿用已保存事项")
    plan: Optional[Dict[str, Any]] = Field(default=None, description="可提交经过人工修改的第一层计划")
    expected_revision: int = Field(default=0, ge=0, description="新案为 0，重算使用上次返回的版本号")
    corrections: List[CorrectionInput] = Field(default_factory=list, description="本次新增的人工摘录修正")
    confirmed_groups: Optional[List[IdentityInput]] = Field(default=None,
        description="全部人工身份确认分组；省略则沿用上版，空列表表示撤销全部分组")


class MoveRequest(Input):
    case_id: str
    expected_revision: int = Field(ge=1)
    issue_id: str
    evidence_id: str
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    column: Optional[str] = Field(default=None, description="在同一个争点内换到的列")
    from_column: Optional[str] = None
    peers: List[str] = Field(default_factory=list, description="冲突对端的证据编号")
    to_issue_id: Optional[str] = Field(default=None, description="跨争点改挂的目标争点")
    move_id: Optional[str] = Field(default=None, description="同一操作的重试可使用相同编号")


class DecisionInput(Input):
    issue_id: str
    status: Literal["已获充分支撑", "支撑不足", "因证据能力问题不予采信"]
    evidence_ids: List[str]
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class CaseMatchRequest(Input):
    case_id: str
    expected_revision: int = Field(ge=1)
    source_case_id: str
    source_revision: int = Field(ge=1)
    document: str


class MatchRequest(CaseMatchRequest):
    issue_id: str


class ReportRequest(Input):
    case_id: str
    expected_revision: Optional[int] = Field(default=None, ge=1)
    decisions: List[DecisionInput] = Field(default_factory=list, description="本次新增的人工复核意见")
    format: Literal["json", "markdown"] = "json"


@app.exception_handler(RevisionConflict)
async def stale_revision(request, exc):
    return JSONResponse(status_code=409, content={"detail": "案件版本已更新，请读取最新快照后再修改。"})


def _load(case_id, expected_revision=None):
    saved = load_case(case_id)
    if saved is None:
        raise HTTPException(404, "未找到该案件。")
    if expected_revision is not None and saved["revision"] != expected_revision:
        raise RevisionConflict()
    return saved


def _public(saved):
    # _corrections 是服务端用于重放的原始修正记录；对外的修改历史在 extraction 中。
    result = {key: value for key, value in saved.items() if not key.startswith("_")}
    result["board"] = dict(saved["board"], filing_sources=filing_sources(saved))
    result["review_rows"] = review_rows(saved, result["board"]["filing_sources"])
    result["report_layout"] = structured_report(saved, result["review_rows"])
    return result


def create_plan(case, complete):
    """第一层。只发送目录与任务目标，计划无效时把结构化错误反馈给同一个 Skill 一次。"""
    instructions, schema, _ = load_skill("legal-task-planner")
    # instructions = Skill 的任务说明，schema = 模型计划应遵循的结构；
    # payload = 脱敏目录及处理目标，feedback = 上一轮本地校验返回的错误。
    payload = build_request(case)
    feedback = None
    for attempt in (1, 2):
        try:
            raw = complete(request_messages(schema, payload, instructions, feedback))
        except (RuntimeError, TimeoutError, ConnectionError):
            raise HTTPException(502, "任务拆解的模型调用失败。") from None
        try:
            plan = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            plan = None
        inspection = inspect_plan(case, plan)
        if inspection["valid"]:
            return {"case_id": case["id"], "plan": plan, "attempts": attempt}
        feedback = inspection["errors"]
    raise HTTPException(502, {"message": "模型计划在重试后仍不符合该案材料目录。",
                              "errors": feedback, "attempts": 2})


@app.get("/health")
def health():
    """只显示启动与配置状态；不会向模型服务探测或回显认证信息。"""
    return {"status": "ok", "model": config_status()}


_BINARY_BODY = {"requestBody": {"required": True, "content": {
    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
}}}


async def _upload_chunks(request, filename):
    """解析与指纹核对共用文件名和大小限制。"""
    try:
        validate_filename(filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    size = request.headers.get("content-length")
    if size and size.isdecimal() and int(size) > MAX_UPLOAD:
        raise HTTPException(413, "单个文件超过 64 MiB，请分卷导入。")
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_UPLOAD:
            raise HTTPException(413, "单个文件超过 64 MiB，请分卷导入。")
        yield chunk
    if not received:
        raise HTTPException(422, "文件为空，请重新选择。")


@business.post("/import/fingerprint", openapi_extra=_BINARY_BODY)
async def fingerprint_pdf(request: Request, filename: str):
    """HTTP 局域网浏览器缺少 Web Crypto 时，在工作台逐块核对文件字节，无需再识别。"""
    digest = hashlib.sha256()
    async for chunk in _upload_chunks(request, filename):
        digest.update(chunk)
    return {"sha256": digest.hexdigest()}


@business.post("/import/document", openapi_extra=_BINARY_BODY)
async def import_case_document(request: Request, filename: str):
    """按上传内容识别 Word、PDF 和卷宗 JSON，返回材料单元或完整卷宗。"""
    data = bytearray()
    async for chunk in _upload_chunks(request, filename):
        data.extend(chunk)
    try:
        payload = bytes(data)
        result = await run_in_threadpool(import_document, filename, payload)
        if result.get("format") in ("pdf","docx"):
            try:
                result["seal_detection"] = await run_in_threadpool(seal_store.scan,payload,result["format"])
            except ValueError as exc:
                result.setdefault("warnings", []).append("印章待核：" + str(exc))
        return result
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@business.get("/seals/{key}")
def seal_manifest(key: str):
    try:
        return dict(key=key,**seal_store.manifest(key))
    except (FileNotFoundError,ValueError):
        raise HTTPException(404,"未找到此原件的印章检测记录")


@business.get("/seals/{key}/page/{page}")
def seal_page(key: str,page: int):
    record=seal_manifest(key)
    if not any(s["page"]==page for s in record["seals"]):
        raise HTTPException(404,"无此印章页")
    return FileResponse(seal_store.directory(key)/f"page-{page}.jpg",media_type="image/jpeg",
                        headers={"Cache-Control":"private, no-store"})


@business.post("/case-type")
def classify_case(body: ClassificationRequest, complete: Callable = Depends(get_complete)):
    try:
        return suggest_case_type(body.units, complete)
    except (ValueError, TypeError, RuntimeError, TimeoutError, ConnectionError):
        raise HTTPException(502, "案由识别失败，可重新识别或人工核定。") from None


@business.post("/plan")
def plan_case(body: PlanRequest, complete: Callable = Depends(get_complete)):
    """按本案目录生成任务拆解计划。"""
    return create_plan(body.case.model_dump(exclude={"seal_sources"}), complete)


@business.post("/review")
def review_case(body: ReviewRequest, complete: Callable = Depends(get_complete)):
    """逐层运行审查并将卷宗台账、证据看板、报告保存为同一个版本。"""
    case = body.case.model_dump(mode="json")
    previous = load_case(case["id"])
    if (previous["revision"] if previous else 0) != body.expected_revision:
        raise RevisionConflict()
    prior_source = (previous or {}).get("_source_case") or {}
    visual_keys=case.pop("seal_sources")
    if previous and visual_keys != prior_source.get("seal_sources",{}):
        raise HTTPException(422,"已归档材料的印章来源发生变化")
    documents={u["document"] for u in case["units"]}
    if any(name not in documents or key != case["pdf_sources"].get(name,{}).get("sha256",key)
           for name,key in visual_keys.items()):
        raise HTTPException(422,"印章记录无法与来源材料对应")
    seal_results={name:seal_manifest(key) for name,key in visual_keys.items()}
    known_pdfs = prior_source.get("pdf_sources") or {}
    if known_pdfs:
        if any(case["pdf_sources"].get(doc) != old for doc, old in known_pdfs.items()):
            raise HTTPException(422, "已归档 PDF 的指纹、原始识别稿或行定位发生变化，请重新核对原件。")
        previous_edits = prior_source.get("import_edits", [])
        if case["import_edits"][:len(previous_edits)] != previous_edits:
            raise HTTPException(422, "已保存的校对历史与提交的稿件不一致。")
    issues = [i.model_dump(exclude_none=True) for i in body.issues or []]
    if len({i["id"] for i in issues}) != len(issues):
        raise HTTPException(422, "同一案件的争点编号须唯一。")
    # 手工调整的计划也需通过同一套覆盖范围和依赖关系检查。
    if body.plan is None:
        plan = create_plan(case, complete)["plan"]
    else:
        plan = body.plan
        inspection = inspect_plan(case, plan)
        if not inspection["valid"]:
            raise HTTPException(422, {"message": "提交的任务计划无效。", "errors": inspection["errors"]})
    edits = (previous["_corrections"] if previous else []) + [c.model_dump() for c in body.corrections]
    # edits = 各版累计的人工摘录，groups = 当前确认的人员分组；
    # moves = 历史换队，decisions = 历史复核结论。重审时将它们交回相应业务层。
    groups = body.confirmed_groups
    if groups is None:
        groups = [IdentityInput.model_validate(g) for g in previous.get("_confirmed_groups", [])] if previous else []
    moves = previous["board"]["moves"] if previous else ()
    decisions = previous["report"]["decision_history"] if previous else ()

    propose = make_proposer(complete)
    def generate_issues(extraction):
        try:
            return derive_issues(extraction, complete)
        except (ValueError, TypeError):
            raise HTTPException(502, "待证事实生成结果未通过校验，请重新审查。") from None

    if body.issues is None:
        issues = list(previous["board"]["issues"].values()) if previous else generate_issues

    def suggest(extraction, current_issues):
        try:
            return list(propose(extraction, current_issues))
        except EvidenceGroupError as exc:
            raise HTTPException(422, str(exc)) from None
        except (ValueError, TypeError, KeyError):
            raise HTTPException(502, "第三层候选关系未能通过格式或原文校验。") from None

    audit_case = getattr(complete, "audit_case", None)
    audit = None
    if audit_case is not None:
        try:
            audit = audit_case(case)
        except (ValueError, KeyError, TypeError, RuntimeError, TimeoutError, ConnectionError) as exc:
            raise HTTPException(502, "证据技能未完成，保留原案件版本。" + str(exc)[:500]) from None
    extract = make_extractor(complete)
    if audit and audit.get("pipeline"):
        issues,extract,suggest = board_inputs(audit)
    try:
        result = run_review(case, plan, issues, extract=extract, proposals=suggest,
                            corrections=edits, confirmed_groups=[g.as_group() for g in groups],
                            moves=moves, decisions=decisions, audit=audit)
    except (RuntimeError, TimeoutError, ConnectionError):
        raise HTTPException(502, "模型服务调用失败，未替换原案件快照。") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(422, "材料、人工摘录或历史操作无法与当前原文及争点对应。") from None
    if audit is not None:
        result["evidence_audit"] = audit
    case["seal_sources"]=visual_keys
    result.update(case_id=case["id"], revision=body.expected_revision+1, plan=plan, _source_case=case,seal_results=seal_results,
                  _corrections=edits, _confirmed_groups=[g.model_dump() for g in groups])
    if (audit or {}).get("mapping_skill") == "evidence-mapping-l3" and audit.get("report_sources"):
        headers = file_dockets(result)
        numbers = {headers.get(name) for name in audit["report_sources"]} - {None}
        local = [dict(case_id=case["id"], revision=result["revision"], document=name)
                 for name, number in headers.items() if name not in audit["report_sources"] and number in numbers]
        choices = local + [c for c in source_choices(result) if c["case_id"] != case["id"]]
        prior = (previous or {}).get("report_original", {})
        chosen = next((c for c in choices if c["case_id"] == prior.get("source_case_id") and
                       c["document"] == prior.get("document") and (c in local or
                       c["revision"] == prior.get("source_revision"))), None)
        if not prior and len(choices) == 1:
            chosen = choices[0]
        if chosen:
            primary = result if chosen in local else _load(chosen["case_id"], chosen["revision"])
            result = match_case(result, primary, chosen["document"], complete.classify_report)
        elif choices or prior:
            result["match_warnings"] = {i: "请为全案确认同案原卷及版本。" for i in result["board"]["issues"]
                                        if report_cards(result, i)}
    if previous and previous.get("supplement_history"):
        result["supplement_history"] = [r for r in previous["supplement_history"] if
            previous["board"]["issues"].get(r["issue_id"],{}).get("label") ==
            result["board"]["issues"].get(r["issue_id"],{}).get("label") and r["issue_id"] in result["board"]["issues"]]
    original = result.get("report_original")
    source_version = (original["source_case_id"],original["source_revision"]) if original and original["source_case_id"] != case["id"] else None
    saved = save_case(case["id"], body.expected_revision, result, source_version=source_version)
    return _public(saved)


@business.get("/cases/{case_id:path}")
def read_case(case_id: str, include_source: bool = False):
    """读取数据库中的最新案件快照及版本号。"""
    saved = _load(case_id)
    public = _public(saved)
    if include_source:
        # 保留原材料问答分组，用于重新打开案件后的人工补录。旧快照仍能查看与换队。
        public["source_case"] = saved.get("_source_case")
    return public


@business.get("/board/originals")
def matching_originals(case_id: str, issue_id: str):
    saved = _load(case_id)
    if issue_id not in saved["board"]["issues"]:
        raise HTTPException(422, "争点不存在。")
    return source_choices(saved, issue_id)


@business.get("/board/case-originals")
def case_originals(case_id: str):
    return source_choices(_load(case_id))


@business.post("/board/preclassify-case")
def preclassify_case(body: CaseMatchRequest, complete: Callable = Depends(get_complete)):
    saved = _load(body.case_id, body.expected_revision)
    primary = _load(body.source_case_id, body.source_revision)
    try:
        updated = match_case(saved, primary, body.document, complete.classify_report)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return _public(save_case(body.case_id, body.expected_revision, updated,
                             source_version=(body.source_case_id, body.source_revision)))


@business.post("/board/preclassify")
def preclassify_report(body: MatchRequest, complete: Callable = Depends(get_complete)):
    saved = _load(body.case_id, body.expected_revision)
    source = _load(body.source_case_id, body.source_revision)
    if body.issue_id not in saved["board"]["issues"]:
        raise HTTPException(422, "争点不存在。")
    try:
        result = match_issue(saved, body.issue_id, source, body.document, complete.classify_report)
    except ValueError as exc:
        raise HTTPException(422, str(exc)[:350]) from None
    except (RuntimeError, TimeoutError, ConnectionError, KeyError, TypeError):
        raise HTTPException(502, "第三层原卷预分类未完成，请重试。") from None
    matches = dict(saved.get("report_matches", {}))
    matches[body.issue_id] = result
    warnings = dict(saved.get("match_warnings", {}))
    warnings.pop(body.issue_id, None)
    return _public(save_case(body.case_id, body.expected_revision,
                             dict(saved, report_matches=matches, match_warnings=warnings)))


@business.post("/board/move")
def change_board(body: MoveRequest):
    """按证据编号换队或改挂到其他争点，更新审查报告并记录修改人及理由。"""
    if (body.column is None) == (body.to_issue_id is None):
        raise HTTPException(422, "column 与 to_issue_id 需选填一项。")
    if body.to_issue_id is not None and (body.from_column is not None or body.peers):
        raise HTTPException(422, "跨争点改挂只需提供目标争点。")
    saved = _load(body.case_id)
    # 相同 move_id 的重发使用已存载荷比对；即使首次回复丢失，也不重复修改或提升版本。
    prior = next((m for m in saved["board"]["moves"]
                  if body.move_id and m["move_id"] == body.move_id), None)
    if prior is None and saved["revision"] != body.expected_revision:
        raise RevisionConflict()
    kwargs = dict(reviewer=body.reviewer, reason=body.reason, move_id=body.move_id)
    try:
        if body.to_issue_id is not None:
            board = reassign_card(saved["board"], body.issue_id, body.evidence_id, body.to_issue_id, **kwargs)
        else:
            board = move_card(saved["board"], body.issue_id, body.evidence_id, body.column,
                              peers=body.peers, from_column=body.from_column, **kwargs)
        if prior:
            return _public(saved)
        report = generate_report(saved["extraction"], board, decisions=saved["report"]["decision_history"])
    except (ValueError, TypeError, KeyError):
        raise HTTPException(422, "目标争点、证据、冲突对端或操作编号无效。") from None
    return _public(save_case(body.case_id, body.expected_revision, dict(saved, board=board, report=report)))


@business.post("/report")
def case_report(body: ReportRequest):
    """读取结构化报告或导出 Markdown，也可提交有原文依据的人工复核意见。"""
    saved = _load(body.case_id, body.expected_revision)
    if body.decisions:
        if body.expected_revision is None:
            raise HTTPException(422, "提交人工复核意见须带 expected_revision。")
        decisions = saved["report"]["decision_history"] + [d.model_dump() for d in body.decisions]
        try:
            report = generate_report(saved["extraction"], saved["board"], decisions=decisions)
        except (ValueError, TypeError, KeyError):
            raise HTTPException(422, "人工意见须关联本案当前争点及可定位的证据。") from None
        saved = save_case(body.case_id, body.expected_revision, dict(saved, report=report))
    if body.format == "markdown":
        view = structured_report(saved, review_rows(saved, filing_sources(saved)))
        content = markdown_report(view)
        if not (saved.get("evidence_audit") or {}).get("pipeline"):
            # 早期案件还提供证据编号跳转和逐字原句，保留为可展开的回查清单。
            content += "\n<details><summary>回查审查清单所引原文</summary>\n\n"
            content += render_markdown(saved["report"]).partition("\n")[2].lstrip() + "\n</details>\n"
        return PlainTextResponse(content, media_type="text/markdown",
                                 headers={"X-Case-Revision": str(saved["revision"])})
    return {"case_id": body.case_id, "revision": saved["revision"], "report": saved["report"]}


class SupplementRequest(Input):
    task_id: str = Field(default='manual', min_length=1, max_length=160)
    case_id: str
    expected_revision: int = Field(ge=1)
    issue_id: str
    text: str = Field(min_length=1)
    status: Literal["待补充", "已补充", "无需补充"]
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)


@business.post("/board/supplement")
def update_supplement(body: SupplementRequest):
    saved = _load(body.case_id, body.expected_revision)
    if body.issue_id not in saved["board"]["issues"] or not all(x.strip() for x in (body.text,body.reviewer,body.reason)):
        raise HTTPException(422,"请核对争点、补证事项、复核人和修改理由。")
    entry = body.model_dump(exclude={"case_id","expected_revision"})
    entry["revision"] = body.expected_revision + 1
    return _public(save_case(body.case_id, body.expected_revision,
                  dict(saved,supplement_history=[*saved.get("supplement_history",[]),entry])))


@business.get("/report/export")
def export_report(case_id: str, expected_revision: int, format: Literal["docx","pdf"]):
    saved = _load(case_id,expected_revision)
    view = structured_report(saved,review_rows(saved,filing_sources(saved)))
    try:
        content = docx_report(view) if format == "docx" else pdf_report(view)
    except RuntimeError as exc:
        raise HTTPException(503,str(exc)) from None
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if format=="docx" else "application/pdf"
    return Response(content, media_type=mime, headers={"Content-Disposition":f'attachment; filename="review.{format}"',
                    "Cache-Control":"no-store","X-Case-Revision":str(saved["revision"])})


app.include_router(business)

from 后台技能版.backend_skill import enable

enable(app, get_complete)
