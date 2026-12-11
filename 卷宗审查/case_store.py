"""本机案件快照。一个数据库事务同时保存摘录、人工修改后的看板及相应报告。"""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path


class RevisionConflict(Exception):
    """提交时页面所依据的 revision 已落后于数据库版本。"""


def database_path():
    # LEGAL_REVIEW_DB 可指向测试使用的临时文件。默认存入当前用户的本机数据目录。
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return Path(os.environ.get("LEGAL_REVIEW_DB") or base / "LegalDossierReview" / "cases.sqlite3")


def _connect():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS case_reviews ("
               "case_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)")
    return db


def load_case(case_id):
    """返回服务端当前快照，找不到案件时返回 None。"""
    with closing(_connect()) as db:
        row = db.execute("SELECT snapshot FROM case_reviews WHERE case_id = ?", (case_id,)).fetchone()
    return json.loads(row[0]) if row else None


def mapped_source_headers():
    """只读取已跑完要件映射的案件卷首，供用户选择同案原卷。"""
    query = """
        SELECT c.case_id, c.revision, json_extract(u.value,'$.document'), b.value,
               json_extract(c.snapshot,'$.evidence_audit.report_sources')
        FROM case_reviews c, json_each(c.snapshot,'$._source_case.units') u,
             json_each(u.value,'$.body') b
        WHERE json_extract(c.snapshot,'$.evidence_audit.mapping_skill')='evidence-mapping-l3'
          AND json_extract(b.value,'$.text') LIKE '%号%'
        ORDER BY c.rowid DESC, CAST(u.key AS INTEGER), CAST(b.key AS INTEGER)
    """
    with closing(_connect()) as db:
        for cid, revision, document, span, reports in db.execute(query):
            if document not in json.loads(reports or '[]'):
                yield cid, revision, document, json.loads(span)


def save_case(case_id, expected_revision, snapshot, source_version=None):
    """expected_revision 为 0 时新建；其余情况只在版本相符时写入。"""
    revision = expected_revision + 1
    saved = dict(snapshot, case_id=case_id, revision=revision)
    data = json.dumps(saved, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    with closing(_connect()) as db, db:
        if source_version:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM case_reviews WHERE case_id=?", (source_version[0],)).fetchone()
            if row != (source_version[1],):
                raise RevisionConflict()
        if expected_revision == 0:
            cursor = db.execute("INSERT INTO case_reviews (case_id,revision,snapshot) VALUES (?,?,?) "
                                "ON CONFLICT(case_id) DO NOTHING", (case_id, revision, data))
        else:
            cursor = db.execute("UPDATE case_reviews SET revision=?,snapshot=? WHERE case_id=? AND revision=?",
                                (revision, data, case_id, expected_revision))
        if cursor.rowcount != 1:
            raise RevisionConflict()
    return saved
