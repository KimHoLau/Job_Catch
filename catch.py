# -*- coding: utf-8 -*-
"""命令行抓取入口: python catch.py "Python" 深圳 3

城市参数支持中文名(见 scraper.CITY_CODES)或 Boss直聘城市代码(如 101280600)。
抓取结果合并写入 data/jobs.json, 之后运行 python server.py 查看表格并导出 PDF。
"""
import sys

import storage
from scraper import CITY_CODES, scrape


def main():
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = sys.argv[1:]
    if not args:
        print('用法: python catch.py "职位关键词" [城市] [页数]')
        print("示例: python catch.py Python 深圳 3")
        print(f"内置城市: {', '.join(CITY_CODES)} (也可直接填城市代码)")
        return
    keyword = args[0]
    city = args[1] if len(args) > 1 else "全国"
    pages = int(args[2]) if len(args) > 2 else 1

    rows = scrape(keyword, city, pages, progress=lambda m: print("·", m))
    total = storage.save(rows)
    print(f"完成: 本次 {len(rows)} 条, 库中共 {total} 条 → {storage.JOBS_FILE}")
    print("运行 python server.py 可查看表格并导出 PDF/CSV。")


if __name__ == "__main__":
    main()
