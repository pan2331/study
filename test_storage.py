"""core.storage 单元测试：本地磁盘与对象存储（S3 兼容）双后端的
下载（get / open）与删除（delete / delete_prefix）。

零第三方测试依赖：S3 部分用进程内 FakeS3Client 桩注入，不连真实网络，
不需要 boto3 / moto，只验证 storage 层与对象存储交互的契约是否成立。

运行（先进入项目根目录）：
    python -m unittest discover -s tests -v
    python -m unittest tests.test_storage -v      # 需 tests/__init__.py 存在
"""

from __future__ import annotations

import io
import os
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

# 把项目根目录加入导入路径，保证 core 包能被加载
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import storage  # noqa: E402
from core.storage import LocalStorage, S3Storage, build_storage  # noqa: E402


# ----------------------------------------------------------------------------
# 对象存储桩：只实现 storage.py 实际用到的接口，语义与 S3 一致
# ----------------------------------------------------------------------------
class FakeClientError(Exception):
    """模拟 botocore 的 ClientError：带 response 结构供 _probe 判定。"""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(f"{code} ({status})")
        self.response = {
            "Error": {"Code": code, "Message": code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class FakeBody:
    """模拟 get_object 返回的 Body 流对象。"""

    def __init__(self, data: bytes) -> None:
        self._buf = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def close(self) -> None:
        self._buf.close()


class _FakePaginator:
    """模拟 list_objects_v2 分页器。"""

    def __init__(self, client: "FakeS3Client") -> None:
        self.client = client

    def paginate(self, Bucket: str, Prefix: str = "", **kwargs):
        keys = sorted(k for k in self.client.store if k.startswith(Prefix))
        page = self.client.page_size
        for i in range(0, len(keys), page):
            chunk = keys[i:i + page]
            self.client.calls["list"] += 1
            yield {
                "Contents": [
                    {"Key": k, "Size": len(self.client.store[k])} for k in chunk
                ],
                "IsTruncated": i + page < len(keys),
            }


class FakeS3Client:
    """进程内对象存储桩。page_size 用于驱动分页路径。"""

    def __init__(self, page_size: int = 1000, fail_delete: bool = False,
                 fail_head: int | None = None) -> None:
        self.store: dict[str, bytes] = {}
        self.page_size = page_size
        self.fail_delete = fail_delete
        self.fail_head = fail_head          # 指定 head_object 抛出的状态码
        self.last_content_type: str | None = None
        self.calls = {"put": 0, "get": 0, "head": 0, "delete": 0,
                      "delete_many": 0, "list": 0}

    # ---- 写 ----
    def put_object(self, Bucket: str, Key: str, Body: bytes,
                   ContentType: str | None = None) -> dict:
        self.calls["put"] += 1
        self.last_content_type = ContentType
        self.store[Key] = bytes(Body)
        return {"ETag": '"fake"'}

    # ---- 读 ----
    def get_object(self, Bucket: str, Key: str) -> dict:
        self.calls["get"] += 1
        if Key not in self.store:
            raise FakeClientError("NoSuchKey", 404)
        data = self.store[Key]
        return {"Body": FakeBody(data), "ContentLength": len(data)}

    def head_object(self, Bucket: str, Key: str) -> dict:
        self.calls["head"] += 1
        if self.fail_head:
            raise FakeClientError("InvalidAccessKeyId", self.fail_head)
        if Key not in self.store:
            raise FakeClientError("NoSuchKey", 404)
        return {"ContentLength": len(self.store[Key])}

    # ---- 删 ----
    def delete_object(self, Bucket: str, Key: str) -> dict:
        self.calls["delete"] += 1
        if self.fail_delete:
            raise FakeClientError("AccessDenied", 403)
        self.store.pop(Key, None)          # S3 语义：删除不存在的 key 同样成功
        return {}

    def delete_objects(self, Bucket: str, Delete: dict) -> dict:
        self.calls["delete_many"] += 1
        removed = []
        for item in Delete["Objects"]:
            if self.store.pop(item["Key"], None) is not None:
                removed.append({"Key": item["Key"]})
        return {"Deleted": removed}

    def get_paginator(self, name: str) -> _FakePaginator:
        assert name == "list_objects_v2", name
        return _FakePaginator(self)


LAST_S3_KWARGS: dict = {}


class _FakeConfig:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs


def _fake_boto3_client(service_name: str, **kwargs) -> FakeS3Client:
    LAST_S3_KWARGS.clear()
    LAST_S3_KWARGS.update(kwargs)
    return FakeS3Client()


def _install_fake_boto3() -> dict:
    """在 sys.modules 注入假 boto3 / botocore，供 S3Storage.__init__ 使用。"""
    file = Path(__file__).resolve()

    boto3_mod = types.ModuleType("boto3")
    boto3_mod.__file__ = str(file)
    boto3_mod.client = _fake_boto3_client

    botocore_mod = types.ModuleType("botocore")
    botocore_mod.__file__ = str(file)

    config_mod = types.ModuleType("botocore.config")
    config_mod.__file__ = str(file)
    config_mod.Config = _FakeConfig
    botocore_mod.config = config_mod

    return {"boto3": boto3_mod, "botocore": botocore_mod,
            "botocore.config": config_mod}


S3_ENV = {
    "S3_BUCKET": "test-bucket",
    "S3_ENDPOINT": "https://s3.test.local",
    "S3_REGION": "eu-west",
    "S3_ACCESS_KEY": "AKIATESTKEY",
    "S3_SECRET_KEY": "secret-test-value",
    "S3_PREFIX": "uploads",
}


def make_s3(client: FakeS3Client, prefix: str = "uploads",
            bucket: str = "test-bucket") -> S3Storage:
    """用 __new__ 绕过 __init__，直接注入桩 client 与桶配置。"""
    obj = S3Storage.__new__(S3Storage)
    obj.bucket = bucket
    obj.prefix = prefix
    obj.client = client
    return obj


# ----------------------------------------------------------------------------
# 本地磁盘后端
# ----------------------------------------------------------------------------
class TestLocalStorage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = LocalStorage(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_mode_is_local(self) -> None:
        self.assertEqual(self.store.mode, "local")

    def test_put_then_get_roundtrip(self) -> None:
        self.store.put("202612/a.bin", b"\x00\x01payload")
        self.assertEqual(self.store.get("202612/a.bin"), b"\x00\x01payload")

    def test_write_text(self) -> None:
        self.store.write_text("demo/note.txt", "中文内容")
        self.assertEqual(self.store.get("demo/note.txt").decode("utf-8"), "中文内容")

    def test_exists_and_size(self) -> None:
        self.store.put("x/y.bin", b"1234567890")
        self.assertTrue(self.store.exists("x/y.bin"))
        self.assertEqual(self.store.size("x/y.bin"), 10)
        self.assertFalse(self.store.exists("x/none.bin"))

    def test_get_missing_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            self.store.get("x/none.bin")

    def test_size_missing_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            self.store.size("x/none.bin")

    def test_open_returns_readable_stream(self) -> None:
        self.store.put("x/s.bin", b"abcdef")
        stream = self.store.open("x/s.bin")
        try:
            self.assertEqual(stream.read(3), b"abc")
            self.assertEqual(stream.read(), b"def")
        finally:
            stream.close()

    def test_open_missing_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            self.store.open("x/none.bin")

    def test_delete_existing_then_missing(self) -> None:
        self.store.put("x/d.bin", b"d")
        self.assertTrue(self.store.delete("x/d.bin"))
        self.assertFalse(self.store.exists("x/d.bin"))
        self.assertFalse(self.store.delete("x/d.bin"))

    def test_delete_prefix_recursive_count(self) -> None:
        self.store.put("demo/a.txt", b"a")
        self.store.put("demo/sub/b.txt", b"b")
        self.store.put("other/c.txt", b"c")
        self.assertEqual(self.store.delete_prefix("demo"), 2)
        self.assertFalse(self.store.exists("demo/a.txt"))
        self.assertFalse(self.store.exists("demo/sub/b.txt"))
        self.assertTrue(self.store.exists("other/c.txt"))

    def test_delete_prefix_missing_returns_zero(self) -> None:
        self.assertEqual(self.store.delete_prefix("nothing"), 0)

    def test_put_rejects_path_traversal(self) -> None:
        with self.assertRaises(ValueError):
            self.store.put("../escape.bin", b"x")

    def test_get_rejects_path_traversal(self) -> None:
        with self.assertRaises(FileNotFoundError):
            self.store.get("../../etc/passwd")


# ----------------------------------------------------------------------------
# 对象存储后端：下载
# ----------------------------------------------------------------------------
class TestS3Download(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeS3Client()
        self.s3 = make_s3(self.client)

    def test_mode_is_s3(self) -> None:
        self.assertEqual(self.s3.mode, "s3")

    def test_get_roundtrip(self) -> None:
        self.s3.put("202612/pic.png", b"PNGDATA")
        self.assertEqual(self.s3.get("202612/pic.png"), b"PNGDATA")

    def test_get_missing_maps_to_filenotfound(self) -> None:
        with self.assertRaises(FileNotFoundError):
            self.s3.get("202612/none.png")

    def test_open_returns_readable_stream(self) -> None:
        self.s3.put("x/s.bin", b"abcdef")
        stream = self.s3.open("x/s.bin")
        try:
            self.assertEqual(stream.read(), b"abcdef")
        finally:
            stream.close()

    def test_open_missing_maps_to_filenotfound(self) -> None:
        with self.assertRaises(FileNotFoundError):
            self.s3.open("x/none.bin")

    def test_exists_true_and_false(self) -> None:
        self.s3.put("x/e.bin", b"e")
        self.assertTrue(self.s3.exists("x/e.bin"))
        self.assertFalse(self.s3.exists("x/none.bin"))

    def test_size_value_and_missing(self) -> None:
        self.s3.put("x/z.bin", b"0123456789")
        self.assertEqual(self.s3.size("x/z.bin"), 10)
        with self.assertRaises(FileNotFoundError):
            self.s3.size("x/none.bin")

    def test_key_gets_prefix(self) -> None:
        self.s3.put("202612/a.png", b"a")
        self.assertTrue(self.client.store["uploads/202612/a.png"])

    def test_key_without_prefix_is_plain(self) -> None:
        s3 = make_s3(self.client, prefix="")
        s3.put("202612/a.png", b"a")
        self.assertIn("202612/a.png", self.client.store)

    def test_put_sets_content_type(self) -> None:
        self.s3.put("202612/a.png", b"a")
        self.assertIn("image/png", self.client.last_content_type or "")

    def test_backslash_path_normalised(self) -> None:
        self.s3.put("202612\\b.png", b"b")
        self.assertTrue(self.client.store.get("uploads/202612/b.png"))


# ----------------------------------------------------------------------------
# 对象存储后端：删除
# ----------------------------------------------------------------------------
class TestS3Delete(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeS3Client()
        self.s3 = make_s3(self.client)

    def test_delete_existing_returns_true(self) -> None:
        self.s3.put("x/d.bin", b"d")
        self.assertTrue(self.s3.delete("x/d.bin"))
        self.assertFalse(self.s3.exists("x/d.bin"))

    def test_delete_missing_is_idempotent_true(self) -> None:
        # S3 的 delete_object 对不存在的 key 也返回成功
        self.assertTrue(self.s3.delete("x/none.bin"))

    def test_delete_on_client_error_returns_false(self) -> None:
        s3 = make_s3(FakeS3Client(fail_delete=True))
        self.assertFalse(s3.delete("x/any.bin"))

    def test_delete_prefix_counts_and_batches(self) -> None:
        for name in ("demo/a.txt", "demo/b.txt", "keep/c.txt"):
            self.s3.put(name, b"x")
        self.assertEqual(self.s3.delete_prefix("demo"), 2)
        self.assertEqual(sorted(self.client.store), ["uploads/keep/c.txt"])

    def test_delete_prefix_pages_multiple_batches(self) -> None:
        # 5 个对象、每页 2 个 -> 分 3 次 list，delete_objects 至少调用 3 次
        client = FakeS3Client(page_size=2)
        s3 = make_s3(client)
        for i in range(5):
            s3.put(f"demo/{i}.txt", b"x")
        removed = s3.delete_prefix("demo")
        self.assertEqual(removed, 5)
        self.assertGreaterEqual(client.calls["delete_many"], 3)
        self.assertEqual(client.store, {})

    def test_delete_prefix_empty_returns_zero(self) -> None:
        self.s3.put("keep/a.txt", b"x")
        self.assertEqual(self.s3.delete_prefix("demo"), 0)
        self.assertEqual(sorted(self.client.store), ["uploads/keep/a.txt"])


# ----------------------------------------------------------------------------
# 对象存储后端：配置与探活
# ----------------------------------------------------------------------------
class TestS3InitAndProbe(unittest.TestCase):
    def test_probe_404_passes(self) -> None:
        s3 = make_s3(FakeS3Client())
        s3._probe()                      # 空桶：head 返回 404 -> 视为连通

    def test_probe_403_raises(self) -> None:
        s3 = make_s3(FakeS3Client(fail_head=403))
        with self.assertRaises(FakeClientError):
            s3._probe()

    def test_init_reads_env_and_probes(self) -> None:
        with mock.patch.dict(sys.modules, _install_fake_boto3()), \
                mock.patch.dict(os.environ, S3_ENV, clear=False):
            s3 = S3Storage()             # 空桩 -> 探活 404 -> 构造成功
        self.assertEqual(s3.bucket, "test-bucket")
        self.assertEqual(s3.prefix, "uploads")
        self.assertEqual(LAST_S3_KWARGS.get("endpoint_url"), "https://s3.test.local")
        self.assertEqual(LAST_S3_KWARGS.get("region_name"), "eu-west")
        self.assertEqual(LAST_S3_KWARGS.get("aws_access_key_id"), "AKIATESTKEY")

    def test_init_missing_secret_raises(self) -> None:
        env = dict(S3_ENV)
        env["S3_SECRET_KEY"] = ""
        with mock.patch.dict(sys.modules, _install_fake_boto3()), \
                mock.patch.dict(os.environ, env, clear=False):
            with self.assertRaises(RuntimeError) as ctx:
                S3Storage()
        self.assertIn("S3 配置不完整", str(ctx.exception))


# ----------------------------------------------------------------------------
# 后端选择
# ----------------------------------------------------------------------------
class TestBuildStorage(unittest.TestCase):
    def test_without_bucket_uses_local(self) -> None:
        with TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"S3_BUCKET": ""}, clear=False):
                st = build_storage(Path(tmp))
        self.assertEqual(st.mode, "local")
        self.assertEqual(st.root, Path(tmp))

    def test_with_bucket_uses_s3(self) -> None:
        with TemporaryDirectory() as tmp:
            with mock.patch.dict(sys.modules, _install_fake_boto3()), \
                    mock.patch.dict(os.environ, S3_ENV, clear=False):
                st = build_storage(Path(tmp))
        self.assertEqual(st.mode, "s3")

    def test_incomplete_s3_config_does_not_fall_back(self) -> None:
        # 配置了桶但参数不全时必须快速失败，不能静默退回本地磁盘
        env = dict(S3_ENV)
        env["S3_ACCESS_KEY"] = ""
        with TemporaryDirectory() as tmp:
            with mock.patch.dict(sys.modules, _install_fake_boto3()), \
                    mock.patch.dict(os.environ, env, clear=False):
                with self.assertRaises(RuntimeError):
                    build_storage(Path(tmp))


if __name__ == "__main__":
    unittest.main(verbosity=2)
