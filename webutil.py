"""HTTP 辅助：JSON 响应、multipart 解析、静态文件、Cookie。"""

from __future__ import annotations

import json
import mimetypes
import re
import shutil
from decimal import Decimal
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

CHUNK = 1024 * 256

MIME_EXTRA = {
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".ppt": "application/vnd.ms-powerpoint",
    ".zip": "application/zip",
}


def guess_mime(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext in MIME_EXTRA:
        return MIME_EXTRA[ext]
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"无法序列化 {type(obj)}")


def parse_cookies(header_value: str) -> dict[str, str]:
    if not header_value:
        return {}
    cookie = SimpleCookie()
    try:
        cookie.load(header_value)
    except Exception:  # noqa: BLE001
        return {}
    return {k: morsel.value for k, morsel in cookie.items()}


def parse_multipart(body: bytes, content_type: str) -> list[dict]:
    """解析 multipart/form-data，返回字段列表。"""
    match = re.search(r"boundary=(?:\"([^\"]+)\"|([^;]+))", content_type)
    if not match:
        return []
    boundary = (match.group(1) or match.group(2) or "").strip()
    if not boundary:
        return []
    delimiter = b"--" + boundary.encode("utf-8")
    fields: list[dict] = []
    for chunk in body.split(delimiter):
        if not chunk or chunk in (b"--\r\n", b"--", b"\r\n"):
            continue
        if chunk.startswith(b"--"):
            continue
        chunk = chunk.lstrip(b"\r\n")
        head, sep, data = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        if data.endswith(b"\r\n"):
            data = data[:-2]
        header_text = head.decode("utf-8", "replace")
        name = ""
        filename = ""
        disp = re.search(r'Content-Disposition:([^\r\n]+)', header_text, re.I)
        if disp:
            part_disp = disp.group(1)
            name_match = re.search(r'name="([^"]*)"', part_disp)
            file_match = re.search(r'filename="([^"]*)"', part_disp)
            name = name_match.group(1) if name_match else ""
            filename = file_match.group(1) if file_match else ""
        ctype = ""
        ctype_match = re.search(r"Content-Type:\s*([^\r\n;]+)", header_text, re.I)
        if ctype_match:
            ctype = ctype_match.group(1).strip()
        fields.append({"name": name, "filename": filename, "content_type": ctype, "data": data})
    return fields


def safe_join(root: Path, relative: str) -> Path | None:
    """把相对路径拼到根目录下，拒绝越界访问。"""
    if not relative:
        return None
    rel = relative.replace("\\", "/").lstrip("/")
    target = (root / rel).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def is_safe_relpath(relative: str) -> bool:
    """校验相对路径是否安全：非空、不含盘符/协议、不出现 .. 越界。"""
    if not relative:
        return False
    rel = str(relative).replace("\\", "/").strip()
    if not rel or rel.startswith("/") or "://" in rel:
        return False
    parts = rel.split("/")
    if any(p in ("", "..") for p in parts):
        return False
    if Path(rel).is_absolute():
        return False
    return True


class Responder:
    """绑定 BaseHTTPRequestHandler 的响应助手。"""

    def __init__(self, handler) -> None:
        self.h = handler

    def json(self, payload: Any, status: int = 200, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=json_default).encode("utf-8")
        self.h.send_response(status)
        self.h.send_header("Content-Type", "application/json; charset=utf-8")
        self.h.send_header("Content-Length", str(len(body)))
        self.h.send_header("Cache-Control", "no-store")
        for key, val in (headers or {}).items():
            self.h.send_header(key, val)
        self.h.end_headers()
        self.h.wfile.write(body)

    def error(self, message: str, status: int = 400) -> None:
        self.json({"ok": False, "error": message}, status)

    def text(self, text: str, status: int = 200, ctype: str = "text/plain; charset=utf-8") -> None:
        body = text.encode("utf-8")
        self.h.send_response(status)
        self.h.send_header("Content-Type", ctype)
        self.h.send_header("Content-Length", str(len(body)))
        self.h.end_headers()
        self.h.wfile.write(body)

    def bytes(self, data: bytes, ctype: str, filename: str | None = None, inline: bool = True,
              cache: str = "no-cache") -> None:
        self.h.send_response(200)
        self.h.send_header("Content-Type", ctype)
        self.h.send_header("Content-Length", str(len(data)))
        if filename:
            from urllib.parse import quote

            disp = "inline" if inline else "attachment"
            self.h.send_header(
                "Content-Disposition",
                f"{disp}; filename*=UTF-8''{quote(filename)}",
            )
        self.h.send_header("Cache-Control", cache)
        self.h.end_headers()
        self.h.wfile.write(data)

    def file(self, path: Path, download_name: str | None = None, inline: bool = False) -> None:
        if not path.exists() or not path.is_file():
            self.error("文件不存在", 404)
            return
        size = path.stat().st_size
        ctype = guess_mime(download_name or path.name)
        self.h.send_response(200)
        self.h.send_header("Content-Type", ctype)
        self.h.send_header("Content-Length", str(size))
        if download_name:
            from urllib.parse import quote

            disp = "inline" if inline else "attachment"
            self.h.send_header(
                "Content-Disposition",
                f"{disp}; filename*=UTF-8''{quote(download_name)}",
            )
        self.h.send_header("Cache-Control", "public, max-age=86400")
        self.h.end_headers()
        with path.open("rb") as fh:
            shutil.copyfileobj(fh, self.h.wfile, CHUNK)
