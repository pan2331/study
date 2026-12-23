"""中小学资料图集与文档库 —— 入口程序.

本地测试：Python 标准库（http.server + sqlite3），无需任何第三方依赖。
正式部署：设置 DATABASE_URL 即可切换 PostgreSQL（需 pip install psycopg2-binary）。

端口、数据库、上传目录均从 config.json / 环境变量读取，不写死。
"""

from __future__ import annotations

import io
import json
import logging
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
import uuid
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlparse

from core import webutil
from core.config import BASE_DIR, DATA_DIR, LOG_FILE, load_config, resolve_paths
from core.db import Database, now_iso
from core.security import hash_password, new_token, verify_password
from core.seed import DEFAULT_OPTIONS, initialize
from core.storage import build_storage

APP_VERSION = "1.0.0"
STATIC_DIR = BASE_DIR / "static"

DIMENSIONS = ("stage", "grade", "subject", "volume", "version", "unit")
GRADE_STAGE_MAP = {
    "一年级": "小学", "二年级": "小学", "三年级": "小学",
    "四年级": "小学", "五年级": "小学", "六年级": "小学",
    "七年级": "初中", "八年级": "初中", "九年级": "初中",
    "高一": "高中", "高二": "高中", "高三": "高中",
}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".avif"}
DOC_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
           ".txt", ".md", ".csv", ".zip", ".rar", ".7z", ".epub", ".html", ".htm"}

DATA_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("study-library")


class Context:
    """全局运行上下文。"""

    def __init__(self) -> None:
        self.config = load_config()
        self.uploads, sqlite_path = resolve_paths(self.config)
        # 文件存储：配置 S3_BUCKET 走对象存储（云端持久），否则走本地磁盘（本地开发）
        self.storage = build_storage(self.uploads)
        self.db = Database(str(self.config.get("database_url") or ""), sqlite_path)
        initialize(self.db, self.storage, self.uploads,
                   str(self.config.get("admin_password") or "admin123"))
        if os.environ.get("RESET_ADMIN_PASSWORD") == "1":
            self.db.set_setting(
                "admin_password_hash",
                hash_password(str(self.config.get("admin_password") or "admin123")),
            )
            log.warning("已按 RESET_ADMIN_PASSWORD=1 重置管理密码为 config.json 中的 admin_password")
        self.max_upload = int(self.config.get("max_upload_mb") or 100) * 1024 * 1024
        self.session_hours = int(self.config.get("session_hours") or 12)
        self.lock = threading.Lock()
        self.login_hits: dict[str, list[float]] = {}
        self.port = 0

    # ---------- 站点设置 ----------
    def settings(self) -> dict[str, str]:
        return self.db.get_settings()

    def site_public(self) -> dict:
        s = self.settings()
        return {
            "title": s.get("site_title", "资料图集与文档库"),
            "subtitle": s.get("site_subtitle", ""),
            "notice": s.get("site_notice", ""),
            "page_size": _int(s.get("page_size"), 24, 4, 60),
        }

    # ---------- 鉴权 ----------
    def is_admin(self, handler) -> bool:
        token = webutil.parse_cookies(handler.headers.get("Cookie", "")).get("sl_token", "")
        return self.db.session_valid(token)

    def check_rate(self, ip: str) -> bool:
        """登录失败限速：10 分钟内最多 12 次尝试。"""
        now = time.time()
        with self.lock:
            hits = [t for t in self.login_hits.get(ip, []) if now - t < 600]
            if len(hits) >= 12:
                self.login_hits[ip] = hits
                return False
            hits.append(now)
            self.login_hits[ip] = hits
            return True


CTX: Context


def _int(value, default: int = 0, lo: int | None = None, hi: int | None = None) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        num = default
    if lo is not None:
        num = max(lo, num)
    if hi is not None:
        num = min(hi, num)
    return num


def _clean(value, max_len: int = 200) -> str:
    return str(value or "").strip()[:max_len]


def _file_url(path: str) -> str:
    return "/uploads/" + path.replace("\\", "/").lstrip("/") if path else ""


def _public_item(row: dict, detailed: bool = False) -> dict:
    try:
        files = json.loads(row.get("files") or "[]")
    except ValueError:
        files = []
    if not isinstance(files, list):
        files = []
    for f in files:
        if isinstance(f, dict):
            f["url"] = _file_url(f.get("path", ""))
    images = [f for f in files if f.get("type") == "image"]
    item = {
        "id": row["id"],
        "title": row.get("title", ""),
        "stage": row.get("stage", ""),
        "grade": row.get("grade", ""),
        "subject": row.get("subject", ""),
        "volume": row.get("volume", ""),
        "version": row.get("version", ""),
        "unit": row.get("unit", ""),
        "kind": row.get("kind", "doc"),
        "summary": row.get("summary", ""),
        "tags": [t for t in re.split(r"[,，;；\s]+", row.get("tags") or "") if t],
        "cover_url": _file_url(row.get("cover") or (images[0]["path"] if images else "")),
        "file_count": len(files),
        "image_count": len(images),
        "views": row.get("views", 0),
        "downloads": row.get("downloads", 0),
        "featured": row.get("featured", 0),
        "status": row.get("status", 1),
        "created_at": row.get("created_at", ""),
        "updated_at": row.get("updated_at", ""),
    }
    if detailed:
        item["files"] = files
        item["first_file"] = files[0] if files else None
    else:
        item["first_file"] = {
            "name": files[0].get("name", "") if files else "",
            "size": files[0].get("size", 0) if files else 0,
            "type": files[0].get("type", "") if files else "",
        }
        item["files"] = []
    return item


