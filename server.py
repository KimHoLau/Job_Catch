# -*- coding: utf-8 -*-
"""Job Catch 本地服务: 抓取任务调度 + 表格展示 + PDF/CSV 导出。

运行: python server.py  →  自动打开 http://127.0.0.1:8765
"""
from __future__ import annotations

import sys
import threading
import webbrowser
from datetime import datetime

from flask import Flask, Response, jsonify, render_template, request

import pdf_export
import storage
from scraper import CITY_CODES, scrape

app = Flask(__name__)

STATE = {"running": False, "msg": "", "error": "", "finished_at": ""}
_CANCEL = threading.Event()


@app.route("/")
def index():
    return render_template("index.html", cities=list(CITY_CODES.keys()))


def _apply_filter(jobs: list[dict], kw: str | None) -> list[dict]:
    kw = (kw or "").strip().lower()
    if not kw:
        return jobs
    fields = ("job", "company", "skills", "area", "industry", "keyword", "hr")
    return [j for j in jobs if any(kw in str(j.get(f) or "").lower() for f in fields)]


@app.get("/api/jobs")
def api_jobs():
    jobs = _apply_filter(storage.load(), request.args.get("kw"))
    return jsonify({"jobs": jobs, "total": len(jobs)})


@app.get("/api/jobs.csv")
def api_csv():
    jobs = _apply_filter(storage.load(), request.args.get("kw"))
    name = "boss_jobs_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        storage.to_csv_bytes(jobs),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={name}"},
    )


@app.get("/api/jobs.pdf")
def api_pdf():
    jobs = _apply_filter(storage.load(), request.args.get("kw"))
    pdf = pdf_export.export_pdf(jobs, kw=request.args.get("kw"))
    name = "boss_jobs_%s.pdf" % datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={name}"},
    )


@app.post("/api/scrape")
def api_scrape():
    if STATE["running"]:
        return jsonify({"ok": False, "msg": "已有抓取任务在进行中, 请等待完成"}), 409
    params = request.get_json(silent=True) or {}
    keyword = (params.get("keyword") or "").strip()
    city = (params.get("city") or "全国").strip()
    try:
        pages = int(params.get("pages") or 1)
    except (TypeError, ValueError):
        pages = 1
    if not keyword:
        return jsonify({"ok": False, "msg": "请先填写职位关键词"}), 400

    _CANCEL.clear()
    STATE.update(running=True, msg="任务启动中, 正在打开浏览器…", error="", finished_at="")
    threading.Thread(target=_scrape_worker, args=(keyword, city, pages), daemon=True).start()
    return jsonify({"ok": True})


@app.post("/api/scrape/stop")
def api_scrape_stop():
    if not STATE["running"]:
        return jsonify({"ok": False, "msg": "当前没有进行中的抓取任务"}), 409
    _CANCEL.set()
    STATE["msg"] = "正在停止, 收尾当前步骤后结束…"
    return jsonify({"ok": True})


def _scrape_worker(keyword: str, city: str, pages: int):
    try:
        rows = scrape(
            keyword, city, pages,
            progress=lambda m: STATE.update(msg=m),
            should_stop=_CANCEL.is_set,
        )
        total = storage.save(rows)
        verb = "已停止" if _CANCEL.is_set() else "抓取完成"
        STATE["msg"] = f"{verb}: 本次 {len(rows)} 条, 库中共 {total} 条"
    except ImportError:
        STATE["error"] = "缺少 DrissionPage, 请先执行: pip install -r requirements.txt"
    except Exception as e:  # noqa: BLE001 - 把失败原因透出给前端
        STATE["error"] = f"抓取失败: {e}"
    finally:
        _CANCEL.clear()
        STATE["running"] = False
        STATE["finished_at"] = datetime.now().strftime("%H:%M:%S")


@app.get("/api/scrape/status")
def api_status():
    return jsonify(STATE)


@app.post("/api/clear")
def api_clear():
    storage.clear()
    return jsonify({"ok": True})


if __name__ == "__main__":
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    url = "http://127.0.0.1:8765"
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"Job Catch 已启动: {url}  (Ctrl+C 退出)")
    app.run(host="127.0.0.1", port=8765, threaded=True, debug=False)
