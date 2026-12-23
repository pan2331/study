# 知页 · 中小学资料图集与文档库

小学、初中、高中三个学段的图文资料与文档资源库。前台按「学段 / 年级 / 学科 / 册次 + 教材版本 / 单元」多维筛选，后台可上传图集图片、文档文件并维护分类与站点信息。

- 本地测试：只用 Python 标准库（http.server + sqlite3），**不需要安装任何第三方包**
- 正式部署：设置数据库连接串即可切换到 **PostgreSQL**
- 端口不写死：默认自动选择空闲端口，也可以在 config.json 中指定

---

## 一、快速开始

1. 安装 Python 3.9 或更高版本（安装时勾选 “Add Python to PATH”）。
2. 双击 `start.bat`。
3. 控制台会打印访问地址，例如：

   ```
   前台地址：http://127.0.0.1:2761/
   管理后台：http://127.0.0.1:2761/admin
   ```

   程序也会自动在浏览器中打开前台页面。
4. 首次启动会自动建库、生成筛选分类和 8 条示例资料（后台可一键删除）。
5. 管理后台初始密码：`admin123`（可在后台「站点设置」里修改）。

> 端口每次可能不同（自动分配）。若想固定端口，修改 `config.json` 中的 `"port": 0` 为具体数字（如 `8000`）；被占用时会自动顺延。实际端口同时写入 `data/runtime.json`，控制台也会打印。

---

## 二、目录结构

```
study-library/
├─ app.py              程序入口（HTTP 服务 + 全部接口）
├─ core/               配置、数据库、安全、HTTP 工具、初始化数据
├─ static/             前台页面（index.html）与后台页面（admin.html）
├─ data/               运行时生成：SQLite 数据库、上传文件、日志
│   ├─ library.db      本地数据库
│   ├─ uploads/        上传的图片与文档（保留原始文件名前缀）
│   ├─ app.log         运行日志
│   └─ runtime.json    本次启动的实际端口与地址
├─ config.json         端口、数据库、上传大小等配置
├─ requirements-pg.txt 仅 PostgreSQL 模式需要：psycopg2-binary
├─ start.bat           双击启动
└─ 使用说明.md
```

备份：直接复制整个 `data` 目录即可（数据库 + 上传文件）。迁移到新电脑时，连同程序目录一起复制。

---

## 三、端口配置

优先级：环境变量 > config.json > 默认值。

| 配置项 | 环境变量 | 说明 |
|---|---|---|
| `port` | `PORT` | `0` 表示自动选择空闲端口；指定数字则固定（占用时自动顺延） |
| `host` | `HOST` | 默认 `0.0.0.0`，同一局域网可用 `http://本机IP:端口` 访问 |
| `max_upload_mb` | `MAX_UPLOAD_MB` | 单次上传总大小上限，默认 100MB |

示例（PowerShell，临时指定端口）：

```powershell
$env:PORT=8080; python app.py
```

---

## 四、切换到 PostgreSQL

### 1. 准备数据库

在 PostgreSQL 中执行（示例）：

```sql
CREATE USER study WITH PASSWORD '你的密码';
CREATE DATABASE study_library OWNER study ENCODING 'UTF8';
-- PostgreSQL 15 及以上需要：
\c study_library
GRANT ALL ON SCHEMA public TO study;
```

### 2. 安装驱动

```powershell
pip install psycopg2-binary
```

### 3. 填写连接串

修改 `config.json`：

```json
{
  "database_url": "postgresql://study:你的密码@127.0.0.1:5432/study_library"
}
```

或使用环境变量 `DATABASE_URL`（优先级更高）。

### 4. 启动

启动后程序自动建表（首次为空库），控制台「数据库」一行会显示 `PostgreSQL`。后台「站点设置 → 运行信息」也能确认当前连接。

> 说明：本地 SQLite 与 PostgreSQL 使用同一套业务代码，切换后已有的 SQLite 数据不会自动迁移，需要在空库中重新上传，或用 SQL 工具导入。
> 连接失败时程序会明确提示并退出（不会静默降级），请检查连接串、数据库服务与网络。

---

## 五、管理后台

访问 `/admin`，输入密码登录。包含四个模块：

- **概览**：资料总数、图集/文档数量、累计浏览与下载、最近更新。
- **资料管理**：搜索、按类型/状态筛选；新增、编辑、上架/下架、删除。
  - 编辑时可上传多个图片或文档，点击「设为封面」指定封面图（不设封面则自动用第一张图片）。
  - 删除资料会同时移除 `data/uploads` 中的文件副本（若没有其它资料引用）。
- **分类管理**：维护学段、年级、学科、册次、教材版本、单元节点。重命名会同步更新已有资料；删除被使用的选项会提示影响数量，确认后清空相关资料的该字段。
- **站点设置**：站点名称、副标题、顶部公告、每页数量；修改管理密码；查看数据库类型、端口、上传目录；删除示例数据。

### 忘记密码怎么办

1. 关闭程序；
2. 以环境变量 `RESET_ADMIN_PASSWORD=1` 启动一次（PowerShell：`$env:RESET_ADMIN_PASSWORD=1; python app.py`）；
3. 密码会被重置为 `config.json` 中的 `admin_password`（默认 `admin123`），之后正常启动即可。

---

## 六、前台使用

- **筛选**：五行胶囊分别对应学段、年级（随学段联动）、学科、册次 + 教材版本、单元/节点。计数随其它筛选条件实时变化。
- **搜索**：标题、简介、标签模糊搜索；支持「推荐优先 / 最新上传 / 浏览最多」排序。
- **详情**：点击卡片右侧滑出详情，图集可逐张预览（支持键盘左右方向键、Esc 关闭），也可打包下载 ZIP；文档可单独下载。
- 筛选条件会写入地址栏，刷新或分享链接后仍保留。

---

## 七、常见问题

**Q：双击 start.bat 一闪而过？**
A：多为没有安装 Python 或未加入 PATH。可在命令行执行 `python --version` 验证；日志见 `data/app.log`。

**Q：浏览器打开是旧页面？**
A：按 `Ctrl + F5` 强制刷新。静态资源已设置为每次校验，正常刷新即可更新。

**Q：能上传哪些文件？**
A：图片：jpg / jpeg / png / gif / webp / svg / bmp / avif；文档：pdf / doc / docx / xls / xlsx / ppt / pptx / txt / md / csv / zip / rar / 7z / epub / html。单次上传总量受 `max_upload_mb` 限制。

**Q：扫描版 PDF 能搜到里面的文字吗？**
A：本系统按资料的标题、简介、标签检索，不解析文档正文内容。建议在简介里写明关键词。

**Q：手机/其他电脑能访问吗？**
A：可以，`host` 默认 `0.0.0.0`。用 `http://运行程序的电脑IP:端口` 访问，注意放行防火墙。公网访问请通过反向代理并自行加 HTTPS。