def _conditions(params: dict, exclude: str | None = None) -> tuple[list[str], list]:
    clauses = ["status = 1"]
    args: list = []
    for dim in DIMENSIONS:
        if dim == exclude:
            continue
        value = _clean(params.get(dim), 40)
        if value:
            clauses.append(f"{dim} = ?")
            args.append(value)
    kind = _clean(params.get("kind"), 10)
    if kind in ("image", "doc"):
        clauses.append("kind = ?")
        args.append(kind)
    featured = _clean(params.get("featured"), 4)
    if featured == "1":
        clauses.append("featured = 1")
    q = _clean(params.get("q"), 60)
    if q:
        clauses.append("(title LIKE ? OR summary LIKE ? OR tags LIKE ?)")
        args.extend([f"%{q}%"] * 3)
    return clauses, args


# ---------------------------------------------------------------- 公开 API
def api_meta(h) -> None:
    options_rows = CTX.db.query("SELECT category, name FROM options ORDER BY sort, id")
    options = {key: [] for key in DEFAULT_OPTIONS}
    for row in options_rows:
        options.setdefault(row["category"], []).append(row["name"])
    counts = {r["stage"]: r["c"] for r in CTX.db.query(
        "SELECT stage, COUNT(*) AS c FROM resources WHERE status=1 GROUP BY stage")}
    total = CTX.db.scalar("SELECT COUNT(*) FROM resources WHERE status=1", default=0)
    image_total = CTX.db.scalar("SELECT COUNT(*) FROM resources WHERE status=1 AND kind='image'", default=0)
    grades = {"小学": [], "初中": [], "高中": [], "其他": []}
    for name in options.get("grade", []):
        grades.setdefault(GRADE_STAGE_MAP.get(name, "其他"), []).append(name)
    h.respond.json({
        "ok": True,
        "site": CTX.site_public(),
        "options": options,
        "grades": grades,
        "counts": {"total": total, "image": image_total, "doc": total - image_total, "stage": counts},
        "db": "PostgreSQL" if CTX.db.is_postgres else "SQLite（本地测试）",
    })


def api_resources(h, params: dict) -> None:
    site = CTX.site_public()
    page = _int(params.get("page"), 1, 1, 10000)
    page_size = _int(params.get("page_size"), site["page_size"], 4, 60)
    clauses, args = _conditions(params)
    where = " WHERE " + " AND ".join(clauses)
    total = CTX.db.scalar(f"SELECT COUNT(*) FROM resources{where}", args, default=0)

    sort = _clean(params.get("sort"), 10)
    if sort == "hot":
        order = "ORDER BY views DESC, created_at DESC"
    elif sort == "new":
        order = "ORDER BY created_at DESC, id DESC"
    else:
        order = "ORDER BY featured DESC, created_at DESC, id DESC"

    rows = CTX.db.query(
        f"SELECT * FROM resources{where} {order} LIMIT ? OFFSET ?",
        [*args, page_size, (page - 1) * page_size],
    )

    facets: dict[str, dict[str, int]] = {}
    for dim in DIMENSIONS:
        sub_clauses, sub_args = _conditions(params, exclude=dim)
        sub_where = " WHERE " + " AND ".join(sub_clauses + [f"{dim} <> ''"])
        result = CTX.db.query(
            f"SELECT {dim} AS name, COUNT(*) AS c FROM resources{sub_where} GROUP BY {dim}", sub_args)
        facets[dim] = {r["name"]: r["c"] for r in result}

    h.respond.json({
        "ok": True,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (int(total) + page_size - 1) // page_size),
        "items": [_public_item(r) for r in rows],
        "facets": facets,
    })


def api_resource_detail(h, rid: int) -> None:
    CTX.db.execute("UPDATE resources SET views = views + 1 WHERE id = ?", (rid,))
    row = CTX.db.query_one("SELECT * FROM resources WHERE id = ?", (rid,))
    if not row or (row.get("status") == 0 and not CTX.is_admin(h)):
        h.respond.error("资料不存在或已下架", 404)
        return
    h.respond.json({"ok": True, "item": _public_item(row, detailed=True)})


