"""文件存储层：本地磁盘 / 对象存储（S3 兼容）双模式，接口统一。

- 本地模式：不配置 S3_BUCKET 时启用，文件写入本地 uploads 目录，零第三方依赖，便于本地开发。
- S3 模式：配置 S3_BUCKET 后启用（云端部署），文件写入对象存储桶，跨重新部署持久保留。

业务代码只面向相对路径（如 202612/abc.png、demo/x.svg）操作，不感知底层介质。
读取统一经过应用服务（/uploads/...），因此桶可保持私有，不必开放公开读。
"""

from __future__ import annotations

import io
import logging
import os
from pathlib import Path
from typing import Iterator

log = logging.getLogger("study-library")


class LocalStorage:
    """本地磁盘存储。"""

    mode = "local"

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _target(self, rel_path: str) -> Path | None:
        from . import webutil

        return webutil.safe_join(self.root, rel_path)

    def put(self, rel_path: str, data: bytes) -> None:
        target = self._target(rel_path)
        if target is None:
            raise ValueError("非法的文件路径")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def write_text(self, rel_path: str, text: str) -> None:
        self.put(rel_path, text.encode("utf-8"))

    def exists(self, rel_path: str) -> bool:
        target = self._target(rel_path)
        return bool(target and target.is_file())

    def size(self, rel_path: str) -> int:
        target = self._target(rel_path)
        if not target or not target.is_file():
            raise FileNotFoundError(rel_path)
        return target.stat().st_size

    def get(self, rel_path: str) -> bytes:
        target = self._target(rel_path)
        if not target or not target.is_file():
            raise FileNotFoundError(rel_path)
        return target.read_bytes()

    def open(self, rel_path: str):
        target = self._target(rel_path)
        if not target or not target.is_file():
            raise FileNotFoundError(rel_path)
        return target.open("rb")

    def delete(self, rel_path: str) -> bool:
        target = self._target(rel_path)
        if not target or not target.is_file():
            return False
        try:
            target.unlink()
            return True
        except OSError:
            return False

    def delete_prefix(self, prefix: str) -> int:
        """删除某前缀（目录）下所有文件，返回删除数量。"""
        base = self._target(prefix)
        if base is None or not base.exists():
            return 0
        removed = 0
        if base.is_file():
            try:
                base.unlink()
                return 1
            except OSError:
                return 0
        for f in base.rglob("*"):
            if f.is_file():
                try:
                    f.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed


class S3Storage:
    """S3 兼容对象存储。连接参数全部来自环境变量，不在代码中写死任何密钥。"""

    mode = "s3"

    def __init__(self) -> None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "已配置 S3_BUCKET，但缺少依赖 boto3，请先执行：pip install boto3"
            ) from exc

        self.bucket = os.environ.get("S3_BUCKET", "").strip()
        endpoint = os.environ.get("S3_ENDPOINT", "").strip()
        region = os.environ.get("S3_REGION", "us-east-1").strip() or "us-east-1"
        access_key = os.environ.get("S3_ACCESS_KEY", "").strip()
        secret_key = os.environ.get("S3_SECRET_KEY", "").strip()
        # 桶内文件统一前缀，便于与其他应用隔离，默认 uploads/
        self.prefix = os.environ.get("S3_PREFIX", "uploads").strip("/")

        if not (self.bucket and endpoint and access_key and secret_key):
            raise RuntimeError(
                "S3 配置不完整：需要 S3_BUCKET / S3_ENDPOINT / S3_ACCESS_KEY / S3_SECRET_KEY"
            )

        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": os.environ.get("S3_ADDRESSING", "auto")},
                connect_timeout=8,
                read_timeout=30,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )
        # 启动即探活，配置错误时让进程快速失败、便于在部署日志中发现。
        # 不使用 head_bucket：部分密钥只授予对象级读写、没有桶级 HeadBucket 权限，会误报 403。
        self._probe()
        log.info("对象存储已连接 bucket=%s endpoint=%s", self.bucket, endpoint)

    def _probe(self) -> None:
        """对象级探活：对一个不存在的探针 key 做 head_object。

        404 代表鉴权通过、桶可访问（仅对象不存在）；403/InvalidAccessKeyId 才是配置或权限问题。
        """
        try:
            self.client.head_object(Bucket=self.bucket, Key=f"{self.prefix}/.__probe__")
        except Exception as exc:
            code = ""
            try:
                code = exc.response.get("Error", {}).get("Code", "")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "") if hasattr(exc, "response") else ""
            status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode") if hasattr(exc, "response") else None
            # 404 / NoSuchKey / NoSuch* 都是“鉴权OK，只是key不存在”
            if status == 404 or code in ("404", "NoSuchKey", "NotFound", ""):
                if status == 404:
                    return
            raise

    def _key(self, rel_path: str) -> str:
        rel = str(rel_path).replace("\\", "/").lstrip("/")
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def put(self, rel_path: str, data: bytes) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=self._key(rel_path), Body=data,
            ContentType=_guess_mime(rel_path),
        )

    def write_text(self, rel_path: str, text: str) -> None:
        self.put(rel_path, text.encode("utf-8"))

    def exists(self, rel_path: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._key(rel_path))
            return True
        except Exception:
            return False

    def size(self, rel_path: str) -> int:
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=self._key(rel_path))
            return int(head.get("ContentLength", 0))
        except Exception as exc:
            raise FileNotFoundError(rel_path) from exc

    def get(self, rel_path: str) -> bytes:
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=self._key(rel_path))
            return resp["Body"].read()
        except Exception as exc:
            raise FileNotFoundError(rel_path) from exc

    def open(self, rel_path: str):
        # 返回类文件对象供流式拷贝；S3 SDK 的 Body 本身支持 read()
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=self._key(rel_path))
            return resp["Body"]
        except Exception as exc:
            raise FileNotFoundError(rel_path) from exc

    def delete(self, rel_path: str) -> bool:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=self._key(rel_path))
            return True
        except Exception:
            return False

    def delete_prefix(self, prefix: str) -> int:
        key_prefix = self._key(prefix)
        if not key_prefix.endswith("/"):
            key_prefix += "/"
        removed = 0
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=key_prefix):
            objs = page.get("Contents") or []
            if not objs:
                continue
            self.client.delete_objects(
                Bucket=self.bucket,
                Delete={"Objects": [{"Key": o["Key"]} for o in objs], "Quiet": True},
            )
            removed += len(objs)
        return removed


def _guess_mime(name: str) -> str:
    import mimetypes

    mime = mimetypes.guess_type(name)[0]
    if mime and (mime.startswith("text/") or mime in ("application/json", "image/svg+xml")):
        mime += "; charset=utf-8"
    return mime or "application/octet-stream"


def build_storage(local_root: Path):
    """根据环境变量选择存储后端。配置了 S3_BUCKET 即用对象存储，否则用本地磁盘。"""
    if os.environ.get("S3_BUCKET", "").strip():
        try:
            return S3Storage()
        except Exception as exc:  # noqa: BLE001
            log.error("对象存储初始化失败，回退本地磁盘（注意：云端回退将导致文件不持久）：%s", exc)
            raise
    return LocalStorage(local_root)
