"""首次启动初始化：分类字典、站点设置、示例资料。"""

from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

from .db import Database, now_iso
from .security import hash_password

DEFAULT_OPTIONS: dict[str, list[str]] = {
    "stage": ["小学", "初中", "高中"],
    "grade": [
        "一年级", "二年级", "三年级", "四年级", "五年级", "六年级",
        "七年级", "八年级", "九年级", "高一", "高二", "高三",
    ],
    "subject": [
        "语文", "数学", "英语", "物理", "化学", "生物", "历史", "地理",
        "道德与法治", "科学", "政治", "信息技术",
    ],
    "volume": ["上册", "下册", "全一册"],
    "version": [
        "人教版", "苏教版", "北师大版", "外研版", "沪教版",
        "浙教版", "湘教版", "译林版", "人教A版", "通用版",
    ],
    "unit": [
        "第一单元", "第二单元", "第三单元", "第四单元",
        "第五单元", "第六单元", "第七单元", "第八单元",
        "期中复习", "期末复习", "专题突破",
    ],
}

DEFAULT_SETTINGS = {
    "site_title": "知页 · 中小学资料图集与文档库",
    "site_subtitle": "小学 / 初中 / 高中 图文资料与文档资源统一检索，按学段、学科、教材版本快速定位",
    "site_notice": "",
    "page_size": "24",
}

DEMO_ITEMS = [
    {
        "title": "一年级上册语文 · 拼音与识字图卡",
        "stage": "小学", "grade": "一年级", "subject": "语文",
        "volume": "上册", "version": "人教版", "unit": "第一单元",
        "kind": "image", "count": 6, "color": "#E63946", "featured": 1,
        "summary": "把声母、韵母、整体认读音节与常用汉字整理成图卡，课堂投屏、打印张贴都方便。",
        "tags": "拼音,识字,图卡",
    },
    {
        "title": "三年级下册数学 · 面积与周长思维图卡",
        "stage": "小学", "grade": "三年级", "subject": "数学",
        "volume": "下册", "version": "北师大版", "unit": "第四单元",
        "kind": "image", "count": 5, "color": "#0CA678", "featured": 1,
        "summary": "长方形、正方形面积与周长的公式推导与易错点对照，配典型例题图示。",
        "tags": "面积,周长,思维导图",
    },
    {
        "title": "六年级上册英语 · 单元重点词汇图集",
        "stage": "小学", "grade": "六年级", "subject": "英语",
        "volume": "上册", "version": "人教版", "unit": "第二单元",
        "kind": "image", "count": 6, "color": "#B7791F", "featured": 0,
        "summary": "按话题归类的核心词汇与常用句型，配情景插画，便于晨读与背诵。",
        "tags": "词汇,句型,晨读",
    },
    {
        "title": "八年级上册物理 · 声现象实验图集",
        "stage": "初中", "grade": "八年级", "subject": "物理",
        "volume": "上册", "version": "人教版", "unit": "第二单元",
        "kind": "image", "count": 5, "color": "#7048E8", "featured": 1,
        "summary": "音调、响度、音色与声的传播，实验装置与现象对照整理。",
        "tags": "声现象,实验,图示",
    },
    {
        "title": "七年级上册历史 · 朝代线索图卡",
        "stage": "初中", "grade": "七年级", "subject": "历史",
        "volume": "上册", "version": "人教版", "unit": "第三单元",
        "kind": "image", "count": 5, "color": "#C2255C", "featured": 0,
        "summary": "以时间轴串起秦汉至南北朝的政治、经济与文化线索，适合复习串联。",
        "tags": "时间轴,朝代,复习",
    },
    {
        "title": "九年级下册化学 · 方程式速记手册",
        "stage": "初中", "grade": "九年级", "subject": "化学",
        "volume": "下册", "version": "人教版", "unit": "专题突破",
        "kind": "doc", "count": 0, "color": "#1C7ED6", "featured": 1,
        "summary": "按反应类型整理初中常见化学方程式与配平要点，附易错标注。",
        "tags": "方程式,中考,速记",
    },
    {
        "title": "高一数学 · 集合与函数知识框架",
        "stage": "高中", "grade": "高一", "subject": "数学",
        "volume": "全一册", "version": "人教A版", "unit": "第一单元",
        "kind": "image", "count": 6, "color": "#0B7285", "featured": 1,
        "summary": "集合运算、函数概念与基本初等函数的框架图，标注常见考法。",
        "tags": "集合,函数,框架",
    },
    {
        "title": "高三英语 · 写作模板与范文选",
        "stage": "高中", "grade": "高三", "subject": "英语",
        "volume": "全一册", "version": "通用版", "unit": "专题突破",
        "kind": "doc", "count": 0, "color": "#2B8A3E", "featured": 0,
        "summary": "应用文与读后续写的结构模板、常用句式和高分范文，按体裁分类。",
        "tags": "写作,模板,高考",
    },
]


