#!/usr/bin/env python3
"""
Naijacloud / 云平台启动入口。

平台注入的环境变量（core/config.py 的 ENV_MAP 已直接识别）：
  PORT            监听端口（平台必填）
  HOST            监听地址，默认 0.0.0.0
  DATABASE_URL    留空用 SQLite；填 postgresql://... 切换 PostgreSQL
  UPLOADS_DIR     上传目录
  MAX_UPLOAD_MB   单文件大小上限（MB）
  ADMIN_PASSWORD  初始管理员密码
  SESSION_HOURS   登录有效期（小时）

对象存储（配置 S3_BUCKET 后，上传文件写入对象存储，跨重新部署持久保留）：
  S3_BUCKET       存储桶名（不配置则用本地磁盘，仅适合本地开发）
  S3_ENDPOINT     S3 兼容接入点，如 https://eu.storage.naijacloud.app
  S3_REGION       区域，如 eu-west
  S3_ACCESS_KEY   访问密钥 ID（只在平台环境变量中配置，切勿写进仓库）
  S3_SECRET_KEY   访问密钥（同上）
  S3_PREFIX       桶内前缀，默认 uploads
  S3_ADDRESSING   寻址方式 auto / path / virtual，默认 auto

平台「启动命令」填写：python start.py
本入口的唯一额外作用是：容器内默认不自动打开浏览器。
"""
import os
import runpy
import sys


def _main() -> None:
    # 端口由平台通过 PORT 注入；本地直接运行时兜底 8000。
    os.environ.setdefault("PORT", "8000")
    os.environ.setdefault("HOST", "0.0.0.0")
    # 容器/云主机没有桌面，禁止自动开浏览器。
    os.environ.setdefault("OPEN_BROWSER", "0")

    sys.argv = ["app.py"]
    runpy.run_path("app.py", run_name="__main__")


if __name__ == "__main__":
    _main()
