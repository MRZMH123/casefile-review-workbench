"""由同名 Windows 批处理在项目虚拟环境内运行。"""
import errno
import getpass
import hashlib
import importlib.util
from pathlib import Path
import socket
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def install_requirements():
    requirements = ROOT / "requirements.txt"
    marker = Path(sys.prefix) / ".workbench-requirements"
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest().encode("ascii")
    if marker.is_file() and marker.read_bytes() == digest:
        return
    print("正在安装工作台依赖，首次安装需要访问 Python 软件包源……", flush=True)
    if importlib.util.find_spec("pip") is None:
        subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(requirements)], check=True)
    marker.write_bytes(digest)


def configure_key():
    from 卷宗审查 import settings

    if settings.config_status()["configured"]:
        return
    if sys.stdin.isatty() and sys.stdout.isatty():
        key = getpass.getpass("输入 DeepSeek API Key（隐藏输入），仅浏览工作台可直接按回车：")
        if key.strip():
            settings.save_local_key(key)
            print("密钥已加密保存到当前 Windows 账户。")
            return
    print("当前未配置密钥。可以浏览工作台，使用模型前请重新启动并输入密钥。")


def run_workbench():
    import uvicorn

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind((HOST, DEFAULT_PORT))
        except OSError as exc:
            if exc.errno not in (errno.EADDRINUSE, errno.EACCES) and exc.winerror not in (10048, 10013):
                raise
            listener.bind((HOST, 0))
            print(f"默认端口 {DEFAULT_PORT} 不可用，已改用其他本机端口。")
        port = listener.getsockname()[1]
        url = f"http://{HOST}:{port}/"

        config = uvicorn.Config("卷宗审查.api:app", host=HOST, port=port, proxy_headers=False)
        server = uvicorn.Server(config)
        print(f"服务就绪后，在浏览器中打开 {url}\n保留此窗口。按 Ctrl+C 关闭工作台。", flush=True)
        server.run(sockets=[listener])
        return 0 if server.started else 1


def main():
    if Path(sys.prefix).resolve() != ROOT / ".venv":
        print("请双击同目录的“启动工作台.cmd”。")
        return 1
    install_requirements()
    configure_key()
    return run_workbench()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n工作台已关闭。")
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        sys.exit(1)
