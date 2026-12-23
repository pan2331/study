"""数据访问层：本地用标准库 sqlite3，正式部署用 PostgreSQL（psycopg2）。

对外只用一套 SQL（占位符写 `?`），内部按方言转换，业务代码无需关心数据库类型。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Iterator


def now_iso() -> str:
    """本地时间字符串，便于前端直接展示。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


SCHEMA_TABLES = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS options (
    id {PK},
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    sort INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS resources (
    id {PK},
    title TEXT NOT NULL,
    stage TEXT DEFAULT '',
    grade TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    volume TEXT DEFAULT '',
    version TEXT DEFAULT '',
    unit TEXT DEFAULT '',
    kind TEXT DEFAULT 'doc',
    summary TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    cover TEXT DEFAULT '',
    files TEXT DEFAULT '[]',
    status INTEGER DEFAULT 1,
    featured INTEGER DEFAULT 0,
    views INTEGER DEFAULT 0,
    downloads INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    created_at TEXT,
    expires_at TEXT
);
"""

SCHEMA_INDEXES = """
CREATE UNIQUE INDEX IF NOT EXISTS ux_options ON options (category, name);
CREATE INDEX IF NOT EXISTS ix_res_filter ON resources (status, stage, grade, subject);
CREATE INDEX IF NOT EXISTS ix_res_unit ON resources (status, unit);
CREATE INDEX IF NOT EXISTS ix_res_created ON resources (created_at);
"""


class Database:
    """轻量数据库封装，隔离 SQLite / PostgreSQL 差异。"""

    def __init__(self, database_url: str = "", sqlite_path: Path | None = None) -> None:
        self.url = (database_url or "").strip()
        self.is_postgres = self.url.startswith(("postgres://", "postgresql://"))
        self.sqlite_path = sqlite_path
        self._pool = None
        if self.is_postgres:
            self._init_postgres()
        else:
            self._init_sqlite()

    # ---------------- 初始化 ----------------
    def _init_sqlite(self) -> None:
        if self.sqlite_path is None:
            raise ValueError("SQLite 模式需要 sqlite_path")
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with self.cursor() as cur:
            cur.executescript(SCHEMA_TABLES.format(PK="INTEGER PRIMARY KEY AUTOINCREMENT"))
            cur.executescript(SCHEMA_INDEXES)
            cur.execute("PRAGMA journal_mode=WAL")

    def _init_postgres(self) -> None:
        try:
            import psycopg2
            import psycopg2.extras
            import psycopg2.pool
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "使用 PostgreSQL 需要安装 psycopg2-binary：pip install psycopg2-binary"
            ) from exc
        dsn = self.url.replace("postgres://", "postgresql://", 1)
        try:
            self._pool = psycopg2.pool.ThreadedConnectionPool(1, 10, dsn, connect_timeout=8)
            with self.cursor() as cur:
                cur.execute(SCHEMA_TABLES.format(PK="SERIAL PRIMARY KEY"))
                for stmt in SCHEMA_INDEXES.strip().split(";"):
                    if stmt.strip():
                        cur.execute(stmt)
        except Exception as exc:  # noqa: BLE001 - 统一转成中文说明
            raise RuntimeError(
                f"PostgreSQL 连接失败，请检查 config.json 的 database_url：{exc}"
            ) from exc

    # ---------------- 连接 ----------------
    @contextmanager
    def cursor(self) -> Iterator[Any]:
        if self.is_postgres:
            from psycopg2.extras import RealDictCursor

            conn = self._pool.getconn()
            try:
                cur = conn.cursor(cursor_factory=RealDictCursor)
                yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()
                self._pool.putconn(conn)
        else:
            conn = sqlite3.connect(self.sqlite_path, timeout=10)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            try:
                cur = conn.cursor()
                yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    # ---------------- 查询 ----------------
    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self.cursor() as cur:
            cur.execute(self._sql(sql), tuple(params))
            rows = cur.fetchall()
        return [dict(r) for r in rows]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Iterable[Any] = (), default: Any = 0) -> Any:
        row = self.query_one(sql, params)
        if not row:
            return default
        val = list(row.values())[0]
        return default if val is None else val

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.cursor() as cur:
            cur.execute(self._sql(sql), tuple(params))
            return cur.rowcount

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> None:
        with self.cursor() as cur:
            cur.executemany(self._sql(sql), [tuple(p) for p in seq])

    def insert(self, sql: str, params: Iterable[Any] = ()) -> int:
        """执行 INSERT 并返回自增主键。"""
        if self.is_postgres:
            stmt = self._sql(sql)
            if "RETURNING" not in stmt.upper():
                stmt += " RETURNING id"
            with self.cursor() as cur:
                cur.execute(stmt, tuple(params))
                row = cur.fetchone()
            return int(list(row.values())[0])
        with self.cursor() as cur:
            cur.execute(self._sql(sql), tuple(params))
            return int(cur.lastrowid)

    # ---------------- 通用设置 ----------------
    def get_settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.query("SELECT key, value FROM settings")}

    def set_setting(self, key: str, value: str) -> None:
        if self.execute("UPDATE settings SET value=? WHERE key=?", (value, key)) == 0:
            self.insert("INSERT INTO settings (key, value) VALUES (?, ?)", (key, value))

    # ---------------- 会话 ----------------
    def create_session(self, token: str, hours: int) -> None:
        expires = (datetime.now() + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        self.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso(),))
        self.insert(
            "INSERT INTO sessions (token, created_at, expires_at) VALUES (?, ?, ?)",
            (token, now_iso(), expires),
        )

    def session_valid(self, token: str) -> bool:
        if not token:
            return False
        row = self.query_one("SELECT token FROM sessions WHERE token=? AND expires_at>=?", (token, now_iso()))
        return row is not None

    def drop_session(self, token: str) -> None:
        self.execute("DELETE FROM sessions WHERE token=?", (token,))
