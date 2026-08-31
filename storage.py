# -*- coding: utf-8 -*-
"""本地数据存取: 所有记录保存在 data/jobs.json, 按职位链接去重, 新记录排前面。"""
from __future__ import annotations

import csv
import io
import json
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
JOBS_FILE = DATA_DIR / "jobs.json"

_LOCK = threading.Lock()

# 存储字段顺序(同时用于 CSV 导出)
FIELDS = [
    "job", "salary", "area", "exp", "edu", "skills", "company",
    "industry", "scale", "stage", "hr", "hr_title", "link",
    "keyword", "city_code", "fetched_at",
]
HEADERS = [
    "职位名称", "薪资", "地区", "经验要求", "学历要求", "技能标签", "公司名称",
    "所属行业", "公司规模", "融资阶段", "招聘者", "招聘者职位", "职位链接",
    "搜索关键词", "城市代码", "抓取时间",
]


def load() -> list[dict]:
    with _LOCK:
        return _load_unlocked()


def _load_unlocked() -> list[dict]:
    if not JOBS_FILE.exists():
        return []
    try:
        data = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _dedupe_key(row: dict) -> str:
    return row.get("link") or f'{row.get("job", "")}|{row.get("company", "")}|{row.get("area", "")}'


def save(rows: list[dict]) -> int:
    """合并保存(按链接去重, 新记录在前), 返回保存后的总记录数。"""
    with _LOCK:
        old = {_dedupe_key(r): r for r in _load_unlocked()}
        for r in rows:
            old[_dedupe_key(r)] = r
        merged = list(old.values())
        merged.sort(key=lambda r: r.get("fetched_at") or "", reverse=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = JOBS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(JOBS_FILE)
        return len(merged)


def clear():
    with _LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        JOBS_FILE.write_text("[]", encoding="utf-8")


def to_csv_bytes(jobs: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(HEADERS)
    for j in jobs:
        writer.writerow([j.get(f, "") or "" for f in FIELDS])
    # utf-8-sig 带 BOM, 保证 Excel 直接打开不乱码
    return buf.getvalue().encode("utf-8-sig")
