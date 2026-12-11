"""从带 PaddleOCR 的 Windows Python 环境和三个推理模型生成独立的本机工作进程。"""
import argparse
import os
import shutil
import struct
import sys
import sysconfig
import time
from importlib.metadata import distributions
from pathlib import Path
from tempfile import TemporaryDirectory


MODELS = ("PP-DocLayout-S_infer", "PP-OCRv4_mobile_seal_det_infer", "PP-OCRv4_mobile_rec_infer")


def prepare(models, destination):
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("需要装有 PaddleOCR 的 Windows x64 Python 3.12 环境")
    if destination.exists():
        raise FileExistsError(destination)
    packages = Path(sysconfig.get_paths()["purelib"])
    if not (packages / "paddleocr").is_dir():
        raise RuntimeError("请用安装 PaddleOCR 的解释器执行此脚本")
    base = Path(sys.base_prefix)
    with TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "runtime"
        python = stage / "python"
        python.mkdir(parents=True)
        for source in [base / "python.exe", base / "LICENSE.txt", *base.glob("*.dll")]:
            shutil.copy2(source, python)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "site-packages")
        for folder in ("DLLs","Lib"):
            shutil.copytree(base / folder, python / folder, ignore=ignore)
        (python / "python312._pth").write_text(".\nLib\nDLLs\nLib/site-packages\nimport site\n", encoding="ascii")
        for dist in distributions(path=[str(packages)]):
            for entry in dist.files or []:
                rel = Path(entry)
                if (rel.is_absolute() or ".." in rel.parts or "__pycache__" in rel.parts
                        or rel.name == "direct_url.json" or rel.suffix == ".pyc"):
                    continue
                src = packages / rel
                dst = python / "Lib/site-packages" / rel
                if src.is_file() and not dst.exists():
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(src,dst)
        for name in MODELS:
            source = models / name
            for f in ("inference.json","inference.pdiparams","inference.yml"):
                if not (source / f).is_file():
                    raise FileNotFoundError(source / f)
            shutil.copytree(source, stage / "models" / name)
        for attempt in range(20):
            try:
                stage.rename(destination)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent/"印章运行环境")
    args=parser.parse_args()
    prepare(args.models,args.out)
