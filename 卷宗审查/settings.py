"""服务端的 DeepSeek 模型适配。Windows 本机可用当前用户凭据加密保存密钥。"""
import ctypes
import getpass
import os
import time
import logging
from ctypes import wintypes
from pathlib import Path
from tempfile import NamedTemporaryFile

from 第一层准确性评测.model_io import Provider, TransientModelError


ENDPOINT = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"  # 官方 API 对 DeepSeek-V4.1-Flash-1017 的模型标识


class ConfigurationError(RuntimeError):
    """密钥不可用时交给 HTTP 边界返回配置错误。"""


class _DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data, *, decrypt):
    """由 Windows DPAPI 加密或解密。只有保存时的 Windows 用户可以解开。"""
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    action = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    blob_pointer = ctypes.POINTER(_DataBlob)
    action.argtypes = [blob_pointer, ctypes.c_void_p, blob_pointer, ctypes.c_void_p,
                       ctypes.c_void_p, wintypes.DWORD, blob_pointer]
    action.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = _DataBlob(len(data), buffer)  # source 为输入，result 为系统分配的输出
    result = _DataBlob()
    if not action(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ConfigurationError("Windows 无法读取或保存当前用户的模型密钥。")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


def _key_path():
    return Path(os.environ["LOCALAPPDATA"]) / "LegalEvidenceReview" / "deepseek.dpapi"


def save_local_key(value):
    """加密后原子替换文件。密钥不会进入仓库、命令行参数或日志。"""
    if os.name != "nt" or not value.strip():
        raise ConfigurationError("Windows 本机保存需要非空密钥；其他平台请设置 DEEPSEEK_API_KEY。")
    encrypted = _dpapi(value.strip().encode("utf-8"), decrypt=False)
    path = _key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    output = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(output.name)
    try:
        with output:
            output.write(encrypted)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def get_secret():
    """使用环境变量或当前 Windows 用户的加密文件。"""
    configured = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if configured or os.name != "nt":
        return configured
    try:
        encrypted = _key_path().read_bytes()
    except FileNotFoundError:
        return ""
    except (OSError, KeyError):
        raise ConfigurationError("无法访问本机密钥文件。") from None
    try:
        return _dpapi(encrypted, decrypt=True).decode("utf-8")
    except UnicodeError:
        raise ConfigurationError("本机密钥文件无效。") from None


def config_status():
    """健康接口只公开模型名、配置状态，连通性由实际业务调用检验。"""
    try:
        configured = bool(get_secret())
    except ConfigurationError:
        configured = False
    return {"id": MODEL, "configured": configured}


def get_complete():
    """FastAPI 依赖。各业务层共用 complete(messages) 取得模型的原始 JSON 文本。"""
    key = get_secret()
    if not key:
        raise ConfigurationError("尚未设置模型密钥。")
    provider = Provider(ENDPOINT, MODEL, key=key, timeout=90, json_mode=True)

    def complete(messages, *, stream=False):
        # messages 为系统约束和本批材料；content 为模型答复，先由调用层校验再采用。
        for attempt in range(3):
            try:
                content, _ = provider.ask(messages, stream=True) if stream else provider.ask(messages)
                return content
            except TransientModelError as error:
                if attempt==2:
                    raise
                logging.getLogger("uvicorn.error").warning("上游服务暂时失败，第 %d 次重试：%s",attempt+1,error)
                time.sleep(2**attempt)

    complete.stream = lambda messages: complete(messages, stream=True)
    return complete


if __name__ == "__main__":
    save_local_key(getpass.getpass("输入 DeepSeek API Key（隐藏输入）："))
    print("已保存到当前 Windows 用户的加密配置。")
