"""文件中心纯函数工具：路径构建、类型判定、流式读取与落盘、预览类型判断。

提取到独立模块便于单元测试，避免测试时触发 FastAPI 路由装饰器加载。
"""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import BinaryIO

# 上传根目录：默认 backend/uploads，可通过 .env UPLOAD_ROOT 覆盖
UPLOAD_ROOT = os.getenv("UPLOAD_ROOT", "uploads")

# 读文件、写文件的块大小
_CHUNK = 1024 * 1024

# 类型按扩展名定（审计 SEC-10）：此前记的是客户端声明的 Content-Type，声明什么就是什么。
# 认识的扩展名 → 标准类型；其余的（含没有扩展名的）按二进制流存：只下载、不预览，
# 发给被测系统时带的也是这个类型
CONTENT_TYPES: dict[str, str] = {
    # 位图图片（不含 SVG，见下面 REFUSED_EXTENSIONS）
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
    ".webp": "image/webp", ".bmp": "image/bmp",
    ".pdf": "application/pdf",
    ".txt": "text/plain", ".log": "text/plain", ".csv": "text/csv",
    ".json": "application/json", ".har": "application/json", ".xml": "application/xml",
    ".yaml": "application/yaml", ".yml": "application/yaml",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".zip": "application/zip", ".tar": "application/x-tar",
    ".gz": "application/gzip", ".tgz": "application/gzip",
    ".7z": "application/x-7z-compressed", ".rar": "application/vnd.rar",
    # 执行录屏（Playwright webm，报告页 <video> 回放）
    ".webm": "video/webm", ".mp4": "video/mp4",
}

# 能在浏览器里当页面执行、带脚本的：不收。SVG 是 XML 文档，内嵌的脚本在同源页面里就能执行；
# MHTML 是存成一个文件的网页
REFUSED_EXTENSIONS = {".html", ".htm", ".xhtml", ".shtml", ".svg", ".svgz", ".mht", ".mhtml"}

OCTET_STREAM = "application/octet-stream"

# 预览支持的 MIME 类型：位图图片和 PDF。SVG 不在内（只下载）
IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp"}
PDF_TYPE = "application/pdf"
# 执行录屏（Playwright webm，Chromium/Edge/Firefox 原生可播；报告页 <video> 回放）
VIDEO_TYPES = {"video/webm", "video/mp4"}


class UnsupportedFileType(Exception):
    """这种扩展名的文件不收（网页、SVG 一类）。extension 是小写的扩展名，带点"""

    def __init__(self, extension: str):
        super().__init__(f"unsupported file type: {extension}")
        self.extension = extension


class FileTooLarge(ValueError):
    """读着读着超过了大小上限（limit 是那个上限，字节）"""

    def __init__(self, limit: int):
        super().__init__(f"文件过大（超过 {limit} 字节）")
        self.limit = limit


def content_type_for(name: str) -> str:
    """按扩展名定类型：认识的记标准类型；网页/SVG 拒收；其余按二进制流"""
    dot = name.rfind(".")
    if dot < 0:
        return OCTET_STREAM
    ext = name[dot:].lower()
    if ext in REFUSED_EXTENSIONS:
        raise UnsupportedFileType(ext)
    return CONTENT_TYPES.get(ext, OCTET_STREAM)


def digest_and_size(fp: BinaryIO, limit: int | None = None) -> tuple[str, int]:
    """边读边算 sha256：不把整个文件读进内存。limit 有值时读着读着超了就抛 FileTooLarge"""
    digest = hashlib.sha256()
    size = 0
    while True:
        block = fp.read(_CHUNK)
        if not block:
            break
        size += len(block)
        if limit is not None and size > limit:
            raise FileTooLarge(limit)
        digest.update(block)
    return digest.hexdigest(), size


def store_physical_file(fp: BinaryIO, physical: Path) -> None:
    """把文件流落到目标位置：先写同目录临时文件（写一半失败不留半截目标文件），再原子替换"""
    physical.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(physical.parent), prefix=".upload-")
    try:
        with os.fdopen(fd, "wb") as tmp:
            shutil.copyfileobj(fp, tmp, _CHUNK)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, str(physical))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def get_backend_dir() -> Path:
    """获取 backend 目录绝对路径"""
    return Path(__file__).resolve().parent.parent.parent


def get_upload_dir() -> Path:
    """获取上传根目录绝对路径：{backend}/{UPLOAD_ROOT}/files"""
    upload_dir = get_backend_dir() / UPLOAD_ROOT / "files"
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def build_storage_path(sha256: str) -> str:
    """构建相对存储路径：files/{sha256前2位}/{sha256}"""
    return f"files/{sha256[:2]}/{sha256}"


def resolve_physical_path(storage_path: str) -> Path:
    """storage_path 形如 'files/a3/a3f5...' → 返回 {UPLOAD_ROOT}/a3/a3f5..."""
    backend_dir = get_backend_dir()
    # 去掉前缀 "files/"
    rel = storage_path.removeprefix("files/")
    return backend_dir / UPLOAD_ROOT / rel


def is_previewable(content_type: str) -> bool:
    """判断 MIME 类型是否支持浏览器内嵌预览（位图图片/PDF/视频；SVG 不在内，只下载）"""
    return content_type in IMAGE_TYPES or content_type == PDF_TYPE or content_type in VIDEO_TYPES
