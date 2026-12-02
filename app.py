# -*- coding: utf-8 -*-
"""
东阳市数联信息技术服务部 - 学习资料图集与文档库平台（S3对象存储版本）
页面：首页 /、小学 /primary、中学 /middle、高中 /high
功能：三个学部的资料图集与文档库，支持文件上传、批量导入、删除、筛选、搜索
存储：所有文件和元数据存储在Naijacloud S3兼容对象存储桶中，跨部署持久化
"""
from __future__ import annotations

import json
import mimetypes
import os
import uuid
import datetime
from pathlib import Path
from botocore.config import Config
import boto3
from flask import Flask, request, make_response, jsonify, session, redirect, url_for, Response

app = Flask(__name__)
# 上传体积上限（MB），默认 200，可用环境变量 MAX_UPLOAD_MB 覆盖
app.config['MAX_CONTENT_LENGTH'] = int(os.environ.get('MAX_UPLOAD_MB', '200')) * 1024 * 1024
app.secret_key = os.environ.get('SECRET_KEY', 'change-me-in-production')

# ============ 管理员账号配置 ============
ADMIN_USER = os.environ.get('ADMIN_USER', 'admin')
ADMIN_PASS = os.environ.get('ADMIN_PASS', 'admin123')

# ============ S3 对象存储配置 ============
S3_ENDPOINT = os.environ.get('S3_ENDPOINT', 'https://eu.storage.naijacloud.app')
S3_ACCESS_KEY = os.environ.get('S3_ACCESS_KEY', 'NCDBDB73236282E7FA0147A855071C0F69B')
S3_SECRET_KEY = os.environ.get('S3_SECRET_KEY', '37be5ee46d4daff9ca82d2d69f85a92a2c0d017c3e221a3e091920a188c057f1')
S3_BUCKET = os.environ.get('S3_BUCKET', 'datelink2331')
S3_REGION = os.environ.get('S3_REGION', 'eu-west')
S3_SIGN_EXPIRES = int(os.environ.get('S3_SIGN_EXPIRES', '3600'))  # 签名URL有效期，默认1小时

# 初始化S3客户端
s3 = boto3.client(
    's3',
    endpoint_url=S3_ENDPOINT,
    aws_access_key_id=S3_ACCESS_KEY,
    aws_secret_access_key=S3_SECRET_KEY,
    region_name=S3_REGION,
    config=Config(signature_version='s3v4')
)

# ============ 静态文件目录（仅用于logo等静态资源，不存用户上传文件） ============
BASE_DIR = Path(__file__).parent.resolve()
STATIC_DIR = BASE_DIR / 'static'

# ============ 学部配置 ============
LEVELS = {
    'primary': {
        'name': '小学资料图集与文档库',
        'short': '小学',
        'icon': '📘',
        'grades': ['一年级', '二年级', '三年级', '四年级', '五年级', '六年级'],
        'volumes': ['上册', '下册'],
        'versions': ['人教版', '苏教版', '北师大版', '西师大版'],
    },
    'middle': {
        'name': '中学资料图集与文档库',
        'short': '中学',
        'icon': '📗',
        'grades': ['七年级', '八年级', '九年级'],
        'volumes': ['上册', '下册'],
        'versions': ['人教版', '苏教版', '北师大版', '沪教版', '鲁教版'],
    },
    'high': {
        'name': '高中学资料图集与文档库',
        'short': '高中',
        'icon': '📕',
        'grades': ['高一', '高二', '高三'],
        'volumes': ['上册', '下册'],
        'versions': ['人教版', '苏教版', '北师大版', '人教A版', '人教B版'],
    },
}

DEFAULT_LEVEL = 'primary'
COMPANY = '东阳市数联信息技术服务部'

# ============ 学部卡片配色 ============
cfg_colors = {
    'primary': {'from': '#c62828', 'to': '#ef5350'},
    'middle': {'from': '#1565c0', 'to': '#42a5f5'},
    'high': {'from': '#2e7d32', 'to': '#66bb6a'},
}

# ============ 文件存储辅助 ============
FILE_ICONS = {
    '.pdf': '📄', '.doc': '📝', '.docx': '📝', '.ppt': '📊', '.pptx': '📊',
    '.xls': '📋', '.xlsx': '📋', '.jpg': '🖼️', '.jpeg': '🖼️', '.png': '🖼️',
    '.gif': '🖼️', '.bmp': '🖼️', '.mp4': '🎬', '.avi': '🎬', '.mov': '🎬',
    '.mp3': '🎵', '.wav': '🎵', '.txt': '📃', '.zip': '📦', '.rar': '📦',
}

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'}