def api_download(h, rid: int, params: dict) -> None:
    row = CTX.db.query_one("SELECT * FROM resources WHERE id = ?", (rid,))
    if not row:
        h.respond.error("资料不存在", 404)
        return
    try:
        files = json.loads(row.get("files") or "[]")
    except ValueError:
        files = []
    idx = _int(params.get("i"), 0, 0, 999)
    if idx >= len(files):
        h.respond.error("文件不存在", 404)
        return
    file_info = files[idx]
    rel = str(file_info.get("path", ""))
    if not webutil.is_safe_relpath(rel) or not CTX.storage.exists(rel):
        h.respond.error("文件已丢失，请联系管理员", 404)
        return
    CTX.db.execute("UPDATE resources SET downloads = downloads + 1 WHERE id = ?", (rid,))
    data = CTX.storage.get(rel)
    h.respond.bytes(
        data, str(file_info.get("mime") or webutil.guess_mime(rel)),
        filename=str(file_info.get("name") or Path(rel).name), inline=False)


def api_zip(h, rid: int) -> None:
    row = CTX.db.query_one("SELECT * FROM resources WHERE id = ?", (rid,))
    if not row:
        h.respond.error("资料不存在", 404)
        return
    try:
        files = json.loads(row.get("files") or "[]")
    except ValueError:
        files = []
    buffer = io.BytesIO()
    added = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            rel = str(f.get("path", ""))
            if not webutil.is_safe_relpath(rel) or not CTX.storage.exists(rel):
                continue
            try:
                zf.writestr(str(f.get("name") or Path(rel).name), CTX.storage.get(rel))
                added += 1
            except OSError:
                continue
    if not added:
        h.respond.error("暂无可下载文件", 404)
        return
    CTX.db.execute("UPDATE resources SET downloads = downloads + 1 WHERE id = ?", (rid,))
    h.respond.bytes(buffer.getvalue(), "application/zip", filename=f"{row['title']}.zip", inline=False)


def api_login(h, body: dict) -> None:
    ip = h.client_address[0] if h.client_address else "?"
    if not CTX.check_rate(ip):
        h.respond.error("尝试次数过多，请 10 分钟后再试", 429)
        return
    password = _clean(body.get("password"), 200)
    stored = CTX.settings().get("admin_password_hash", "")
    if not password or not verify_password(password, stored):
        log.warning("后台登录失败 ip=%s", ip)
        h.respond.error("密码错误", 401)
        return
    token = new_token()
    CTX.db.create_session(token, CTX.session_hours)
    cookie = f"sl_token={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={CTX.session_hours * 3600}"
    h.respond.json({"ok": True}, headers={"Set-Cookie": cookie})


def api_logout(h) -> None:
    token = webutil.parse_cookies(h.headers.get("Cookie", "")).get("sl_token", "")
    if token:
        CTX.db.drop_session(token)
    h.respond.json({"ok": True}, headers={"Set-Cookie": "sl_token=; Path=/; Max-Age=0; HttpOnly"})


def api_me(h) -> None:
    h.respond.json({"ok": True, "admin": CTX.is_admin(h), "site": CTX.site_public()})


# ---------------------------------------------------------------- 后台 API
def api_stats(h) -> None:
    total = CTX.db.scalar("SELECT COUNT(*) FROM resources", default=0)
    online = CTX.db.scalar("SELECT COUNT(*) FROM resources WHERE status=1", default=0)
    images = CTX.db.scalar("SELECT COUNT(*) FROM resources WHERE kind='image'", default=0)
    docs = total - images
    views = CTX.db.scalar("SELECT COALESCE(SUM(views),0) FROM resources", default=0)
    downloads = CTX.db.scalar("SELECT COALESCE(SUM(downloads),0) FROM resources", default=0)
    recent = CTX.db.query(
        "SELECT id, title, stage, grade, subject, kind, status, views, downloads, updated_at, cover "
        "FROM resources ORDER BY updated_at DESC LIMIT 8")
    for row in recent:
        row["cover_url"] = _file_url(row.get("cover") or "")
    by_stage = {r["stage"]: r["c"] for r in CTX.db.query(
        "SELECT stage, COUNT(*) AS c FROM resources GROUP BY stage")}
    h.respond.json({
        "ok": True,
        "stats": {"total": total, "online": online, "images": images, "docs": docs,
                  "views": views, "downloads": downloads, "by_stage": by_stage,
                  "db": "PostgreSQL" if CTX.db.is_postgres else "SQLite",
                  "storage": CTX.storage.mode,
                  "port": CTX.port, "uploads": str(CTX.uploads)},
        "recent": recent,
    })


