"""运行配置：端口、数据库、上传目录等均不写死.

优先级：环境变量 > config.json > 默认值。
config.json 首次启动自动生成，可直接改端口 / 数据库连接串。
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CONFIG_FILE = BASE_DIR / "config.json"
LOG_FILE = DATA_DIR / "app.log"

DEFAULTS: dict[str, object] = {
    "_说明": "port 为 0 表示自动选择空闲端口；database_url 留空用本地 SQLite，填 postgresql://用户名:密码@主机:5432/库名 即切换 PostgreSQL。",
    "host": "0.0.0.0",
    "port": 0,
    "database_url": "",
    "uploads_dir": "",
    "max_upload_mb": 100,
    "admin_password": "admin123",
    "session_hours": 12,
}

ENV_MAP = {
    "HOST": "host",
    "PORT": "port",
    "DATABASE_URL": "database_url",
    "UPLOADS_DIR": "uploads_dir",
    "MAX_UPLOAD_MB": "max_upload_mb",
    "ADMIN_PASSWORD": "admin_password",
    "SESSION_HOURS": "session_hours",
}

INT_KEYS = {"port", "max_upload_mb", "session_hours"}


def load_config() -> dict:
    """读取配置，首次运行时生成 config.json。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cfg: dict = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                cfg.update({k: v for k, v in raw.items() if k in DEFAULTS})
        except (OSError, ValueError) as exc:
            print(f"[警告] config.json 读取失败，使用默认配置：{exc}")
    else:
        CONFIG_FILE.write_text(
            json.dumps(DEFAULTS, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    for env_key, cfg_key in ENV_MAP.items():
        val = os.environ.get(env_key)
        if val is None or val == "":
            continue
        cfg[cfg_key] = int(val) if cfg_key in INT_KEYS and str(val).isdigit() else val

    for key in INT_KEYS:
        try:
            cfg[key] = int(cfg[key])
        except (TypeError, ValueError):
            cfg[key] = DEFAULTS[key]
    return cfg


def resolve_paths(cfg: dict) -> tuple[Path, Path]:
    """返回 (上传目录, 数据库文件路径)。"""
    uploads = Path(str(cfg["uploads_dir"])) if cfg.get("uploads_dir") else DATA_DIR / "uploads"
    if not uploads.is_absolute():
        uploads = BASE_DIR / uploads
    uploads.mkdir(parents=True, exist_ok=True)
    return uploads, DATA_DIR / "library.db"


def bind_server(host: str, port: int, tries: int = 30) -> tuple[socket.socket, int]:
    """绑定端口；port=0 由系统分配，指定端口被占用则自动向后寻找。"""
    last_error: Exception | None = None
    for step in range(tries):
        try_port = port + step if port else 0
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, try_port))
            sock.listen(128)
            return sock, sock.getsockname()[1]
        except OSError as exc:
            sock.close()
            last_error = exc
            if port == 0:
                continue
    raise OSError(f"端口绑定失败（已尝试 {port}~{port + tries - 1}）：{last_error}")