def get_file_icon(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return FILE_ICONS.get(ext, '📎')


def is_image_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in IMAGE_EXTS


def s3_key(level: str, filename: str) -> str:
    """生成S3对象键，按学部分目录存储"""
    return f"{level}/{filename}"


def load_metadata(level: str) -> list[dict]:
    """从S3加载学部元数据"""
    meta_key = s3_key(level, '_metadata.json')
    try:
        response = s3.get_object(Bucket=S3_BUCKET, Key=meta_key)
        return json.loads(response['Body'].read().decode('utf-8'))
    except Exception as e:
        # 元数据不存在时返回空列表
        return []


def save_metadata(level: str, data: list[dict]):
    """保存元数据到S3"""
    meta_key = s3_key(level, '_metadata.json')
    s3.put_object(
        Bucket=S3_BUCKET,
        Key=meta_key,
        Body=json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'),
        ContentType='application/json; charset=utf-8'
    )


def get_signed_url(level: str, stored_name: str, expires: int = S3_SIGN_EXPIRES) -> str:
    """生成S3私有文件的临时签名访问URL"""
    key = s3_key(level, stored_name)
    return s3.generate_presigned_url(
        'get_object',
        Params={'Bucket': S3_BUCKET, 'Key': key},
        ExpiresIn=expires
    )


def file_size_str(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f'{size_bytes} B'
    elif size_bytes < 1024 * 1024:
        return f'{size_bytes / 1024:.1f} KB'
    else:
        return f'{size_bytes / (1024 * 1024):.1f} MB'


# ============ 全局样式 ============
BASE_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:"Georgia","Times New Roman","PingFang SC","Microsoft YaHei","Noto Serif SC",serif;background:#faf6f0;color:#3e2723;line-height:1.7}
a{color:inherit;text-decoration:none}

/* ===== 顶部导航栏 ===== */
.topnav{position:sticky;top:0;z-index:100;background:rgba(250,246,240,0.96);box-shadow:0 1px 6px rgba(62,39,35,0.08);backdrop-filter:blur(8px);border-bottom:2px solid #d4a96a}
.topnav-inner{max-width:1200px;margin:0 auto;display:flex;align-items:center;gap:16px;padding:12px 20px}
.brand{display:flex;align-items:center;gap:8px;font-size:1.1rem;font-weight:700;color:#5d4037;white-space:nowrap}
.brand-logo{width:36px;height:36px;flex:0 0 auto}
.brand-company{font-size:0.72rem;color:#a1887f;font-weight:400;margin-left:2px}
.level-tabs{display:flex;gap:4px;margin-left:auto}
.level-tab{padding:7px 16px;border-radius:999px;font-size:0.85rem;color:#6d4c41;cursor:pointer;transition:all 0.2s;white-space:nowrap;border:1px solid transparent}
.level-tab:hover{color:#8d6e63;background:#efebe9}
.level-tab.active{background:#6d4c41;color:#fff;font-weight:600}

/* ===== 学部页面顶栏 ===== */
.page-bar{max-width:1200px;margin:0 auto;display:flex;align-items:center;gap:12px;padding:16px 20px 8px}
.page-title{font-size:1.3rem;font-weight:700;color:#4e342e;display:flex;align-items:center;gap:8px}
.page-title .ico{font-size:1.4rem}
.page-count{margin-left:auto;font-size:0.82rem;color:#a1887f}

/* ===== 操作区 ===== */
.toolbar{max-width:1200px;margin:0 auto;display:flex;align-items:center;gap:10px;padding:8px 20px 14px;flex-wrap:wrap}
.search-box{flex:1;min-width:200px;max-width:360px;height:38px;border:1px solid #d7ccc8;border-radius:999px;padding:0 16px 0 38px;font-size:0.85rem;color:#5d4037;background:#fff url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%23a1887f' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'><circle cx='11' cy='11' r='8'/><path d='m21 21-4.3-4.3'/></svg>") no-repeat 12px center;outline:none;transition:border-color 0.2s}
.search-box:focus{border-color:#8d6e63}
.search-box::placeholder{color:#bcaaa4}
.btn-add{background:#c62828;color:#fff;height:38px;padding:0 18px;border-radius:999px;font-size:0.85rem;font-weight:600;border:none;cursor:pointer;display:inline-flex;align-items:center;gap:5px;transition:background 0.2s;white-space:nowrap}
.btn-add:hover{background:#b71c1c}
.btn-ghost{background:#fff;color:#5d4037;height:38px;padding:0 16px;border-radius:999px;font-size:0.85rem;border:1px solid #d7ccc8;cursor:pointer;transition:border-color 0.2s;white-space:nowrap}
.btn-ghost:hover{border-color:#8d6e63}
.btn-stat{background:#fff;color:#5d4037;height:38px;padding:0 16px;border-radius:999px;font-size:0.85rem;border:1px solid #d7ccc8;cursor:pointer;transition:border-color 0.2s;white-space:nowrap}
.btn-stat:hover{border-color:#8d6e63}

/* ===== 筛选标签区 ===== */
.filters{max-width:1200px;margin:0 auto;padding:0 20px 16px;display:flex;flex-direction:column;gap:8px}
.filter-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.filter-label{font-size:0.75rem;color:#a1887f;min-width:56px;font-weight:500}
.tag{padding:5px 14px;border-radius:999px;font-size:0.8rem;cursor:pointer;transition:all 0.15s;border:1px solid transparent;white-space:nowrap}
.tag-default{background:#efebe9;color:#6d4c41}
.tag-default:hover{background:#d7ccc8}
.tag-grade.active{background:#fbe9e7;color:#bf360c;border-color:#ffab91}
.tag-vol.active{background:#fff8e1;color:#e65100;border-color:#ffd54f}
.tag-ver.active{background:#e8f5e9;color:#2e7d32;border-color:#81c784}

/* ===== 内容区 ===== */
.content{max-width:1200px;margin:0 auto;padding:0 20px 40px}
.content-header{display:flex;align-items:center;margin-bottom:16px;font-size:0.82rem;color:#a1887f}
.doc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:16px}
.doc-card{background:#fffdf8;border-radius:12px;overflow:hidden;box-shadow:0 1px 4px rgba(62,39,35,0.08);transition:box-shadow 0.2s,transform 0.2s;cursor:pointer;position:relative;border:1px solid #f0e6d6}
.doc-card:hover{box-shadow:0 6px 20px rgba(62,39,35,0.12);transform:translateY(-2px)}
.doc-thumb{height:140px;display:flex;align-items:center;justify-content:center;font-size:2.4rem;color:#d7ccc8;background:#faf6f0}
.doc-thumb img{width:100%;height:100%;object-fit:cover}
.doc-info{padding:12px 14px}
.doc-title{font-size:0.88rem;font-weight:600;color:#4e342e;margin-bottom:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.doc-meta{font-size:0.72rem;color:#a1887f;display:flex;gap:8px;flex-wrap:wrap}
.doc-meta span{background:#efebe9;padding:1px 8px;border-radius:4px}
.doc-size{font-size:0.68rem;color:#a1887f;margin-top:4px}
.doc-delete{position:absolute;top:8px;right:8px;width:28px;height:28px;border-radius:50%;background:rgba(198,40,40,0.9);color:#fff;border:none;cursor:pointer;font-size:0.9rem;display:none;align-items:center;justify-content:center;transition:background 0.2s;z-index:5}
.doc-card:hover .doc-delete{display:flex}
.doc-delete:hover{background:#b71c1c}
.empty-state{text-align:center;padding:60px 20px;color:#a1887f;font-size:0.9rem}
.empty-state .emoji{font-size:3rem;display:block;margin-bottom:12px;opacity:0.5}

/* ===== 弹窗通用 ===== */
.modal-overlay{position:fixed;inset:0;background:rgba(62,39,35,0.35);z-index:200;display:none;align-items:center;justify-content:center}
.modal-overlay.show{display:flex}
.modal{background:#fffdf8;border-radius:16px;padding:28px 32px;max-width:520px;width:90%;box-shadow:0 20px 60px rgba(62,39,35,0.15);max-height:85vh;overflow-y:auto;border:1px solid #e0d5c8}
.modal h3{font-size:1.1rem;margin-bottom:20px;color:#4e342e;display:flex;align-items:center;gap:8px}
.modal-close{margin-top:20px;text-align:center}
.modal-close button{background:#8d6e63;color:#fff;border:none;padding:8px 24px;border-radius:8px;font-size:0.85rem;cursor:pointer}
.modal-close-btn{background:#8d6e63;color:#fff;border:none;padding:8px 24px;border-radius:8px;font-size:0.85rem;cursor:pointer;font-weight:600}
.modal-close-btn:hover{background:#6d4c41}
.modal-cancel{background:#efebe9;color:#6d4c41;border:1px solid #d7ccc8;padding:8px 24px;border-radius:8px;font-size:0.85rem;cursor:pointer;margin-right:8px}

/* ===== 上传表单 ===== */
.form-group{margin-bottom:16px}
.form-label{display:block;font-size:0.82rem;font-weight:600;color:#5d4037;margin-bottom:6px}
.form-input,.form-select{width:100%;height:38px;border:1px solid #d7ccc8;border-radius:8px;padding:0 12px;font-size:0.85rem;color:#5d4037;outline:none;transition:border-color 0.2s;background:#fff}
.form-input:focus,.form-select:focus{border-color:#8d6e63}
.form-input::placeholder{color:#bcaaa4}
.form-row{display:flex;gap:12px}
.form-row .form-group{flex:1}
.upload-zone{border:2px dashed #d7ccc8;border-radius:12px;padding:32px 20px;text-align:center;cursor:pointer;transition:border-color 0.2s,background 0.2s;background:#faf6f0}
.upload-zone:hover{border-color:#8d6e63;background:#f5f0e8}
.upload-zone.dragover{border-color:#8d6e63;background:#efebe9}
.upload-zone .uz-icon{font-size:2rem;margin-bottom:8px}
.upload-zone .uz-text{font-size:0.85rem;color:#6d4c41}
.upload-zone .uz-hint{font-size:0.72rem;color:#a1887f;margin-top:4px}
.upload-progress{margin-top:12px;display:none}
.upload-progress.show{display:block}
.progress-bar{height:6px;background:#e0d5c8;border-radius:3px;overflow:hidden}
.progress-fill{height:100%;background:#8d6e63;transition:width 0.3s;border-radius:3px}
.progress-text{font-size:0.75rem;color:#6d4c41;margin-top:4px;text-align:center}
.upload-list{margin-top:12px;max-height:200px;overflow-y:auto}
.upload-item{display:flex;align-items:center;gap:8px;padding:6px 10px;background:#faf6f0;border-radius:6px;margin-bottom:4px;font-size:0.78rem}
.upload-item .ui-name{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.upload-item .ui-status{font-size:0.72rem;font-weight:600}
.upload-item .ui-status.ok{color:#2e7d32}
.upload-item .ui-status.err{color:#c62828}

/* ===== 统计弹窗 ===== */
.stat-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.stat-item{text-align:center;padding:14px;background:#faf6f0;border-radius:10px}
.stat-num{font-size:1.6rem;font-weight:700;color:#6d4c41}
.stat-label{font-size:0.72rem;color:#a1887f;margin-top:4px}

/* ===== 首页后台管理区 ===== */
.admin-section{max-width:1100px;margin:0 auto;padding:40px 20px}
.admin-section h2{font-size:1.5rem;font-weight:700;color:#1f2937;margin-bottom:24px;text-align:center}
.admin-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}
.admin-card{background:#fff;border-radius:12px;padding:20px;box-shadow:0 1px 4px rgba(0,0,0,0.06)}
.admin-card-title{font-size:0.95rem;font-weight:600;color:#1f2937;margin-bottom:12px;display:flex;align-items:center;gap:6px}
.admin-card-row{display:flex;justify-content:space-between;align-items:center;padding:6px 0;font-size:0.82rem;border-bottom:1px solid #efebe9}
.admin-card-row:last-child{border-bottom:none}
.admin-card-row .label{color:#a1887f}
.admin-card-row .value{font-weight:600;color:#4e342e}
.admin-btn{display:inline-block;background:#8d6e63;color:#fff;padding:6px 16px;border-radius:8px;font-size:0.78rem;font-weight:600;margin-top:12px;cursor:pointer;border:none;transition:background 0.2s}
.admin-btn:hover{background:#6d4c41}
.admin-btn-outline{background:#fff;color:#8d6e63;border:1px solid #8d6e63}
.admin-btn-outline:hover{background:#efebe9}

/* ===== 页脚 ===== */
.footer{text-align:center;padding:24px 20px;color:#a1887f;font-size:0.78rem;border-top:2px solid #d4a96a;margin-top:20px;background:#f5f0e8}

/* ===== 响应式：平板 (≤1024px) ===== */
@media(max-width:1024px){
    .doc-grid{grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}
    .doc-thumb{height:120px}
    .cards-grid{grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}
    .admin-grid{grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}
    .home-hero{padding:40px 20px 30px}
    .hero-logo-video{height:100px}
    .home-cards{padding:40px 16px 16px}
    .upload-panel{max-width:100%}
}

/* ===== 响应式：手机 (≤640px) ===== */
@media(max-width:640px){
    /* 导航栏 */
    .topnav-inner{flex-wrap:wrap;gap:6px;padding:8px 12px}
    .brand{font-size:0.95rem;gap:6px}
    .logo-video{height:28px;min-width:28px}
    .logo-svg,.logo-fallback{width:28px;height:28px}
    .brand-company{display:none}
    .level-tabs{margin-left:0;width:100%;justify-content:center;gap:6px;overflow-x:auto;-webkit-overflow-scrolling:touch}
    .level-tab{padding:6px 12px;font-size:0.78rem;flex:0 0 auto}
    .admin-logged{width:100%;justify-content:center;padding:4px 0}
    .btn-logout{height:30px;padding:0 12px;font-size:0.75rem}
    #admin-login-tab{width:100%;text-align:center}

    /* 学部标题栏 */
    .page-bar{padding:10px 12px 6px}
    .page-title{font-size:1.1rem}
    .page-title .ico{font-size:1.2rem}

    /* 上传面板 */
    .upload-panel{margin:0 12px 12px;border-radius:10px}
    .upload-panel-header{padding:10px 14px}
    .upload-panel-header h3{font-size:0.9rem}
    .upload-panel-body{padding:14px}
    .form-row{flex-direction:column;gap:10px}
    .form-group{margin-bottom:12px}
    .form-label{font-size:0.78rem}
    .form-input,.form-select{height:36px;font-size:0.82rem}
    .upload-zone{padding:20px 14px}
    .upload-zone .uz-icon{font-size:1.6rem}
    .upload-zone .uz-text{font-size:0.8rem}
    .upload-submit-btn{padding:9px 28px;font-size:0.85rem}

    /* 操作区 */
    .toolbar{flex-direction:column;align-items:stretch;padding:6px 12px 10px;gap:8px}
    .search-box{min-width:0;max-width:none;height:36px;font-size:0.82rem;padding:0 14px 0 34px}
    .btn-ghost,.btn-stat{width:100%;justify-content:center;height:36px;font-size:0.82rem}

    /* 筛选标签 */
    .filters{padding:0 12px 12px}
    .filter-label{min-width:42px;font-size:0.72rem}
    .tag{padding:4px 10px;font-size:0.76rem}

    /* 内容区 */
    .content{padding:0 12px 30px}
    .content-header{font-size:0.76rem;margin-bottom:10px}
    .doc-grid{grid-template-columns:1fr;gap:10px}
    .doc-thumb{height:100px}
    .doc-info{padding:10px 12px}
    .doc-title{font-size:0.84rem}
    .doc-meta{font-size:0.68rem}
    .doc-delete{width:26px;height:26px;font-size:0.82rem}
    /* 手机端删除按钮始终可见（无 hover） */
    .doc-card .doc-delete{display:flex}
    .empty-state{padding:40px 16px;font-size:0.85rem}
    .empty-state .emoji{font-size:2.4rem}

    /* 弹窗 */
    .modal{width:94%;padding:20px 18px;border-radius:12px}
    .modal h3{font-size:1rem;margin-bottom:14px}
    .stat-grid{grid-template-columns:repeat(2,1fr);gap:8px}
    .stat-item{padding:10px}
    .stat-num{font-size:1.3rem}
    .stat-label{font-size:0.68rem}

    /* 首页 hero */
    .home-hero{padding:30px 16px 24px}
    .hero-logo-video{height:80px}
    .hero-tagline{font-size:0.95rem;margin-bottom:20px}
    .hero-btn{padding:10px 20px;font-size:0.85rem}
    .section-title{font-size:1.2rem;margin-bottom:16px}

    /* 首页卡片 */
    .home-cards{padding:30px 12px 12px}
    .cards-grid{grid-template-columns:1fr;gap:14px}
    .level-card-banner{height:60px}
    .level-card-icon-lg{font-size:2rem}
    .level-card-body{padding:18px 18px 20px}
    .level-card-name{font-size:1.05rem}
    .level-card-desc{font-size:0.76rem}
    .level-card-stats{gap:12px;padding:10px 0;margin-bottom:14px}
    .lc-num{font-size:0.95rem}
    .lc-label{font-size:0.64rem}
    .level-card-btn{padding:8px 20px;font-size:0.8rem}

    /* 首页后台管理 */
    .admin-section{padding:24px 12px 12px}
    .admin-grid{grid-template-columns:1fr;gap:12px}
    .admin-card{padding:16px}
    .admin-card-title{font-size:0.88rem}
    .admin-card-row{font-size:0.78rem}
    .admin-btn{padding:5px 14px;font-size:0.74rem}

    /* 页脚 */
    .footer{padding:16px 12px;font-size:0.72rem}

    /* Logo 视频弹窗 */
    .logo-video-player{max-width:95vw}
    .logo-video-player video{max-width:95vw;max-height:70vh}
    .logo-player-toolbar{top:-34px;gap:8px}
    .logo-close-btn,.logo-mute-btn{width:32px;height:32px;font-size:1rem}
}

/* ===== Logo SVG 样式 ===== */
.logo-svg{width:36px;height:36px}
.logo-video{height:36px;width:auto;min-width:36px;flex:0 0 auto;border-radius:6px;object-fit:contain;pointer-events:none}
.logo-fallback{display:none;width:36px;height:36px;flex:0 0 auto}
.admin-logged{display:none;align-items:center;gap:8px}
.admin-logged.show{display:flex}
.btn-logout{background:#efebe9;color:#6d4c41;border:1px solid #d7ccc8;height:34px;padding:0 14px;border-radius:999px;font-size:0.8rem;cursor:pointer;transition:all 0.2s}
.btn-logout:hover{background:#d7ccc8;color:#c62828;border-color:#ffab91}

/* ===== 内联上传面板 ===== */
.upload-panel{background:#fffdf8;border:1px solid #e0d5c8;border-radius:12px;margin:0 auto 16px;max-width:1200px;overflow:hidden;box-shadow:0 1px 4px rgba(62,39,35,0.06)}
.upload-panel-header{display:flex;align-items:center;justify-content:space-between;padding:14px 20px;background:#f5f0e8;border-bottom:1px solid #e0d5c8}
.upload-panel-header h3{font-size:1rem;font-weight:700;color:#4e342e}
.upload-toggle-btn{background:#fff;color:#6d4c41;border:1px solid #d7ccc8;padding:5px 14px;border-radius:999px;font-size:0.78rem;cursor:pointer;transition:all 0.2s}
.upload-toggle-btn:hover{background:#efebe9}
.upload-panel-body{padding:20px}
.upload-submit-row{text-align:center;margin-top:16px}
.upload-submit-btn{background:#8d6e63;color:#fff;border:none;padding:10px 40px;border-radius:10px;font-size:0.9rem;font-weight:600;cursor:pointer;transition:background 0.2s}
.upload-submit-btn:hover{background:#6d4c41}

/* ===== 图片预览弹窗 ===== */
.img-preview-overlay{background:rgba(0,0,0,0.85);z-index:300}
.img-preview-wrap{position:relative;max-width:95vw;max-height:90vh;display:flex;align-items:center;justify-content:center}
.img-preview-wrap img{max-width:95vw;max-height:85vh;border-radius:8px;box-shadow:0 8px 40px rgba(0,0,0,0.5);object-fit:contain}
.img-preview-close{position:absolute;top:-16px;right:-16px;width:40px;height:40px;border-radius:50%;background:rgba(255,255,255,0.9);color:#3e2723;border:none;cursor:pointer;font-size:1.2rem;display:flex;align-items:center;justify-content:center;transition:background 0.2s;z-index:1}
.img-preview-close:hover{background:#fff;transform:scale(1.1)}
.doc-thumb img{cursor:pointer;transition:transform 0.2s}
.doc-thumb img:hover{transform:scale(1.05)}

/* ===== Logo 视频弹窗 ===== */
.logo-wrap{position:relative;cursor:pointer;flex:0 0 auto}
.logo-play-hint{position:absolute;bottom:-2px;right:-2px;width:14px;height:14px;background:#8d6e63;color:#fff;border-radius:50%;font-size:0.5rem;display:flex;align-items:center;justify-content:center;opacity:0;transition:opacity 0.2s}
.logo-wrap:hover .logo-play-hint{opacity:1}
.logo-video-player{position:relative;max-width:90vw;max-height:85vh}
.logo-video-player video{max-width:90vw;max-height:85vh;border-radius:12px;box-shadow:0 20px 60px rgba(0,0,0,0.4)}
.logo-close-btn{position:absolute;top:-40px;right:0;width:36px;height:36px;border-radius:50%;background:rgba(255,255,255,0.9);color:#3e2723;border:none;cursor:pointer;font-size:1.1rem;display:flex;align-items:center;justify-content:center;transition:background 0.2s}
.logo-close-btn:hover{background:#fff}
"""

# ============ Logo SVG ============
LOGO_SVG = """
<svg class="logo-svg" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
  <rect x="8" y="28" width="32" height="14" rx="3" fill="#3b82f6" opacity="0.85"/>
  <rect x="10" y="18" width="30" height="14" rx="3" fill="#ec4899" opacity="0.9"/>
  <rect x="12" y="8" width="28" height="14" rx="3" fill="#22c55e"/>
  <line x1="16" y1="13" x2="36" y2="13" stroke="white" stroke-width="1.5" stroke-linecap="round" opacity="0.7"/>
  <line x1="16" y1="17" x2="30" y2="17" stroke="white" stroke-width="1.5" stroke-linecap="round" opacity="0.5"/>
</svg>
"""

# ============ JS 交互 ============
PAGE_JS = """
// ===== 登录状态检查 =====
var IS_LOGGED_IN = false;

function checkLoginStatus() {
  fetch('/api/login-status').then(function(r) { return r.json(); }).then(function(d) {
    IS_LOGGED_IN = d.logged_in;
    updateAdminUI();
  }).catch(function() {});
}

function updateAdminUI() {
  var adminBtns = document.querySelectorAll('.btn-add, .btn-ghost:not(.btn-stat)');
  var adminLogged = document.getElementById('admin-logged');
  var adminLoginTab = document.getElementById('admin-login-tab');
  var deleteBtns = document.querySelectorAll('.doc-delete');

  if (IS_LOGGED_IN) {
    // 已登录：显示上传按钮，隐藏登录入口
    adminBtns.forEach(function(btn) { btn.style.display = ''; });
    if (adminLogged) adminLogged.classList.add('show');
    if (adminLoginTab) adminLoginTab.style.display = 'none';
  } else {
    // 未登录：隐藏上传按钮，显示登录入口
    adminBtns.forEach(function(btn) {
      if (btn.classList.contains('btn-add') || btn.textContent.indexOf('批量导入') >= 0) {
        btn.style.display = 'none';
      }
    });
    if (adminLogged) adminLogged.classList.remove('show');
    if (adminLoginTab) adminLoginTab.style.display = '';
  }
}

function doLogout() {
  if (!confirm('确定要退出登录吗？')) return;
  fetch('/api/logout', { method: 'POST' }).then(function() {
    IS_LOGGED_IN = false;
    updateAdminUI();
    alert('已退出登录');
  });
}

// ===== 数据加载 =====
function loadLevelData(level) {
  return fetch('/api/' + level + '/files').then(function(r) { return r.json(); }).then(function(d) {
    return d.files || [];
  }).catch(function() { return []; });
}

// ===== 筛选标签交互 =====
document.querySelectorAll('.filters').forEach(function(filters) {
  filters.querySelectorAll('.tag').forEach(function(tag) {
    tag.addEventListener('click', function() {
      var row = this.parentElement;
      row.querySelectorAll('.tag').forEach(function(t) { t.classList.remove('active'); });
      this.classList.add('active');
      applyFilters();
    });
  });
});

function applyFilters() {
  var searchInput = document.getElementById('search-input');
  applySearch(searchInput ? searchInput.value : '');
}

function getSelected(cls) {
  var el = document.querySelector('.' + cls + '.active');
  if (!el) return '';
  var text = el.textContent.trim();
  if (text.indexOf('全部') === 0) return '';
  return text;
}

// ===== 渲染资料列表 =====
function renderDocs(docs, cfg) {
  var grid = document.getElementById('doc-grid');
  var empty = document.getElementById('empty-state');
  if (!grid) return;
  if (docs.length === 0) {
    grid.innerHTML = '';
    if (empty) empty.style.display = 'block';
    return;
  }
  if (empty) empty.style.display = 'none';
  grid.innerHTML = docs.map(function(d) {
    var isUploaded = d.uploaded === true;
    var isImg = d.is_image === true;
    var thumb;
    if (isImg && d.download_url) {
      thumb = '<img src="' + d.download_url + '" alt="' + d.title + '" loading="lazy" onclick="event.stopPropagation();previewImage(this.src)">';
    } else {
      thumb = d.thumb || (isUploaded ? (d.file_icon || cfg.icon) : cfg.icon);
    }
    var sizeStr = d.size ? '<div class="doc-size">' + d.size + '</div>' : '';
    var delBtn = isUploaded ? '<button class="doc-delete" onclick="event.stopPropagation();deleteDoc(\\'' + d.level + '\\',\\'' + d.stored_name + '\\',this)" title="删除">\\u00d7</button>' : '';
    return '<div class="doc-card" onclick="openDoc(\\'' + (d.stored_name || '') + '\\',\\'' + d.level + '\\',\\'' + (isImg ? '1' : '0') + '\\',\\'' + (d.download_url || '') + '\\')">' +
      '<div class="doc-thumb">' + thumb + '</div>' +
      '<div class="doc-info">' +
        '<div class="doc-title">' + d.title + '</div>' +
        '<div class="doc-meta">' +
          '<span>' + d.grade + '</span>' +
          '<span>' + d.vol + '</span>' +
          '<span>' + d.ver + '</span>' +
        '</div>' +
        sizeStr +
      '</div>' +
      delBtn +
    '</div>';
  }).join('');
}

// ===== 搜索 =====
var searchTimer = null;
document.getElementById('search-input')?.addEventListener('input', function() {
  clearTimeout(searchTimer);
  var self = this;
  searchTimer = setTimeout(function() { applySearch(self.value); }, 300);
});

var currentLevel = '';
var allDocs = [];

function applySearch(keyword) {
  var activeTab = document.querySelector('.level-tab.active');
  if (!activeTab) return;
  var level = activeTab.dataset.level;
  var cfg = LEVELS_CONFIG[level];
  var grade = getSelected('tag-grade');
  var vol = getSelected('tag-vol');
  var filtered = allDocs.filter(function(s) {
    var matchFilters = (!grade || s.grade === grade) &&
                        (!vol || s.vol === vol);
    var matchSearch = !keyword || s.title.toLowerCase().indexOf(keyword.toLowerCase()) >= 0;
    return matchFilters && matchSearch;
  });
  var countEl = document.getElementById('doc-count');
  if (countEl) countEl.textContent = '共 ' + filtered.length + ' 份资料';
  renderDocs(filtered, cfg);
  var header = document.getElementById('content-header');
  if (header) {
    var gText = grade || '全部' + cfg.short;
    var vText = vol || '全部册次';
    header.textContent = '当前筛选：' + gText + ' · ' + vText + (keyword ? ' · 搜索"' + keyword + '"' : '');
  }
}

// ===== 打开资料 =====
function openDoc(storedName, level, isImg, downloadUrl) {
  if (!storedName) {
    alert('暂无文件');
    return;
  }
  if (isImg === '1') {
    // 图片：弹出大图预览
    previewImage(downloadUrl || '/api/' + level + '/download/' + encodeURIComponent(storedName));
  } else {
    // 非图片：直接下载
    window.open(downloadUrl || '/api/' + level + '/download/' + encodeURIComponent(storedName), '_blank');
  }
}

// ===== 图片预览弹窗 =====
function previewImage(src) {
  var overlay = document.getElementById('img-preview-modal');
  if (!overlay) return;
  var img = document.getElementById('img-preview-full');
  img.src = src;
  overlay.classList.add('show');
}
function closeImgPreview() {
  var overlay = document.getElementById('img-preview-modal');
  if (overlay) overlay.classList.remove('show');
  var img = document.getElementById('img-preview-full');
  if (img) img.src = '';
}

// ===== 删除资料 =====
function deleteDoc(level, storedName, btn) {
  if (!IS_LOGGED_IN) {
    alert('请先登录管理员账号后再删除资料');
    return;
  }
  if (!confirm('确定要删除这份资料吗？删除后不可恢复。')) return;
  fetch('/api/' + level + '/delete/' + encodeURIComponent(storedName), { method: 'DELETE' })
    .then(function(r) {
      if (r.status === 401) { window.location.href = '/login'; return null; }
      return r.json();
    })
    .then(function(d) {
      if (!d) return;
      if (d.ok) {
        btn.closest('.doc-card').style.transition = 'opacity 0.3s, transform 0.3s';
        btn.closest('.doc-card').style.opacity = '0';
        btn.closest('.doc-card').style.transform = 'scale(0.8)';
        setTimeout(function() {
          loadAndRender();
        }, 300);
      } else {
        alert('删除失败：' + (d.msg || '未知错误'));
      }
    })
    .catch(function() { alert('网络错误，删除失败'); });
}

// ===== 加载并渲染 =====
function loadAndRender() {
  var activeTab = document.querySelector('.level-tab.active');
  if (!activeTab) return;
  var level = activeTab.dataset.level;
  currentLevel = level;
  // 只加载上传的数据（无模拟数据）
  loadLevelData(level).then(function(uploaded) {
    allDocs = uploaded.map(function(s) {
      return Object.assign({ uploaded: true }, s, { level: level });
    });
    applySearch(document.getElementById('search-input') ? document.getElementById('search-input').value : '');
  });
}

// ===== 上传面板展开/收起 =====
function toggleUploadPanel() {
  var body = document.getElementById('upload-panel-body');
  var btn = document.getElementById('upload-toggle-btn');
  if (body.style.display === 'none') {
    body.style.display = '';
    btn.textContent = '收起 ▲';
  } else {
    body.style.display = 'none';
    btn.textContent = '展开 ▼';
  }
}

// ===== 上传表单初始化 =====
function initUploadForm() {
  var activeTab = document.querySelector('.level-tab.active');
  if (!activeTab) return;
  var level = activeTab.dataset.level;
  var cfg = LEVELS_CONFIG[level];
  var gradeSel = document.getElementById('upload-grade');
  var volSel = document.getElementById('upload-vol');
  if (gradeSel && gradeSel.options.length === 0) {
    cfg.grades.forEach(function(g) {
      var opt = document.createElement('option');
      opt.value = g; opt.textContent = g;
      gradeSel.appendChild(opt);
    });
  }
  if (volSel && volSel.options.length === 0) {
    cfg.volumes.forEach(function(v) {
      var opt = document.createElement('option');
      opt.value = v; opt.textContent = v;
      volSel.appendChild(opt);
    });
  }
}

// 拖拽上传
var uploadZone = document.getElementById('upload-zone');
if (uploadZone) {
  uploadZone.addEventListener('dragover', function(e) {
    e.preventDefault();
    this.classList.add('dragover');
  });
  uploadZone.addEventListener('dragleave', function(e) {
    this.classList.remove('dragover');
  });
  uploadZone.addEventListener('drop', function(e) {
    e.preventDefault();
    this.classList.remove('dragover');
    var files = e.dataTransfer.files;
    if (files.length > 0) {
      document.getElementById('upload-file').files = files;
      autoFillTitle(files[0].name);
    }
  });
}

// 选择文件后自动填充标题
document.getElementById('upload-file').addEventListener('change', function() {
  if (this.files.length > 0) {
    autoFillTitle(this.files[0].name);
  }
});

function autoFillTitle(filename) {
  var name = filename.replace(/\\.[^.]+$/, '');
  document.getElementById('upload-title').value = name;
}

// 提交上传
document.getElementById('upload-form').addEventListener('submit', function(e) {
  e.preventDefault();
  if (!IS_LOGGED_IN) {
    alert('请先登录管理员账号后再上传资料');
    window.location.href = '/login';
    return;
  }
  var fileInput = document.getElementById('upload-file');
  if (!fileInput.files.length) {
    alert('请选择要上传的文件');
    return;
  }
  var formData = new FormData();
  formData.append('file', fileInput.files[0]);
  formData.append('title', document.getElementById('upload-title').value || fileInput.files[0].name);
  formData.append('grade', document.getElementById('upload-grade').value);
  formData.append('vol', document.getElementById('upload-vol').value);
  formData.append('ver', document.getElementById('upload-ver').value);

  var activeTab = document.querySelector('.level-tab.active');
  var level = activeTab ? activeTab.dataset.level : 'primary';

  var progressEl = document.getElementById('upload-progress');
  var progressFill = document.getElementById('progress-fill');
  var progressText = document.getElementById('progress-text');
  progressEl.classList.add('show');
  progressFill.style.width = '0%';
  progressText.textContent = '上传中...';

  var xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/' + level + '/upload');
  xhr.upload.onprogress = function(e) {
    if (e.lengthComputable) {
      var pct = Math.round(e.loaded / e.total * 100);
      progressFill.style.width = pct + '%';
      progressText.textContent = pct + '%';
    }
  };
  xhr.onload = function() {
    if (xhr.status === 200) {
      var resp = JSON.parse(xhr.responseText);
        if (resp.ok) {
        progressText.textContent = '上传成功！';
        progressFill.style.width = '100%';
        setTimeout(function() {
          document.getElementById('upload-file').value = '';
          document.getElementById('upload-title').value = '';
          loadAndRender();
        }, 800);
      } else {
        progressText.textContent = '上传失败：' + (resp.msg || '');
      }
    } else if (xhr.status === 401) {
      progressText.textContent = '请先登录管理员账号';
      setTimeout(function() { window.location.href = '/login'; }, 1000);
    } else {
      progressText.textContent = '上传失败：服务器错误';
    }
  };
  xhr.onerror = function() {
    progressText.textContent = '网络错误，上传失败';
  };
  xhr.send(formData);
});

// ===== 批量导入文件夹 =====
function showBatchModal() {
  if (!IS_LOGGED_IN) {
    alert('请先登录管理员账号后再批量导入');
    window.location.href = '/login';
    return;
  }
  document.getElementById('batch-modal').classList.add('show');
  resetBatchForm();
}

function hideBatchModal() {
  document.getElementById('batch-modal').classList.remove('show');
}

function resetBatchForm() {
  document.getElementById('batch-folder').value = '';
  document.getElementById('batch-list').innerHTML = '';
  document.getElementById('batch-progress').classList.remove('show');
  // 清空之前的结果
  var results = document.getElementById('batch-results');
  if (results) results.innerHTML = '';
}

document.getElementById('batch-folder').addEventListener('change', function() {
  var files = this.files;
  if (files.length > 0) {
    var listEl = document.getElementById('batch-list');
    listEl.innerHTML = '';
    for (var i = 0; i < Math.min(files.length, 50); i++) {
      var item = document.createElement('div');
      item.className = 'upload-item';
      item.innerHTML = '<span class="ui-name">' + files[i].name + '</span>';
      listEl.appendChild(item);
    }
    if (files.length > 50) {
      var more = document.createElement('div');
      more.className = 'upload-item';
      more.innerHTML = '<span class="ui-name">... 还有 ' + (files.length - 50) + ' 个文件</span>';
      listEl.appendChild(more);
    }
  }
});

document.getElementById('batch-form').addEventListener('submit', function(e) {
  e.preventDefault();
  var folderInput = document.getElementById('batch-folder');
  if (!folderInput.files.length) {
    alert('请选择要导入的文件夹');
    return;
  }
  var activeTab = document.querySelector('.level-tab.active');
  var level = activeTab ? activeTab.dataset.level : 'primary';
  var cfg = LEVELS_CONFIG[level];

  var formData = new FormData();
  for (var i = 0; i < folderInput.files.length; i++) {
    formData.append('files', folderInput.files[i]);
  }
  formData.append('grade', document.getElementById('batch-grade').value || cfg.grades[0]);
  formData.append('vol', document.getElementById('batch-vol').value || cfg.volumes[0]);
  formData.append('ver', document.getElementById('batch-ver').value || cfg.versions[0]);

  var progressEl = document.getElementById('batch-progress');
  var progressFill = document.getElementById('batch-progress-fill');
  var progressText = document.getElementById('batch-progress-text');
  progressEl.classList.add('show');
  progressFill.style.width = '0%';
  progressText.textContent = '准备上传...';

  var xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/' + level + '/batch-upload');
  xhr.upload.onprogress = function(e) {
    if (e.lengthComputable) {
      var pct = Math.round(e.loaded / e.total * 100);
      progressFill.style.width = pct + '%';
      progressText.textContent = pct + '%';
    }
  };
  xhr.onload = function() {
    if (xhr.status === 200) {
      var resp = JSON.parse(xhr.responseText);
      progressText.textContent = '完成！成功 ' + resp.ok_count + ' 个，失败 ' + resp.err_count + ' 个';
      progressFill.style.width = '100%';
      // 显示详细结果
      var resultsEl = document.getElementById('batch-results');
      if (resultsEl && resp.results) {
        resultsEl.innerHTML = resp.results.map(function(r) {
          var status = r.ok ? '<span class="ui-status ok">成功</span>' : '<span class="ui-status err">失败</span>';
          return '<div class="upload-item"><span class="ui-name">' + r.name + '</span>' + status + '</div>';
        }).join('');
      }
      setTimeout(function() {
        hideBatchModal();
        loadAndRender();
      }, 1500);
    } else if (xhr.status === 401) {
      progressText.textContent = '请先登录管理员账号';
      setTimeout(function() { window.location.href = '/login'; }, 1000);
    } else {
      progressText.textContent = '上传失败：服务器错误';
    }
  };
  xhr.onerror = function() {
    progressText.textContent = '网络错误，上传失败';
  };
  xhr.send(formData);
});

// ===== 统计弹窗 =====
document.querySelectorAll('.btn-stat').forEach(function(btn) {
  btn.addEventListener('click', function() {
    var overlay = document.getElementById('stat-modal');
    if (overlay) overlay.classList.add('show');
    var level = document.querySelector('.level-tab.active').dataset.level;
    var cfg = LEVELS_CONFIG[level];
    document.getElementById('stat-grades').textContent = cfg.grades.length;
    document.getElementById('stat-vols').textContent = cfg.volumes.length;
    document.getElementById('stat-vers').textContent = cfg.versions.length;
    document.getElementById('stat-total').textContent = allDocs.length;
    var uploadedCount = allDocs.filter(function(d) { return d.uploaded; }).length;
    document.getElementById('stat-uploaded').textContent = uploadedCount;
    var totalSize = allDocs.reduce(function(sum, d) {
      return sum + (d.file_size || 0);
    }, 0);
    document.getElementById('stat-size').textContent = (totalSize / 1024 / 1024).toFixed(1) + ' MB';
  });
});
document.getElementById('stat-close')?.addEventListener('click', function() {
  document.getElementById('stat-modal').classList.remove('show');
});
document.getElementById('stat-modal')?.addEventListener('click', function(e) {
  if (e.target === this) this.classList.remove('show');
});

// ===== 弹窗背景点击关闭 =====
document.getElementById('batch-modal')?.addEventListener('click', function(e) {
  if (e.target === this) hideBatchModal();
});

// ===== Logo 视频弹窗（首页专用）=====
function openLogoVideo() {
  var overlay = document.getElementById('logo-video-modal');
  if (overlay) overlay.classList.add('show');
  var video = document.getElementById('logo-video-full');
  if (video) { video.play(); }
}
function closeLogoVideo() {
  var overlay = document.getElementById('logo-video-modal');
  if (overlay) overlay.classList.remove('show');
  var video = document.getElementById('logo-video-full');
  if (video) { video.pause(); }
}

// ===== 初始化 =====
checkLoginStatus();
initUploadForm();
loadAndRender();

// ESC 关闭图片预览
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') closeImgPreview();
});
"""

# ============ 模拟数据（已清除）============
SAMPLE_DATA = {}


def build_filters_html(level_key: str) -> str:
    """构建筛选标签区 HTML"""
    cfg = LEVELS[level_key]

    def tag_row(label: str, items: list[str], active_text: str, cls: str) -> str:
        tags = f'<span class="tag {cls} active" data-filter="{cls}">{active_text}</span>'
        for item in items:
            tags += f'<span class="tag {cls}" data-filter="{cls}">{item}</span>'
        return f'<div class="filter-row"><span class="filter-label">{label}</span>{tags}</div>'

    rows = ''
    rows += tag_row('年级', cfg['grades'], f"全部{cfg['short']}", 'tag-grade')
    rows += tag_row('册次', cfg['volumes'], '全部册次', 'tag-vol')
    return rows


def build_upload_modal(level_key: str) -> str:
    """构建上传表单 HTML（内联在页面上，非弹窗）"""
    cfg = LEVELS[level_key]
    grade_options = ''.join(f'<option value="{g}">{g}</option>' for g in cfg['grades'])
    vol_options = ''.join(f'<option value="{v}">{v}</option>' for v in cfg['volumes'])

    return f"""
    <!-- 上传表单（内联） -->
    <div class="upload-panel" id="upload-panel">
        <div class="upload-panel-header">
            <h3>📤 上传资料</h3>
            <button class="upload-toggle-btn" onclick="toggleUploadPanel()" id="upload-toggle-btn">收起 ▲</button>
        </div>
        <div class="upload-panel-body" id="upload-panel-body">
            <form id="upload-form">
                <div class="form-row">
                    <div class="form-group">
                        <label class="form-label">年级</label>
                        <select class="form-select" id="upload-grade">{grade_options}</select>
                    </div>
                    <div class="form-group">
                        <label class="form-label">册次</label>
                        <select class="form-select" id="upload-vol">{vol_options}</select>
                    </div>
                    <div class="form-group">
                        <label class="form-label">教材版本</label>
                        <input type="text" class="form-input" id="upload-ver" placeholder="自定义输入，如：人教版" list="ver-suggestions">
                        <datalist id="ver-suggestions">{''.join(f'<option value="{v}">' for v in cfg['versions'])}</datalist>
                    </div>
                </div>
                <div class="form-group">
                    <label class="form-label">选择文件</label>
                    <div class="upload-zone" id="upload-zone" onclick="document.getElementById('upload-file').click()">
                        <div class="uz-icon">📁</div>
                        <div class="uz-text">点击选择文件或拖拽文件到此处</div>
                        <div class="uz-hint">支持 PDF、Word、图片、视频等格式</div>
                    </div>
                    <input type="file" id="upload-file" style="display:none" accept="*/*">
                </div>
                <div class="form-group">
                    <label class="form-label">资料标题</label>
                    <input type="text" class="form-input" id="upload-title" placeholder="自动填充文件名，可手动修改">
                </div>
                <div class="upload-progress" id="upload-progress">
                    <div class="progress-bar"><div class="progress-fill" id="progress-fill" style="width:0%"></div></div>
                    <div class="progress-text" id="progress-text">上传中...</div>
                </div>
                <div class="upload-submit-row">
                    <button type="submit" class="upload-submit-btn">确认上传</button>
                </div>
            </form>
        </div>
    </div>
    """


def build_batch_modal(level_key: str) -> str:
    """构建批量导入弹窗 HTML"""
    cfg = LEVELS[level_key]
    grade_options = '<option value="">自动识别</option>' + ''.join(f'<option value="{g}">{g}</option>' for g in cfg['grades'])
    vol_options = '<option value="">自动识别</option>' + ''.join(f'<option value="{v}">{v}</option>' for v in cfg['volumes'])
    ver_suggestions = ''.join(f'<option value="{v}">' for v in cfg['versions'])

    return f"""
    <!-- 批量导入弹窗 -->
    <div class="modal-overlay" id="batch-modal">
        <div class="modal" style="max-width:580px">
            <h3>📥 批量导入文件夹</h3>
            <form id="batch-form">
                <div class="form-group">
                    <label class="form-label">选择文件夹</label>
                    <div class="upload-zone" onclick="document.getElementById('batch-folder').click()">
                        <div class="uz-icon">📂</div>
                        <div class="uz-text">点击选择整个文件夹</div>
                        <div class="uz-hint">将导入文件夹内所有文件，文件名可自动识别年级/册次</div>
                    </div>
                    <input type="file" id="batch-folder" style="display:none" webkitdirectory directory multiple accept="*/*">
                </div>
                <div class="upload-list" id="batch-list"></div>
                <div class="form-row">
                    <div class="form-group">
                        <label class="form-label">默认年级</label>
                        <select class="form-select" id="batch-grade">{grade_options}</select>
                    </div>
                    <div class="form-group">
                        <label class="form-label">默认册次</label>
                        <select class="form-select" id="batch-vol">{vol_options}</select>
                    </div>
                </div>
                <div class="form-group">
                    <label class="form-label">默认教材版本</label>
                    <input type="text" class="form-input" id="batch-ver" placeholder="自定义输入" list="batch-ver-suggestions">
                    <datalist id="batch-ver-suggestions">{ver_suggestions}</datalist>
                </div>
                <div class="upload-progress" id="batch-progress">
                    <div class="progress-bar"><div class="progress-fill" id="batch-progress-fill" style="width:0%"></div></div>
                    <div class="progress-text" id="batch-progress-text">准备上传...</div>
                </div>
                <div id="batch-results"></div>
                <div class="modal-close">
                    <button type="button" class="modal-cancel" onclick="hideBatchModal()">取消</button>
                    <button type="submit" class="modal-close-btn">开始导入</button>
                </div>
            </form>
        </div>
    </div>
    """


def build_level_page(level_key: str) -> str:
    """构建单个学部页面"""
    cfg = LEVELS[level_key]
    filters_html = build_filters_html(level_key)
    upload_modal = build_upload_modal(level_key)
    batch_modal = build_batch_modal(level_key)

    # 构建导航标签
    tabs = ''
    for key, v in LEVELS.items():
        active = 'active' if key == level_key else ''
        tabs += f'<a class="level-tab {active}" data-level="{key}" href="/{key}">{v["icon"]} {v["short"]}</a>'

    body = f"""
    <!-- 顶部导航 -->
    <nav class="topnav">
        <div class="topnav-inner">
            <a class="brand" href="/">
                <div class="logo-wrap">
                    <video class="logo-video" autoplay loop muted playsinline preload="auto" disablepictureinpicture
                           onerror="this.style.display='none';this.nextElementSibling.style.display='block'">
                        <source src="/static/logo.mp4" type="video/mp4">
                    </video>
                    <svg class="logo-svg logo-fallback" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
                      <rect x="8" y="28" width="32" height="14" rx="3" fill="#3b82f6" opacity="0.85"/>
                      <rect x="10" y="18" width="30" height="14" rx="3" fill="#ec4899" opacity="0.9"/>
                      <rect x="12" y="8" width="28" height="14" rx="3" fill="#22c55e"/>
                      <line x1="16" y1="13" x2="36" y2="13" stroke="white" stroke-width="1.5" stroke-linecap="round" opacity="0.7"/>
                      <line x1="16" y1="17" x2="30" y2="17" stroke="white" stroke-width="1.5" stroke-linecap="round" opacity="0.5"/>
                    </svg>
                </div>
                <span class="brand-company">| {COMPANY}</span>
            </a>
            <div class="level-tabs">{tabs}</div>
            <div class="admin-logged" id="admin-logged">
                <span style="font-size:0.78rem;color:#558b2f;font-weight:600">✓ 管理员</span>
                <button class="btn-logout" onclick="doLogout()">退出</button>
            </div>
            <a href="/login" class="level-tab" id="admin-login-tab" style="border:1px solid #d7ccc8">登录</a>
        </div>
    </nav>

    <!-- 学部页面顶栏 -->
    <div class="page-bar">
        <div class="page-title"><span class="ico">{cfg['icon']}</span>{cfg['name']}</div>
        <span class="page-count" id="doc-count">共 0 份资料</span>
    </div>

    <!-- 上传面板（内联，方便上传） -->
    {upload_modal}

    <!-- 操作区 -->
    <div class="toolbar">
        <input type="text" class="search-box" placeholder="搜索资料标题..." id="search-input">
        <button class="btn-ghost" onclick="showBatchModal()">批量导入文件夹</button>
        <button class="btn-stat">统计</button>
    </div>

    <!-- 筛选标签区 -->
    <div class="filters">
        {filters_html}
    </div>

    <!-- 内容展示区 -->
    <div class="content">
        <div class="content-header" id="content-header">当前筛选：全部 {cfg['short']} · 全部册次</div>
        <div class="doc-grid" id="doc-grid">
            <div class="empty-state" id="empty-state" style="display:block">
                <span class="emoji">📂</span>
                <p>暂无资料，请上传</p>
            </div>
        </div>
    </div>

    <!-- 批量导入弹窗 -->
    {batch_modal}

    <!-- 图片大图预览弹窗 -->
    <div class="modal-overlay img-preview-overlay" id="img-preview-modal" onclick="closeImgPreview()">
        <div class="img-preview-wrap" onclick="event.stopPropagation()">
            <button class="img-preview-close" onclick="closeImgPreview()">✕</button>
            <img id="img-preview-full" src="" alt="预览">
        </div>
    </div>

    <!-- 统计弹窗 -->
    <div class="modal-overlay" id="stat-modal">
        <div class="modal">
            <h3>📊 {cfg['name']} - 数据统计</h3>
            <div class="stat-grid">
                <div class="stat-item"><div class="stat-num">{len(cfg["grades"])}</div><div class="stat-label">年级覆盖</div></div>
                <div class="stat-item"><div class="stat-num">{len(cfg["volumes"])}</div><div class="stat-label">册次</div></div>
                <div class="stat-item"><div class="stat-num">{len(cfg["versions"])}</div><div class="stat-label">教材版本</div></div>
                <div class="stat-item"><div class="stat-num" id="stat-total">0</div><div class="stat-label">资料总数</div></div>
                <div class="stat-item"><div class="stat-num" id="stat-uploaded">0</div><div class="stat-label">已上传文件</div></div>
                <div class="stat-item"><div class="stat-num" id="stat-size">0 MB</div><div class="stat-label">存储占用</div></div>
            </div>
            <div class="modal-close"><button id="stat-close">关闭</button></div>
        </div>
    </div>

    <!-- 页脚 -->
    <footer class="footer">
        <p>© 2026 {COMPANY} 版权所有 · 学习资料图集与文档库平台</p>
    </footer>
    """

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{cfg['name']} - {COMPANY}</title>
    <style>{BASE_CSS}</style>
</head>
<body>
    {body}
    <script>
        var LEVELS_CONFIG = {json.dumps({k: {**v, 'samples': SAMPLE_DATA.get(k, [])} for k, v in LEVELS.items()}, ensure_ascii=False)};
    </script>
    <script>{PAGE_JS}</script>
</body>
</html>"""


def build_home_page() -> str:
    """构建首页 - 三学部入口 + 后台管理概览"""
    cards = ''
    for key, cfg in LEVELS.items():
        meta = load_metadata(key)
        count = len(meta)
        total_size = sum(m.get('file_size', 0) for m in meta)
        cards += f"""
        <a class="level-card" href="/{key}">
            <div class="level-card-banner" style="background:linear-gradient(135deg,{cfg_colors[key]['from']},{cfg_colors[key]['to']})">
                <span class="level-card-icon-lg">{cfg['icon']}</span>
            </div>
            <div class="level-card-body">
                <div class="level-card-name">{cfg['name']}</div>
                <div class="level-card-desc">覆盖 {len(cfg['grades'])} 个年级 · {len(cfg['volumes'])} 册次 · {len(cfg['versions'])} 个教材版本</div>
                <div class="level-card-stats">
                    <div class="lc-stat"><span class="lc-num">{count}</span><span class="lc-label">资料</span></div>
                    <div class="lc-stat"><span class="lc-num">{file_size_str(total_size)}</span><span class="lc-label">存储</span></div>
                </div>
                <div class="level-card-btn">进入图库 →</div>
            </div>
        </a>"""

    # 后台管理概览卡片
    admin_cards = ''
    for key, cfg in LEVELS.items():
        meta = load_metadata(key)
        uploaded = len(meta)
        total_size = sum(m.get('file_size', 0) for m in meta)
        admin_cards += f"""
        <div class="admin-card">
            <div class="admin-card-title">{cfg['icon']} {cfg['name']}</div>
            <div class="admin-card-row"><span class="label">已上传文件</span><span class="value">{uploaded}</span></div>
            <div class="admin-card-row"><span class="label">存储占用</span><span class="value">{file_size_str(total_size)}</span></div>
            <button class="admin-btn" onclick="window.location.href='/{key}'">进入管理 →</button>
        </div>"""

    total_all = sum(len(load_metadata(k)) for k in LEVELS)
    total_size_all = sum(sum(m.get('file_size', 0) for m in load_metadata(k)) for k in LEVELS)

    body = f"""
    <nav class="topnav">
        <div class="topnav-inner">
            <a class="brand" href="/">
                <div class="logo-wrap">
                    <video class="logo-video" autoplay loop muted playsinline preload="auto" disablepictureinpicture
                           onerror="this.style.display='none';this.nextElementSibling.style.display='block'">
                        <source src="/static/logo.mp4" type="video/mp4">
                    </video>
                    <svg class="logo-svg logo-fallback" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
                      <rect x="8" y="28" width="32" height="14" rx="3" fill="#3b82f6" opacity="0.85"/>
                      <rect x="10" y="18" width="30" height="14" rx="3" fill="#ec4899" opacity="0.9"/>
                      <rect x="12" y="8" width="28" height="14" rx="3" fill="#22c55e"/>
                      <line x1="16" y1="13" x2="36" y2="13" stroke="white" stroke-width="1.5" stroke-linecap="round" opacity="0.7"/>
                      <line x1="16" y1="17" x2="30" y2="17" stroke="white" stroke-width="1.5" stroke-linecap="round" opacity="0.5"/>
                    </svg>
                </div>
                <span class="brand-company">| {COMPANY}</span>
            </a>
            <div class="level-tabs">
                <a href="/login" class="level-tab" id="admin-tab" style="border:1px solid #d7ccc8">管理员登录</a>
            </div>
        </div>
    </nav>

    <section class="home-hero">
        <div class="hero-logo-wrap" onclick="openLogoVideo()">
            <video class="hero-logo-video" autoplay loop muted playsinline preload="auto" disablepictureinpicture>
                <source src="/static/logo.mp4" type="video/mp4">
            </video>
            <div class="hero-play-badge">▶ 点击播放</div>
        </div>
        <div class="hero-inner">
            <p class="hero-tagline">覆盖小学 · 中学 · 高中全学段教材资料图集与教学文档管理平台</p>
            <div class="hero-btns">
                <a href="/primary" class="hero-btn primary">小学图库 →</a>
                <a href="/middle" class="hero-btn secondary">中学图库 →</a>
                <a href="/high" class="hero-btn tertiary">高中图库 →</a>
            </div>
        </div>
    </section>

    <section class="home-cards">
        <h2 class="section-title">学段图库</h2>
        <div class="cards-grid">
            {cards}
        </div>
    </section>

    <!-- 后台管理概览 -->
    <section class="admin-section">
        <h2 class="section-title">⚙️ 后台管理概览</h2>
        <div class="admin-grid">
            {admin_cards}
            <div class="admin-card admin-card-global" style="background:linear-gradient(135deg,#5d4037,#3e2723);color:#f5f0e8">
                <div class="admin-card-title" style="color:#f5f0e8">📊 全局统计</div>
                <div class="admin-card-row" style="border-color:rgba(245,240,232,0.15)"><span class="label" style="color:rgba(245,240,232,0.7)">资料总数</span><span class="value" style="color:#f5f0e8">{total_all}</span></div>
                <div class="admin-card-row" style="border-color:rgba(245,240,232,0.15)"><span class="label" style="color:rgba(245,240,232,0.7)">已上传文件</span><span class="value" style="color:#f5f0e8">{total_all}</span></div>
                <div class="admin-card-row" style="border-color:rgba(245,240,232,0.15)"><span class="label" style="color:rgba(245,240,232,0.7)">存储占用</span><span class="value" style="color:#f5f0e8">{file_size_str(total_size_all)}</span></div>
                <div class="admin-card-row" style="border-color:rgba(245,240,232,0.15)"><span class="label" style="color:rgba(245,240,232,0.7)">学部数量</span><span class="value" style="color:#f5f0e8">3</span></div>
            </div>
        </div>
    </section>

    <!-- Logo 视频全屏播放弹窗 -->
    <div class="modal-overlay" id="logo-video-modal" onclick="closeLogoVideo()">
        <div class="logo-video-player" onclick="event.stopPropagation()">
            <div class="logo-player-toolbar">
                <button class="logo-mute-btn" id="logo-mute-btn" onclick="toggleLogoMute()" title="声音开关">🔊</button>
                <button class="logo-close-btn" onclick="closeLogoVideo()">✕</button>
            </div>
            <video id="logo-video-full" autoplay loop muted playsinline>
                <source src="/static/logo.mp4" type="video/mp4">
            </video>
        </div>
    </div>

    <footer class="footer">
        <p>© 2026 {COMPANY} 版权所有 · 学习资料图集与文档库平台</p>
    </footer>
    """

    home_css = BASE_CSS + """
    /* ===== 首页专属样式 ===== */
    .logo-wrap{position:relative;cursor:pointer;flex:0 0 auto}
    .logo-play-hint{position:absolute;bottom:-2px;right:-2px;width:14px;height:14px;background:#8d6e63;color:#fff;border-radius:50%;font-size:0.5rem;display:flex;align-items:center;justify-content:center;opacity:0;transition:opacity 0.2s}
    .logo-wrap:hover .logo-play-hint{opacity:1}
    .hero-logo-wrap{position:relative;cursor:pointer;display:inline-block;margin-bottom:20px}
    .hero-play-badge{position:absolute;bottom:8px;right:8px;background:rgba(141,110,99,0.85);color:#fff;padding:4px 12px;border-radius:999px;font-size:0.72rem;opacity:0;transition:opacity 0.3s;pointer-events:none}
    .hero-logo-wrap:hover .hero-play-badge{opacity:1}
    .home-hero{background:linear-gradient(135deg,#3e2723 0%,#5d4037 40%,#4e342e 100%);color:#f5f0e8;padding:60px 20px 50px;text-align:center}
    .hero-logo-video{height:120px;width:auto;border-radius:12px;filter:drop-shadow(0 8px 24px rgba(0,0,0,0.3))}
    .hero-inner{max-width:700px;margin:0 auto}
    .hero-tagline{font-size:1.1rem;opacity:0.85;margin-bottom:28px}
    .hero-btns{display:flex;gap:16px;justify-content:center;flex-wrap:wrap}
    .hero-btn{padding:12px 28px;border-radius:10px;font-size:0.95rem;font-weight:600;transition:transform 0.2s,box-shadow 0.2s}
    .hero-btn:hover{transform:translateY(-2px);box-shadow:0 8px 24px rgba(0,0,0,0.2)}
    .hero-btn.primary{background:#c62828;color:#fff}
    .hero-btn.secondary{background:#8d6e63;color:#fff}
    .hero-btn.tertiary{background:#558b2f;color:#fff}
    .section-title{font-size:1.5rem;font-weight:700;color:#4e342e;margin-bottom:24px;text-align:center}
    .home-cards{max-width:1100px;margin:0 auto;padding:50px 20px 20px}
    .cards-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:24px}
    .level-card{background:#fffdf8;border-radius:16px;overflow:hidden;box-shadow:0 2px 12px rgba(62,39,35,0.08);transition:box-shadow 0.2s,transform 0.2s;display:block;border:1px solid #f0e6d6}
    .level-card:hover{box-shadow:0 8px 30px rgba(62,39,35,0.12);transform:translateY(-4px)}
    .level-card-banner{height:80px;display:flex;align-items:center;justify-content:center}
    .level-card-icon-lg{font-size:2.5rem;filter:drop-shadow(0 2px 6px rgba(0,0,0,0.15))}
    .level-card-body{padding:24px 28px 28px;text-align:left}
    .level-card-name{font-size:1.2rem;font-weight:700;color:#4e342e;margin-bottom:6px}
    .level-card-desc{font-size:0.8rem;color:#6d4c41;margin-bottom:16px;line-height:1.5}
    .level-card-stats{display:flex;gap:16px;margin-bottom:18px;padding:12px 0;border-top:1px solid #efebe9;border-bottom:1px solid #efebe9}
    .lc-stat{display:flex;flex-direction:column;align-items:center}
    .lc-num{font-size:1.1rem;font-weight:700;color:#8d6e63}
    .lc-label{font-size:0.68rem;color:#a1887f;margin-top:2px}
    .level-card-btn{display:block;text-align:center;background:#8d6e63;color:#fff;padding:9px 24px;border-radius:8px;font-size:0.85rem;font-weight:600;transition:background 0.2s}
    .level-card:hover .level-card-btn{background:#6d4c41}
    .admin-section{max-width:1100px;margin:0 auto;padding:40px 20px 20px}
    .admin-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}
    .admin-card{background:#fffdf8;border-radius:12px;padding:20px;box-shadow:0 1px 4px rgba(62,39,35,0.08);border:1px solid #f0e6d6}
    .admin-card-title{font-size:0.95rem;font-weight:600;color:#4e342e;margin-bottom:12px;display:flex;align-items:center;gap:6px}
    .admin-card-row{display:flex;justify-content:space-between;align-items:center;padding:6px 0;font-size:0.82rem;border-bottom:1px solid #efebe9}
    .admin-card-row:last-child{border-bottom:none}
    .admin-card-row .label{color:#a1887f}
    .admin-card-row .value{font-weight:600;color:#4e342e}
    .admin-btn{display:inline-block;background:#8d6e63;color:#fff;padding:6px 16px;border-radius:8px;font-size:0.78rem;font-weight:600;margin-top:12px;cursor:pointer;border:none;transition:background 0.2s}
    .admin-btn:hover{background:#6d4c41}
    .logo-video-player{position:relative;max-width:90vw;max-height:85vh}
    .logo-video-player video{max-width:90vw;max-height:85vh;border-radius:12px;box-shadow:0 20px 60px rgba(0,0,0,0.4)}
    .logo-close-btn{position:absolute;top:-40px;right:0;width:36px;height:36px;border-radius:50%;background:rgba(255,255,255,0.9);color:#3e2723;border:none;cursor:pointer;font-size:1.1rem;display:flex;align-items:center;justify-content:center;transition:background 0.2s}
    .logo-close-btn:hover{background:#fff}
    .logo-player-toolbar{position:absolute;top:-40px;right:0;display:flex;gap:10px;align-items:center}
    .logo-mute-btn{width:36px;height:36px;border-radius:50%;background:rgba(255,255,255,0.9);color:#3e2723;border:none;cursor:pointer;font-size:1.1rem;display:flex;align-items:center;justify-content:center;transition:background 0.2s}
    .logo-mute-btn:hover{background:#fff}
    """

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>学习资料图集与文档库 - {COMPANY}</title>
    <style>{home_css}</style>
</head>
<body>
    {body}
    <script>
    fetch('/api/login-status').then(function(r){{return r.json()}}).then(function(d){{
        if(d.logged_in){{
            var tab=document.getElementById('admin-tab');
            if(tab) tab.innerHTML='✓ 管理员 | 退出';
            tab.onclick=function(){{
                fetch('/api/logout',{{method:'POST'}}).then(function(){{
                    window.location.reload();
                }});
            }};
            tab.style.borderColor='#558b2f';
            tab.style.color='#558b2f';
        }}
    }}).catch(function(){{}});
    function openLogoVideo() {{
      var overlay = document.getElementById('logo-video-modal');
      if (overlay) overlay.classList.add('show');
      var video = document.getElementById('logo-video-full');
      if (video) {{
        // 点击播放时开启声音
        video.muted = false;
        var muteBtn = document.getElementById('logo-mute-btn');
        if (muteBtn) muteBtn.textContent = '🔊';
        video.play();
      }}
    }}
    function closeLogoVideo() {{
      var overlay = document.getElementById('logo-video-modal');
      if (overlay) overlay.classList.remove('show');
      var video = document.getElementById('logo-video-full');
      if (video) {{
        video.pause();
        // 关闭后恢复静音，下次打开默认有声
        video.muted = true;
      }}
    }}
    function toggleLogoMute() {{
      var video = document.getElementById('logo-video-full');
      var muteBtn = document.getElementById('logo-mute-btn');
      if (video && muteBtn) {{
        video.muted = !video.muted;
        muteBtn.textContent = video.muted ? '🔇' : '🔊';
      }}
    }}
    document.addEventListener('keydown', function(e) {{
      if (e.key === 'Escape') closeLogoVideo();
      if (e.key === 'm' || e.key === 'M') toggleLogoMute();
    }});
    </script>
</body>
</html>"""


# ============ 登录相关 ============
def login_required(f):
    """登录验证装饰器"""
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('logged_in'):
            return jsonify({'ok': False, 'msg': '请先登录', 'need_login': True}), 401
        return f(*args, **kwargs)
    return decorated_function


def build_login_page() -> str:
    """构建登录页"""
    login_css = BASE_CSS + """
    .login-wrap{min-height:100vh;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#3e2723 0%,#5d4037 50%,#4e342e 100%)}
    .login-card{background:#fffdf8;border-radius:20px;padding:40px 36px;max-width:380px;width:90%;box-shadow:0 20px 60px rgba(62,39,35,0.3);border:1px solid #e0d5c8}
    .login-card h2{text-align:center;font-size:1.4rem;margin-bottom:28px;color:#4e342e}
    .login-logo{text-align:center;margin-bottom:20px}
    .login-logo video{height:60px;width:auto;border-radius:8px}
    .login-form .form-group{margin-bottom:18px}
    .login-form .form-label{font-size:0.82rem;font-weight:600;color:#5d4037;margin-bottom:6px;display:block}
    .login-form .form-input{width:100%;height:42px;border:1px solid #d7ccc8;border-radius:10px;padding:0 14px;font-size:0.9rem;color:#5d4037;outline:none;transition:border-color 0.2s;background:#fff}
    .login-form .form-input:focus{border-color:#8d6e63}
    .login-form .form-input::placeholder{color:#bcaaa4}
    .login-btn{width:100%;height:42px;background:#8d6e63;color:#fff;border:none;border-radius:10px;font-size:0.9rem;font-weight:600;cursor:pointer;transition:background 0.2s;margin-top:8px}
    .login-btn:hover{background:#6d4c41}
    .login-error{color:#c62828;font-size:0.8rem;text-align:center;margin-top:12px;display:none}
    .login-error.show{display:block}
    .login-hint{text-align:center;margin-top:16px;font-size:0.75rem;color:#a1887f}
    """
    body = """
    <div class="login-wrap">
        <div class="login-card">
            <div class="login-logo">
                <video autoplay loop muted playsinline preload="auto" disablepictureinpicture>
                    <source src="/static/logo.mp4" type="video/mp4">
                </video>
            </div>
            <h2>后台管理登录</h2>
            <form class="login-form" id="login-form" onsubmit="return doLogin(event)">
                <div class="form-group">
                    <label class="form-label">账号</label>
                    <input type="text" class="form-input" id="login-user" placeholder="请输入账号" autocomplete="username">
                </div>
                <div class="form-group">
                    <label class="form-label">密码</label>
                    <input type="password" class="form-input" id="login-pass" placeholder="请输入密码" autocomplete="current-password">
                </div>
                <button type="submit" class="login-btn">登 录</button>
                <div class="login-error" id="login-error">账号或密码错误</div>
            </form>
            <div class="login-hint">默认账号: admin · 密码: admin123</div>
            <div style="text-align:center;margin-top:12px"><a href="/" style="font-size:0.8rem;color:#8d6e63">← 返回首页</a></div>
        </div>
    </div>
    <script>
    function doLogin(e) {
        e.preventDefault();
        var user = document.getElementById('login-user').value.trim();
        var pass = document.getElementById('login-pass').value;
        fetch('/api/login', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({user: user, pass: pass})
        }).then(function(r) { return r.json(); }).then(function(d) {
            if (d.ok) {
                window.location.href = '/';
            } else {
                document.getElementById('login-error').classList.add('show');
            }
        }).catch(function() {
            document.getElementById('login-error').textContent = '网络错误，请重试';
            document.getElementById('login-error').classList.add('show');
        });
        return false;
    }
    </script>
    """
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>后台管理登录 - {COMPANY}</title>
    <style>{login_css}</style>
</head>
<body>
    {body}
</body>
</html>"""


# ============ API 路由 ============
@app.route('/api/login', methods=['POST'])
def api_login():
    """登录接口"""
    data = request.get_json(silent=True) or {}
    user = data.get('user', '')
    passwd = data.get('pass', '')
    if user == ADMIN_USER and passwd == ADMIN_PASS:
        session['logged_in'] = True
        session['admin_user'] = user
        return jsonify({'ok': True, 'msg': '登录成功'})
    return jsonify({'ok': False, 'msg': '账号或密码错误'}), 401


@app.route('/api/logout', methods=['POST'])
def api_logout():
    """退出登录"""
    session.clear()
    return jsonify({'ok': True, 'msg': '已退出'})


@app.route('/api/login-status')
def api_login_status():
    """获取登录状态"""
    return jsonify({'logged_in': session.get('logged_in', False), 'user': session.get('admin_user', '')})


@app.route('/api/<level>/files')
def api_list_files(level: str):
    """获取学部已上传文件列表，附带临时签名URL"""
    if level not in LEVELS:
        return jsonify({'error': '未知学部'}), 404
    meta = load_metadata(level)
    # 为每个文件生成临时签名URL
    for item in meta:
        if item.get('stored_name'):
            item['download_url'] = get_signed_url(level, item['stored_name'])
            item['size'] = file_size_str(item.get('file_size', 0))
    # 按上传时间倒序
    meta.sort(key=lambda x: x.get('upload_time', ''), reverse=True)
    return jsonify({'files': meta})


@app.route('/api/<level>/upload', methods=['POST'])
@login_required
def api_upload_file(level: str):
    """单文件上传到S3"""
    if level not in LEVELS:
        return jsonify({'error': '未知学部'}), 404
    if 'file' not in request.files:
        return jsonify({'ok': False, 'msg': '未选择文件'}), 400

    file = request.files['file']
    if not file.filename:
        return jsonify({'ok': False, 'msg': '文件名为空'}), 400

    title = request.form.get('title', '').strip() or Path(file.filename).stem
    grade = request.form.get('grade', '')
    vol = request.form.get('vol', '')
    ver = request.form.get('ver', '')

    # 生成存储文件名
    ext = Path(file.filename).suffix
    stored_name = f"{uuid.uuid4().hex[:12]}{ext}"
    key = s3_key(level, stored_name)

    # 上传文件到S3
    content_type = mimetypes.guess_type(file.filename)[0] or 'application/octet-stream'
    s3.upload_fileobj(
        file,
        S3_BUCKET,
        key,
        ExtraArgs={'ContentType': content_type}
    )

    # 获取文件大小
    head = s3.head_object(Bucket=S3_BUCKET, Key=key)
    file_size = head['ContentLength']

    # 保存元数据
    meta = load_metadata(level)
    record = {
        'stored_name': stored_name,
        'original_name': file.filename,
        'title': title,
        'grade': grade,
        'vol': vol,
        'ver': ver,
        'file_size': file_size,
        'file_icon': get_file_icon(file.filename),
        'is_image': is_image_file(file.filename),
        'upload_time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
    }
    meta.append(record)
    save_metadata(level, meta)

    return jsonify({'ok': True, 'msg': '上传成功', 'record': record})


@app.route('/api/<level>/batch-upload', methods=['POST'])
@login_required
def api_batch_upload(level: str):
    """批量文件夹上传到S3"""
    if level not in LEVELS:
        return jsonify({'error': '未知学部'}), 404

    files = request.files.getlist('files')
    if not files:
        return jsonify({'ok': False, 'msg': '未选择文件'}), 400

    default_grade = request.form.get('grade', '')
    default_vol = request.form.get('vol', '')
    default_ver = request.form.get('ver', '')

    meta = load_metadata(level)
    results = []
    ok_count = 0
    err_count = 0

    for f in files:
        if not f.filename:
            continue
        try:
            ext = Path(f.filename).suffix
            stored_name = f"{uuid.uuid4().hex[:12]}{ext}"
            key = s3_key(level, stored_name)

            # 上传文件到S3
            content_type = mimetypes.guess_type(f.filename)[0] or 'application/octet-stream'
            s3.upload_fileobj(
                f,
                S3_BUCKET,
                key,
                ExtraArgs={'ContentType': content_type}
            )
            head = s3.head_object(Bucket=S3_BUCKET, Key=key)
            file_size = head['ContentLength']

            # 尝试从文件夹路径自动识别年级
            grade = default_grade
            vol = default_vol
            ver = default_ver
            full_path = f.filename  # webkitdirectory 会带路径
            for g in LEVELS[level]['grades']:
                if g in full_path:
                    grade = g
                    break
            for v in LEVELS[level]['volumes']:
                if v in full_path:
                    vol = v
                    break

            title = Path(f.filename).stem
            record = {
                'stored_name': stored_name,
                'original_name': f.filename,
                'title': title,
                'grade': grade,
                'vol': vol,
                'ver': ver,
                'file_size': file_size,
                'file_icon': get_file_icon(f.filename),
                'is_image': is_image_file(f.filename),
                'upload_time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
            }
            meta.append(record)
            results.append({'name': f.filename, 'ok': True})
            ok_count += 1
        except Exception as e:
            results.append({'name': f.filename, 'ok': False, 'error': str(e)})
            err_count += 1

    save_metadata(level, meta)
    return jsonify({'ok': True, 'ok_count': ok_count, 'err_count': err_count, 'results': results})


@app.route('/api/<level>/delete/<stored_name>', methods=['DELETE'])
@login_required
def api_delete_file(level: str, stored_name: str):
    """删除S3中的文件和对应元数据"""
    if level not in LEVELS:
        return jsonify({'error': '未知学部'}), 404

    key = s3_key(level, stored_name)

    # 检查文件是否存在
    try:
        s3.head_object(Bucket=S3_BUCKET, Key=key)
    except Exception:
        return jsonify({'ok': False, 'msg': '文件不存在'}), 404

    try:
        # 删除S3文件
        s3.delete_object(Bucket=S3_BUCKET, Key=key)
        # 更新元数据
        meta = load_metadata(level)
        meta = [m for m in meta if m['stored_name'] != stored_name]
        save_metadata(level, meta)
        return jsonify({'ok': True, 'msg': '删除成功'})
    except Exception as e:
        return jsonify({'ok': False, 'msg': f'删除失败：{e}'}), 500


@app.route('/api/<level>/download/<stored_name>')
def api_download_file(level: str, stored_name: str):
    """重定向到S3临时签名URL"""
    if level not in LEVELS:
        return jsonify({'error': '未知学部'}), 404

    key = s3_key(level, stored_name)

    # 检查文件是否存在
    try:
        s3.head_object(Bucket=S3_BUCKET, Key=key)
    except Exception:
        return jsonify({'error': '文件不存在'}), 404

    # 生成签名URL并重定向
    signed_url = get_signed_url(level, stored_name)
    return redirect(signed_url)


@app.route('/static/<path:filename>')
def serve_static(filename: str):
    """服务本地静态资源（logo等）"""
    from flask import send_from_directory
    return send_from_directory(str(STATIC_DIR), filename)


# ============ 页面路由 ============
@app.route('/')
def home():
    return make_response(build_home_page())


@app.route('/login')
def login_page():
    return make_response(build_login_page())


@app.route('/primary')
def primary():
    return make_response(build_level_page('primary'))


@app.route('/middle')
def middle():
    return make_response(build_level_page('middle'))


@app.route('/high')
def high():
    return make_response(build_level_page('high'))


@app.route('/<level>')
def level_redirect(level: str):
    """兜底路由"""
    if level in LEVELS:
        return make_response(build_level_page(level))
    return make_response(build_home_page()), 404


@app.route('/health')
def health_check():
    """健康检查接口，平台部署时自动调用"""
    return jsonify({'status': 'ok', 'bucket': S3_BUCKET})


if __name__ == '__main__':
    print(f"启动学习资料图集与文档库平台（S3对象存储版本）...")
    print(f"访问地址: http://0.0.0.0:{os.environ.get('PORT', '5000')}")
    print(f"  首页:   /")
    print(f"  小学:   /primary")
    print(f"  中学:   /middle")
    print(f"  高中:   /high")
    print(f"存储桶: {S3_BUCKET} @ {S3_ENDPOINT}")
    _port = int(os.environ.get('PORT', '5000'))
    print(f"监听端口: {_port} (来自环境变量 PORT)")
    app.run(host='0.0.0.0', port=_port, debug=False)