def _validate_resource(body: dict) -> tuple[dict, str]:
    title = _clean(body.get("title"), 120)
    if not title:
        return {}, "标题不能为空"
    kind = _clean(body.get("kind"), 10)
    if kind not in ("image", "doc"):
        kind = "doc"
    raw_files = body.get("files") or []
    files = []
    if isinstance(raw_files, list):
        for f in raw_files:
            if not isinstance(f, dict):
                continue
            path = str(f.get("path") or "").replace("\\", "/").lstrip("/")
            if not webutil.is_safe_relpath(path) or not CTX.storage.exists(path):
                continue
            try:
                size = int(f.get("size")) if f.get("size") else CTX.storage.size(path)
            except (OSError, ValueError, TypeError):
                continue
            ext = Path(path).suffix.lower()
            ftype = "image" if ext in IMAGE_EXT else "doc"
            files.append({
                "name": _clean(f.get("name") or Path(path).name, 160),
                "path": path,
                "size": size,
                "mime": webutil.guess_mime(path),
                "type": ftype,
            })
    data = {
        "title": title,
        "stage": _clean(body.get("stage"), 20),
        "grade": _clean(body.get("grade"), 20),
        "subject": _clean(body.get("subject"), 20),
        "volume": _clean(body.get("volume"), 20),
        "version": _clean(body.get("version"), 30),
        "unit": _clean(body.get("unit"), 30),
        "kind": kind,
        "summary": _clean(body.get("summary"), 600),
        "tags": _clean(body.get("tags"), 200),
        "cover": _clean(body.get("cover"), 300),
        "status": 1 if str(body.get("status", "1")) in ("1", "true", "True") else 0,
        "featured": 1 if str(body.get("featured", "0")) in ("1", "true", "True") else 0,
        "files": json.dumps(files, ensure_ascii=False),
        "now": now_iso(),
    }
    if not data["cover"]:
        first_image = next((f for f in files if f["type"] == "image"), None)
        data["cover"] = first_image["path"] if first_image else ""
    return data, ""