def _card_svg_bytes(title: str, caption: str, index: int, color: str) -> bytes:
    """生成一张示例图卡（SVG），返回文件字节。"""
    dots = "".join(
        f'<circle cx="{120 + (i % 6) * 120}" cy="{880 + (i // 6) * 60}" r="5" fill="{color}" opacity="0.25"/>'
        for i in range(18)
    )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="1200" viewBox="0 0 900 1200">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="{color}18"/>
    </linearGradient>
    <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
      <path d="M40 0H0V40" fill="none" stroke="{color}" stroke-opacity="0.07" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="900" height="1200" fill="url(#bg)"/>
  <rect width="900" height="1200" fill="url(#grid)"/>
  <circle cx="760" cy="170" r="180" fill="{color}" opacity="0.10"/>
  <circle cx="120" cy="1050" r="120" fill="{color}" opacity="0.08"/>
  <rect x="70" y="70" width="760" height="1060" rx="28" fill="none" stroke="{color}" stroke-opacity="0.25"/>
  <text x="110" y="210" font-family="'Microsoft YaHei','PingFang SC',sans-serif" font-size="26" fill="{color}" letter-spacing="6">示例资料 · 图卡</text>
  <text x="110" y="330" font-family="'Microsoft YaHei','PingFang SC',sans-serif" font-size="62" font-weight="700" fill="#1A1A1A">{escape(title[:14])}</text>
  <text x="110" y="404" font-family="'Microsoft YaHei','PingFang SC',sans-serif" font-size="40" font-weight="700" fill="#1A1A1A">{escape(title[14:28]) if len(title) > 14 else ''}</text>
  <foreignObject x="110" y="460" width="680" height="240">
    <div xmlns="http://www.w3.org/1999/xhtml" style="font-family:'Microsoft YaHei','PingFang SC',sans-serif;font-size:26px;line-height:1.9;color:#495057;">{escape(caption)}</div>
  </foreignObject>
  <rect x="110" y="740" width="196" height="56" rx="28" fill="{color}" opacity="0.12"/>
  <text x="208" y="778" text-anchor="middle" font-family="'Microsoft YaHei','PingFang SC',sans-serif" font-size="24" fill="{color}">第 {index} 页</text>
  {dots}
  <text x="110" y="1080" font-family="'Microsoft YaHei','PingFang SC',sans-serif" font-size="22" fill="#ADB5BD">在管理后台上传自己的图片即可替换示例内容</text>
</svg>
"""
    return svg.encode("utf-8")


def _demo_doc_bytes(title: str, summary: str) -> bytes:
    text = (
        f"{title}\n{'=' * 40}\n\n{summary}\n\n"
        "这是首次启动生成的示例文档，用于演示文档类资源的展示与下载。\n"
        "在管理后台编辑该资源并上传自己的 PDF / Word 文件即可替换。\n"
    )
    return text.encode("utf-8")


def seed_demo(db: Database, storage, uploads_dir: Path) -> list[int]:
    """写入示例资源（文件经存储层落盘或上传对象存储），返回资源 id 列表。"""
    ids: list[int] = []
    for item in DEMO_ITEMS:
        slug = f"demo-{item['stage']}-{item['grade']}-{item['subject']}-{item['unit']}"
        slug = slug.replace(" ", "")
        files: list[dict] = []
        if item["kind"] == "image":
            for i in range(1, int(item["count"]) + 1):
                name = f"{item['subject']}{item['grade']}图卡-{i:02d}.svg"
                rel = f"demo/{slug}-{i:02d}.svg"
                data = _card_svg_bytes(
                    f"{item['subject']} · {item['grade']}", item["summary"], i, str(item["color"])
                )
                storage.put(rel, data)
                files.append(
                    {
                        "name": name,
                        "path": rel,
                        "size": len(data),
                        "mime": "image/svg+xml",
                        "type": "image",
                    }
                )
        else:
            name = f"{item['title']}.txt"
            rel = f"demo/{slug}.txt"
            data = _demo_doc_bytes(str(item["title"]), str(item["summary"]))
            storage.put(rel, data)
            files.append(
                {
                    "name": name,
                    "path": rel,
                    "size": len(data),
                    "mime": "text/plain; charset=utf-8",
                    "type": "doc",
                }
            )
        cover = files[0]["path"] if item["kind"] == "image" else ""
        now = now_iso()
        ids.append(
            db.insert(
                """INSERT INTO resources
                (title, stage, grade, subject, volume, version, unit, kind, summary, tags,
                 cover, files, status, featured, views, downloads, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item["title"], item["stage"], item["grade"], item["subject"],
                    item["volume"], item["version"], item["unit"], item["kind"],
                    item["summary"], item["tags"], cover,
                    json.dumps(files, ensure_ascii=False),
                    1, int(item["featured"]), 0, 0, now, now,
                ),
            )
        )
    db.set_setting("demo_ids", json.dumps(ids))
    return ids


def initialize(db: Database, storage, uploads_dir: Path, admin_password: str) -> None:
    """幂等初始化：缺什么补什么，不覆盖已有数据。"""
    if db.scalar("SELECT COUNT(*) FROM options", default=0) == 0:
        rows = []
        for category, names in DEFAULT_OPTIONS.items():
            for idx, name in enumerate(names):
                rows.append((category, name, idx))
        db.executemany("INSERT INTO options (category, name, sort) VALUES (?, ?, ?)", rows)

    settings = db.get_settings()
    for key, value in DEFAULT_SETTINGS.items():
        if key not in settings:
            db.set_setting(key, value)
    if "admin_password_hash" not in settings:
        db.set_setting("admin_password_hash", hash_password(admin_password))

    if "demo_seeded" not in settings and db.scalar("SELECT COUNT(*) FROM resources", default=0) == 0:
        seed_demo(db, storage, uploads_dir)
        db.set_setting("demo_seeded", "1")
    elif "demo_seeded" not in settings:
        db.set_setting("demo_seeded", "1")
