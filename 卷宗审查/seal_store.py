"""本机视觉产物按原件 SHA-256 保存；页图及结果全部就绪后才发布。"""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from zipfile import ZipFile
from io import BytesIO
from xml.etree import ElementTree as ET

HERE=Path(__file__).resolve().parent
LOCK=Lock()

def runtime_directory():
    home = Path(sys.executable).parent if getattr(sys, "frozen", False) else HERE.parent
    return Path(os.environ.get("LEGAL_SEAL_RUNTIME") or home / "印章运行环境")

def worker_python():
    return Path(os.environ.get("LEGAL_SEAL_PYTHON") or runtime_directory() / "python" / "python.exe")

def directory(key):
    if not re.fullmatch(r"[0-9a-f]{64}",key):
        raise ValueError("无效的原件指纹")
    from .case_store import database_path
    return Path(os.environ.get("LEGAL_SEAL_STORE") or database_path().parent / "印章")/key

def manifest(key):
    return json.loads((directory(key)/"result.json").read_text(encoding="utf8"))

def check_word_links(data):
    with ZipFile(BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith(".rels"):
                for r in ET.fromstring(z.read(name)):
                    if r.get("TargetMode")=="External" and not r.get("Type","").endswith("/hyperlink"):
                        raise ValueError("Word 含外部资源，请先另存成 PDF 再做印章检测。")

def scan(data,fmt):
    key=hashlib.sha256(data).hexdigest()
    dest=directory(key)
    with LOCK:
        if dest.is_dir():
            return dict(key=key,**manifest(key))
        dest.parent.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as temp:
            tmp=Path(temp)
            pdf=tmp/"pages.pdf"
            stage=tmp/"ready"
            stage.mkdir()
            flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
            def run(command,timeout):
                subprocess.run(command,cwd=runtime_directory(),capture_output=True,check=True,
                               timeout=timeout,creationflags=flags)
            try:
                if fmt=="docx":
                    check_word_links(data)
                    word=tmp/"original.docx"
                    word.write_bytes(data)
                    run(["powershell.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",
                         str(HERE/"seal_word.ps1"),str(word),str(pdf)],120)
                else:
                    pdf.write_bytes(data)
                run([str(worker_python()),"-X","utf8",str(HERE/"seal_worker.py"),str(pdf),str(stage)],1800)
                result=json.loads((stage/"result.json").read_text(encoding="utf8"))
                try:
                    stage.rename(dest)
                except OSError:
                    if not (dest/"result.json").is_file():
                        raise
                    result=manifest(key)
                return dict(key=key,**result)
            except subprocess.CalledProcessError as e:
                logging.getLogger("uvicorn.error").error("印章检测失败 %s",e.stderr.decode("utf8","replace")[-1800:])
                raise ValueError("印章检测未完成，请核对本机模型或将材料另存为 PDF 后重试。") from e
            except (OSError,subprocess.TimeoutExpired) as e:
                raise ValueError("印章检测未完成，请检查本机转页及模型运行环境。") from e

def report_block(saved):
    docs=saved.get("seal_results",{})
    if not docs:
        return None
    rows=[]; targets=[]
    for name, record in docs.items():
        if not record["seals"]:
            rows.append([name,f'共 {record["pages"]} 页',"未检出印章","",""])
            targets.append(None)
        for seal in record["seals"]:
            rows.append([name,f'第{seal["page"]}页 · 印章{seal["number"]}',seal["status"],
                         " / ".join(seal["texts"]),", ".join(str(v) for v in seal["box"])])
            targets.append(dict(key=record["key"],**seal))
    return dict(title="原页印章检测",headers=["材料","位置","结果","章文识读稿","原页坐标（左上、右下）"],rows=rows,seal_targets=targets)