def api_admin_resources(h, params: dict) -> None:
    clauses, args = [], []
    q = _clean(params.get("q"), 60)
    if q:
        clauses.append("(title LIKE ? OR tags LIKE ? OR subject LIKE ?)")
        args.extend([f"%{q}%"] * 3)
    kind = _clean(params.get("kind"), 10)
    if kind in ("image", "doc"):
        clauses.append("kind = ?")
        args.append(kind)
    status = _clean(params.get("status"), 10)
    if status in ("0", "1"):
        clauses.append("status = ?")
        args.append(int(status))
    stage = _clean(params.get("stage"), 20)
    if stage:
        clauses.append("stage = ?")
        args.append(stage)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    page = _int(params.get("page"), 1, 1, 10000)
    page_size = _int(params.get("page_size"), 12, 5, 100)
    total = CTX.db.scalar(f"SELECT COUNT(*) FROM resources{where}", args, default=0)
    rows = CTX.db.query(
        f"SELECT * FROM resources{where} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
        [*args, page_size, (page - 1) * page_size])
    h.respond.json({
        "ok": True, "total": total, "page": page, "page_size": page_size,
        "pages": max(1, (int(total) + page_size - 1) // page_size),
        "items": [_public_item(r, detailed=True) for r in rows],
    })


def api_admin_resource_create(h, body: dict) -> None:
    data, err = _validate_resource(body)
    if err:
        h.respond.error(err)
        return
    rid = CTX.db.insert(
        """INSERT INTO resources
        (title, stage, grade, subject, volume, version, unit, kind, summary, tags,
         cover, files, status, featured, views, downloads, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?,?)""",
        (data["title"], data["stage"], data["grade"], data["subject"], data["volume"],
         data["version"], data["unit"], data["kind"], data["summary"], data["tags"],
         data["cover"], data["files"], data["status"], data["featured"], data["now"], data["now"]))
    h.respond.json({"ok": True, "id": rid})


def api_admin_resource_update(h, rid: int, body: dict) -> None:
    if not CTX.db.query_one("SELECT id FROM resources WHERE id=?", (rid,)):
        h.respond.error("资料不存在", 404)
        return
    data, err = _validate_resource(body)
    if err:
        h.respond.error(err)
        return
    CTX.db.execute(
        """UPDATE resources SET title=?, stage=?, grade=?, subject=?, volume=?, version=?,
        unit=?, kind=?, summary=?, tags=?, cover=?, files=?, status=?, featured=?, updated_at=?
        WHERE id=?""",
        (data["title"], data["stage"], data["grade"], data["subject"], data["volume"],
         data["version"], data["unit"], data["kind"], data["summary"], data["tags"],
         data["cover"], data["files"], data["status"], data["featured"], data["now"], rid))
    h.respond.json({"ok": True})


def api_admin_resource_delete(h, rid: int) -> None:
    row = CTX.db.query_one("SELECT files FROM resources WHERE id=?", (rid,))
    if not row:
        h.respond.error("资料不存在", 404)
        return
    try:
        files = json.loads(row.get("files") or "[]")
    except ValueError:
        files = []
    CTX.db.execute("DELETE FROM resources WHERE id=?", (rid,))
    removed = 0
    for f in files:
        path = str(f.get("path") or "")
        if not webutil.is_safe_relpath(path) or not CTX.storage.exists(path):
            continue
        used = CTX.db.scalar(
            "SELECT COUNT(*) FROM resources WHERE files LIKE ?", (f"%\"{path}\"%",), default=0)
        if not used:
            if CTX.storage.delete(path):
                removed += 1
    h.respond.json({"ok": True, "removed_files": removed})


def api_admin_resource_status(h, rid: int, body: dict) -> None:
    status = 1 if str(body.get("status", "1")) in ("1", "true", "True") else 0
    CTX.db.execute("UPDATE resources SET status=?, updated_at=? WHERE id=?", (status, now_iso(), rid))
    h.respond.json({"ok": True, "status": status})


def api_admin_upload(h, body: bytes) -> None:
    ctype = h.headers.get("Content-Type", "")
    fields = webutil.parse_multipart(body, ctype)
    if not fields:
        h.respond.error("没有接收到文件")
        return
    month = datetime.now().strftime("%Y%m")
    saved = []
    for field in fields:
        filename = field.get("filename") or ""
        if not filename:
            continue
        raw = field["data"]
        if len(raw) > CTX.max_upload:
            h.respond.error(f"文件 {filename} 超过 {CTX.config.get('max_upload_mb')}MB 限制", 413)
            return
        ext = Path(filename).suffix.lower()
        if ext not in IMAGE_EXT and ext not in DOC_EXT:
            h.respond.error(f"不支持的文件类型：{ext or '未知'}", 400)
            return
        stem = re.sub(r"[^\w\u4e00-\u9fa5.-]+", "_", Path(filename).stem)[:60] or "file"
        stored_name = f"{uuid.uuid4().hex[:10]}_{stem}{ext}"
        rel_path = f"{month}/{stored_name}"
        CTX.storage.put(rel_path, raw)
        saved.append({
            "name": filename,
            "path": rel_path,
            "size": len(raw),
            "mime": webutil.guess_mime(filename),
            "type": "image" if ext in IMAGE_EXT else "doc",
            "url": _file_url(rel_path),
        })
    if not saved:
        h.respond.error("没有有效文件")
        return
    h.respond.json({"ok": True, "files": saved})


def api_admin_file_delete(h, params: dict) -> None:
    path = unquote(_clean(params.get("path"), 400))
    if not webutil.is_safe_relpath(path) or not CTX.storage.exists(path):
        h.respond.error("文件不存在", 404)
        return
    used = CTX.db.scalar("SELECT COUNT(*) FROM resources WHERE files LIKE ? OR cover = ?",
                        (f"%\"{path}\"%", path), default=0)
    if used:
        h.respond.error(f"该文件仍被 {used} 条资料引用，请先在资料中移除", 409)
        return
    if not CTX.storage.delete(path):
        h.respond.error("删除失败", 500)
        return
    h.respond.json({"ok": True})


def api_admin_options(h) -> None:
    rows = CTX.db.query("SELECT id, category, name, sort FROM options ORDER BY category, sort, id")
    counts = {}
    for row in CTX.db.query(
            "SELECT category, name, COUNT(*) AS c FROM ("
            "SELECT 'stage' AS category, stage AS name FROM resources WHERE stage<>'' "
            "UNION ALL SELECT 'grade', grade FROM resources WHERE grade<>'' "
            "UNION ALL SELECT 'subject', subject FROM resources WHERE subject<>'' "
            "UNION ALL SELECT 'volume', volume FROM resources WHERE volume<>'' "
            "UNION ALL SELECT 'version', version FROM resources WHERE version<>'' "
            "UNION ALL SELECT 'unit', unit FROM resources WHERE unit<>''"
            ") t GROUP BY category, name"):
        counts[f"{row['category']}::{row['name']}"] = row["c"]
    for row in rows:
        row["count"] = counts.get(f"{row['category']}::{row['name']}", 0)
    h.respond.json({"ok": True, "items": rows})


def api_admin_option_create(h, body: dict) -> None:
    category = _clean(body.get("category"), 20)
    name = _clean(body.get("name"), 40)
    if category not in DIMENSIONS or not name:
        h.respond.error("分类或名称无效")
        return
    if CTX.db.query_one("SELECT id FROM options WHERE category=? AND name=?", (category, name)):
        h.respond.error("该选项已存在", 409)
        return
    sort = _int(CTX.db.scalar("SELECT COALESCE(MAX(sort),0)+1 FROM options WHERE category=?", (category,), 0))
    oid = CTX.db.insert("INSERT INTO options (category, name, sort) VALUES (?,?,?)", (category, name, sort))
    h.respond.json({"ok": True, "id": oid})


def api_admin_option_update(h, oid: int, body: dict) -> None:
    row = CTX.db.query_one("SELECT id, category, name FROM options WHERE id=?", (oid,))
    if not row:
        h.respond.error("选项不存在", 404)
        return
    name = _clean(body.get("name"), 40)
    if not name:
        h.respond.error("名称不能为空")
        return
    exists = CTX.db.query_one(
        "SELECT id FROM options WHERE category=? AND name=? AND id<>?", (row["category"], name, oid))
    if exists:
        h.respond.error("同类别下已存在同名选项", 409)
        return
    CTX.db.execute("UPDATE options SET name=? WHERE id=?", (name, oid))
    CTX.db.execute(f"UPDATE resources SET {row['category']}=? WHERE {row['category']}=?",
                   (name, row["name"]))
    h.respond.json({"ok": True})


def api_admin_option_delete(h, oid: int, params: dict) -> None:
    row = CTX.db.query_one("SELECT id, category, name FROM options WHERE id=?", (oid,))
    if not row:
        h.respond.error("选项不存在", 404)
        return
    used = CTX.db.scalar(f"SELECT COUNT(*) FROM resources WHERE {row['category']}=?",
                         (row["name"],), default=0)
    force = _clean(params.get("force"), 4) == "1"
    if used and not force:
        h.respond.json({"ok": False, "need_confirm": True,
                        "error": f"该选项被 {used} 条资料使用，删除后这些资料的对应字段会被清空"}, 409)
        return
    if used:
        CTX.db.execute(f"UPDATE resources SET {row['category']}='' WHERE {row['category']}=?",
                       (row["name"],))
    CTX.db.execute("DELETE FROM options WHERE id=?", (oid,))
    h.respond.json({"ok": True, "cleared": used})


def _json_list(raw) -> list:
    try:
        value = json.loads(raw or "[]")
        return value if isinstance(value, list) else []
    except (ValueError, TypeError):
        return []


def api_admin_settings_get(h) -> None:
    s = CTX.settings()
    h.respond.json({"ok": True, "settings": {
        "site_title": s.get("site_title", ""),
        "site_subtitle": s.get("site_subtitle", ""),
        "site_notice": s.get("site_notice", ""),
        "page_size": _int(s.get("page_size"), 24, 4, 60),
        "db": "PostgreSQL" if CTX.db.is_postgres else "SQLite（本地测试）",
        "storage": CTX.storage.mode,
        "database_url": CTX.config.get("database_url") or "data/library.db",
        "uploads": str(CTX.uploads),
        "port": CTX.port,
        "version": APP_VERSION,
        "demo_resources": len(_json_list(s.get("demo_ids"))),
    }})


def api_admin_settings_save(h, body: dict) -> None:
    mapping = {
        "site_title": ("site_title", 60),
        "site_subtitle": ("site_subtitle", 120),
        "site_notice": ("site_notice", 200),
    }
    for key, (setting, limit) in mapping.items():
        if key in body:
            CTX.db.set_setting(setting, _clean(body.get(key), limit))
    if "page_size" in body:
        CTX.db.set_setting("page_size", str(_int(body.get("page_size"), 24, 4, 60)))
    h.respond.json({"ok": True, "site": CTX.site_public()})


def api_admin_password(h, body: dict) -> None:
    old = str(body.get("old") or "")
    new = _clean(body.get("new"), 100)
    stored = CTX.settings().get("admin_password_hash", "")
    if not verify_password(old, stored):
        h.respond.error("原密码不正确", 401)
        return
    if len(new) < 6:
        h.respond.error("新密码至少 6 位")
        return
    CTX.db.set_setting("admin_password_hash", hash_password(new))
    h.respond.json({"ok": True})


def api_admin_demo_clear(h) -> None:
    raw = CTX.settings().get("demo_ids") or "[]"
    try:
        ids = [int(x) for x in json.loads(raw)]
    except (ValueError, TypeError):
        ids = []
    removed = 0
    for rid in ids:
        if CTX.db.query_one("SELECT id FROM resources WHERE id=?", (rid,)):
            CTX.db.execute("DELETE FROM resources WHERE id=?", (rid,))
            removed += 1
    demo_files = CTX.storage.delete_prefix("demo")
    CTX.db.set_setting("demo_ids", "[]")
    h.respond.json({"ok": True, "removed": removed, "removed_files": demo_files})


# ---------------------------------------------------------------- 路由
ROUTES: list[tuple[str, str, str, bool]] = [
    # method, pattern, action, admin_required
    ("GET", r"^/api/meta$", "meta", False),
    ("GET", r"^/api/resources$", "resources", False),
    ("GET", r"^/api/resources/(\d+)$", "detail", False),
    ("GET", r"^/api/resources/(\d+)/download$", "download", False),
    ("GET", r"^/api/resources/(\d+)/zip$", "zip", False),
    ("POST", r"^/api/auth/login$", "login", False),
    ("POST", r"^/api/auth/logout$", "logout", False),
    ("GET", r"^/api/auth/me$", "me", False),
    ("GET", r"^/api/admin/stats$", "stats", True),
    ("GET", r"^/api/admin/resources$", "admin_resources", True),
    ("POST", r"^/api/admin/resources$", "admin_resource_create", True),
    ("PUT", r"^/api/admin/resources/(\d+)$", "admin_resource_update", True),
    ("DELETE", r"^/api/admin/resources/(\d+)$", "admin_resource_delete", True),
    ("POST", r"^/api/admin/resources/(\d+)/status$", "admin_resource_status", True),
    ("POST", r"^/api/admin/upload$", "admin_upload", True),
    ("DELETE", r"^/api/admin/file$", "admin_file_delete", True),
    ("GET", r"^/api/admin/options$", "admin_options", True),
    ("POST", r"^/api/admin/options$", "admin_option_create", True),
    ("PUT", r"^/api/admin/options/(\d+)$", "admin_option_update", True),
    ("DELETE", r"^/api/admin/options/(\d+)$", "admin_option_delete", True),
    ("GET", r"^/api/admin/settings$", "admin_settings_get", True),
    ("POST", r"^/api/admin/settings$", "admin_settings_save", True),
    ("POST", r"^/api/admin/password$", "admin_password", True),
    ("POST", r"^/api/admin/demo/clear$", "admin_demo_clear", True),
]

COMPILED = [(m, re.compile(p), a, admin) for m, p, a, admin in ROUTES]


class Handler(BaseHTTPRequestHandler):
    server_version = f"StudyLibrary/{APP_VERSION}"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # 静默默认日志，写自己的
        pass

    # 统一入口
    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def do_HEAD(self) -> None:
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------------- 分发 ----------------
    def _dispatch(self, method: str) -> None:
        self.respond = webutil.Responder(self)
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        params = dict(parse_qsl(parsed.query, keep_blank_values=True))
        started = time.time()
        try:
            if path.startswith("/api/"):
                self._handle_api(method, path, params)
            else:
                self._handle_static(method, path, params)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:  # noqa: BLE001
            log.error("请求异常 %s %s\n%s", method, self.path, traceback.format_exc())
            try:
                self.respond.error("服务器内部错误，请查看 data/app.log", 500)
            except Exception:  # noqa: BLE001
                pass
        finally:
            cost = int((time.time() - started) * 1000)
            if cost > 800:
                log.info("慢请求 %s %s %dms", method, path, cost)

    def _read_body(self) -> bytes:
        length = _int(self.headers.get("Content-Length"), 0, 0, 2 * 1024 * 1024 * 1024)
        if length == 0:
            return b""
        return self.rfile.read(length)

    def _handle_api(self, method: str, path: str, params: dict) -> None:
        for route_method, pattern, action, admin in COMPILED:
            match = pattern.match(path)
            if not match or route_method != method:
                continue
            if admin and not CTX.is_admin(self):
                self.respond.error("请先登录管理后台", 401)
                return
            args = [int(g) if g.isdigit() else g for g in match.groups()]
            if action == "admin_upload":
                body = self._read_body()
                if len(body) > CTX.max_upload + 1024 * 1024:
                    self.respond.error("上传内容超过限制", 413)
                    return
                api_admin_upload(self, body)
                return
            body: dict = {}
            if method in ("POST", "PUT"):
                raw = self._read_body()
                if raw:
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        self.respond.error("请求内容格式错误")
                        return
                    if not isinstance(body, dict):
                        body = {}
            handler_map = {
                "meta": lambda: api_meta(self),
                "resources": lambda: api_resources(self, params),
                "detail": lambda: api_resource_detail(self, args[0]),
                "download": lambda: api_download(self, args[0], params),
                "zip": lambda: api_zip(self, args[0]),
                "login": lambda: api_login(self, body),
                "logout": lambda: api_logout(self),
                "me": lambda: api_me(self),
                "stats": lambda: api_stats(self),
                "admin_resources": lambda: api_admin_resources(self, params),
                "admin_resource_create": lambda: api_admin_resource_create(self, body),
                "admin_resource_update": lambda: api_admin_resource_update(self, args[0], body),
                "admin_resource_delete": lambda: api_admin_resource_delete(self, args[0]),
                "admin_resource_status": lambda: api_admin_resource_status(self, args[0], body),
                "admin_file_delete": lambda: api_admin_file_delete(self, params),
                "admin_options": lambda: api_admin_options(self),
                "admin_option_create": lambda: api_admin_option_create(self, body),
                "admin_option_update": lambda: api_admin_option_update(self, args[0], body),
                "admin_option_delete": lambda: api_admin_option_delete(self, args[0], params),
                "admin_settings_get": lambda: api_admin_settings_get(self),
                "admin_settings_save": lambda: api_admin_settings_save(self, body),
                "admin_password": lambda: api_admin_password(self, body),
                "admin_demo_clear": lambda: api_admin_demo_clear(self),
            }
            fn = handler_map.get(action)
            if fn:
                fn()
            return
        self.respond.error("接口不存在", 404)

    def _handle_static(self, method: str, path: str, params: dict) -> None:
        if path in ("/", "/index.html"):
            self._serve_static_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
            return
        if path in ("/admin", "/admin/", "/admin.html"):
            self._serve_static_file(STATIC_DIR / "admin.html", "text/html; charset=utf-8")
            return
        if path.startswith("/static/"):
            target = webutil.safe_join(STATIC_DIR, path[len("/static/"):])
            if not target or not target.is_file():
                self.respond.error("页面不存在", 404)
                return
            self._serve_static_file(target)
            return
        if path.startswith("/uploads/"):
            rel = path[len("/uploads/"):]
            if not webutil.is_safe_relpath(rel) or not CTX.storage.exists(rel):
                self.respond.error("文件不存在", 404)
                return
            inline = params.get("dl") != "1"
            data = CTX.storage.get(rel)
            ctype = mimetypes.guess_type(rel)[0] or "application/octet-stream"
            if Path(rel).suffix in (".txt", ".md", ".csv", ".html", ".htm", ".svg"):
                ctype = (ctype or "text/plain") + ("" if "charset" in ctype else "; charset=utf-8")
            self.respond.bytes(
                data, ctype,
                filename=None if inline else Path(rel).name, inline=inline,
                cache="public, max-age=86400")
            return
        if path == "/favicon.ico":
            self.respond.bytes(_favicon_svg(), "image/svg+xml")
            return
        self.respond.error("页面不存在", 404)

    def _serve_static_file(self, path: Path, ctype: str | None = None) -> None:
        if not path.is_file():
            self.respond.error("页面不存在", 404)
            return
        data = path.read_bytes()
        mime = ctype or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix in (".css", ".js", ".html", ".svg"):
            if "charset" not in mime:
                mime += "; charset=utf-8"
        self.respond.bytes(data, mime)


def _favicon_svg() -> bytes:
    return (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        b'<rect width="64" height="64" rx="14" fill="#1A1A1A"/>'
        b'<path d="M20 16h10v24a6 6 0 0 0 6 6h8v8H32a12 12 0 0 1-12-12z" fill="#fff"/>'
        b'<circle cx="46" cy="22" r="5" fill="#FF2442"/></svg>'
    )


def _write_runtime(port: int) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "port": port,
        "url": f"http://127.0.0.1:{port}/",
        "admin": f"http://127.0.0.1:{port}/admin",
        "pid": os.getpid(),
        "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    (DATA_DIR / "runtime.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    global CTX
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        CTX = Context()
    except (RuntimeError, OSError) as exc:
        log.error("启动失败：%s", exc)
        print(f"\n[启动失败] {exc}\n请检查 config.json 配置，详细日志见 data/app.log\n")
        return 1

    host = str(CTX.config.get("host") or "0.0.0.0")
    port = int(CTX.config.get("port") or 0)
    server = None
    for step in range(30):
        try_port = port + step if port else 0
        try:
            server = ThreadingHTTPServer((host, try_port), Handler)
            server.daemon_threads = True
            break
        except OSError:
            continue
    if server is None:
        log.error("端口绑定失败，请修改 config.json 中的 port 后重试")
        return 1

    actual_port = server.server_address[1]
    CTX.port = actual_port
    _write_runtime(actual_port)
    db_label = "PostgreSQL" if CTX.db.is_postgres else "SQLite（本地测试）"
    storage_label = "对象存储 S3（持久）" if CTX.storage.mode == "s3" else "本地磁盘（重新部署不持久）"
    banner = (
        "\n" + "=" * 62 + "\n"
        f"  知页 · 中小学资料图集与文档库  v{APP_VERSION}\n"
        f"  数据库：{db_label}\n"
        f"  文件存储：{storage_label}\n"
        f"  前台地址：http://127.0.0.1:{actual_port}/\n"
        f"  管理后台：http://127.0.0.1:{actual_port}/admin\n"
        f"  初始管理密码：见 config.json 的 admin_password（首次启动的默认值）\n"
        f"  按 Ctrl+C 停止服务\n" + "=" * 62
    )
    print(banner)
    log.info("服务启动 port=%s db=%s storage=%s", actual_port, db_label, CTX.storage.mode)

    if os.environ.get("OPEN_BROWSER", "1") != "0":
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{actual_port}/")).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("收到停止指令，服务退出")
        print("\n服务已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
