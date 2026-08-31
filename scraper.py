# -*- coding: utf-8 -*-
"""Boss直聘职位抓取(基于 DrissionPage 驱动本机真实浏览器)。

工作方式:
1. 启动本机已安装的 Chrome/Edge(没有再退回 DrissionPage 默认浏览器), 登录态保存在
   auth/profile, 登录一次可长期复用;
   注意: 不用 Playwright/Selenium 这类全量接管 CDP 的方案 —— Boss直聘的风控能识别
   它们的自动化特征(启用 Runtime 域等), 命中后页面会被主动跳成 about:blank,
   表现为弹出的登录窗口一片空白。DrissionPage 只按需收发原生 CDP 指令, 可正常使用;
2. 先打开 Boss直聘首页等待用户登录(wt2 登录 cookie 出现即视为成功), 再进搜索页 ——
   未登录直闯搜索页会触发风控的"验证页刷新循环"(窗口不停闪), 必须先登录;
3. 打开职位搜索页后, 监听前端列表接口 /wapi/zpgeek/search/joblist.json 拿结构化数据,
   同时保留 DOM 解析作为兜底;
4. 通过 URL 的 page 参数翻页, 每页之间随机等待 2.5~4.5 秒;
5. 长时间无结果时把页面快照存到 debug/, 方便排查页面结构变化。

仅供个人求职检索使用, 请勿高频抓取或用于商业用途。
"""
from __future__ import annotations

import os
import random
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

BASE_DIR = Path(__file__).resolve().parent
AUTH_DIR = BASE_DIR / "auth" / "profile"
DEBUG_DIR = BASE_DIR / "debug"

LOGIN_URL = "https://www.zhipin.com/"

# 城市代码来自 Boss直聘搜索 URL 的 city 参数, 可在网页上切换城市后从地址栏获取更多代码,
# 直接传代码字符串同样有效(例如 "101280600")。
CITY_CODES = {
    "全国": "100010000",
    "北京": "101010100",
    "上海": "101020100",
    "深圳": "101280600",
    "广州": "101280100",
    "杭州": "101210100",
    "成都": "101270100",
    "南京": "101190400",
    "武汉": "101200100",
    "西安": "101110100",
    "长沙": "101250100",
    "重庆": "101040100",
    "郑州": "101180100",
    "天津": "101030100",
    "合肥": "101220100",
    "厦门": "101230200",
}

CARD_SEL = ".job-card-wrapper, .job-list-box li"


def search_url(keyword: str, city_code: str, page: int = 1) -> str:
    return "https://www.zhipin.com/web/geek/job?" + urlencode(
        {"query": keyword, "city": city_code, "page": page}
    )


def parse_salary(text) -> float | None:
    """把 Boss 常见薪资文案估算为月薪(元/月), 用于排序和统计; 解析失败返回 None。"""
    if not text:
        return None
    t = str(text)
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*万/年", t)
    if m:
        return round((float(m.group(1)) + float(m.group(2))) / 2 * 10000 / 12)
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*万/月", t)
    if m:
        return round((float(m.group(1)) + float(m.group(2))) / 2 * 10000)
    m = re.search(r"(\d+)\s*[-–~]\s*(\d+)\s*[Kk千]", t)
    if m:
        return round((int(m.group(1)) + int(m.group(2))) / 2 * 1000)
    m = re.search(r"(\d+)\s*[-–~]\s*(\d+)\s*元/月", t)
    if m:
        return round((int(m.group(1)) + int(m.group(2))) / 2)
    m = re.search(r"(\d+)\s*[-–~]\s*(\d+)\s*元/天", t)
    if m:
        return round((int(m.group(1)) + int(m.group(2))) / 2 * 22)
    m = re.search(r"(\d+)\s*[-–~]\s*(\d+)\s*元/时", t)
    if m:
        return round((int(m.group(1)) + int(m.group(2))) / 2 * 8 * 22)
    m = re.search(r"(\d+)\s*[Kk千]\s*以上", t)
    if m:
        return round(int(m.group(1)) * 1000)
    return None


def _first(d: dict, *keys, default=""):
    for k in keys:
        v = d.get(k)
        if v:
            return v
    return default


def normalize_api_item(item: dict, keyword: str, city_code: str, fetched_at: str) -> dict:
    skills = item.get("skills") or item.get("jobLabels") or []
    if isinstance(skills, str):
        skills = [skills]
    area = "·".join(
        x for x in (item.get("cityName"), item.get("areaDistrict"), item.get("businessDistrict")) if x
    )
    link = f"https://www.zhipin.com/job_detail/{item.get('encryptJobId') or ''}.html"
    lid, sec = item.get("lid"), item.get("securityId")
    if lid:
        link += f"?lid={lid}"
        if sec:
            link += f"&securityId={sec}"
    salary = item.get("salaryDesc") or ""
    return {
        "job": item.get("jobName") or "",
        "salary": salary,
        "salary_value": parse_salary(salary),
        "area": area,
        "exp": item.get("jobExperience") or "",
        "edu": item.get("jobDegree") or "",
        "skills": "、".join(str(s) for s in skills),
        "company": item.get("brandName") or "",
        "industry": _first(item, "brandIndustryName", "brandIndustry"),
        "scale": item.get("brandScaleName") or "",
        "stage": item.get("brandStageName") or "",
        "hr": item.get("bossName") or "",
        "hr_title": item.get("bossTitle") or "",
        "link": link,
        "keyword": keyword,
        "city_code": str(city_code),
        "fetched_at": fetched_at,
    }


def _find_browser():
    """返回本机 Chrome / Edge 可执行文件路径; 找不到返回 None, 交给 DrissionPage 自行探测。"""
    candidates: list[Path] = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        lad = os.environ.get("LOCALAPPDATA", "")
        candidates += [
            Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(lad) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        ]
    elif sys.platform == "darwin":
        candidates += [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
        ]
    else:
        for name in ("google-chrome", "google-chrome-stable", "microsoft-edge", "chromium"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
    for c in candidates:
        try:
            if c.exists():
                return c
        except OSError:
            continue
    return None


def _launch_page(progress):
    """启动浏览器: 优先本机 Chrome / Edge(风控更宽松)。

    不用 Playwright: 它会启用 CDP Runtime 域等全量接管特征, 被 Boss 风控识别后
    页面会被跳成 about:blank(登录窗口空白)。DrissionPage 按需收发原生 CDP 指令, 无此问题。
    注意: 不能开 auto_port —— 它会覆盖用户数据目录设置, 导致登录态(auth/profile)失效。
    """
    from DrissionPage import ChromiumPage, ChromiumOptions

    co = ChromiumOptions()
    co.set_user_data_path(str(AUTH_DIR))
    co.set_local_port(9333)
    co.set_argument("--start-maximized")
    co.set_argument("--disable-blink-features=AutomationControlled")
    co.set_argument("--lang=zh-CN")
    browser = _find_browser()
    label = "本机 Chromium 内核浏览器"
    if browser:
        co.set_browser_path(str(browser))
        label = "本机 Chrome" if "chrome" in browser.stem.lower() else "本机 Edge"
    try:
        page = ChromiumPage(co)
    except Exception as e:
        raise RuntimeError(
            "无法启动浏览器。如果提示端口或用户数据目录被占用, 请先关闭上次残留的抓取浏览器窗口再重试。"
            f"错误详情: {e}"
        ) from e
    progress(f"已启动{label}浏览器")
    return page


def _is_logged_in(page) -> bool:
    """wt2 是 Boss直聘的核心登录 cookie, 登录与否只以它为准
    (首页游客态也有 .nav-figure 头像占位元素, 不能用来判断)。"""
    try:
        return "wt2" in page.cookies().as_dict()
    except Exception:
        return False


def _ensure_login(page, progress, timeout: float = 300, should_stop=None) -> bool:
    """先打开首页, 未登录则等用户在窗口里扫码; 期间不做任何自动刷新(避免闪动)。"""
    try:
        ok = page.get(LOGIN_URL, retry=1, interval=1, timeout=60)
    except Exception as e:
        progress(f"打开 Boss直聘首页失败: {e}")
        return False
    if not ok:
        progress(f"打开 Boss直聘首页失败: {page.url}")
        return False
    if _is_logged_in(page):
        progress("已处于登录状态, 开始抓取")
        return True
    progress("请在弹出的浏览器窗口中登录 Boss直聘(建议手机扫码), 登录成功后会自动继续…")
    _open_login_dialog(page)  # 尽力自动点出登录弹窗, 失败则用户手动点
    deadline = time.time() + timeout
    while time.time() < deadline:
        if should_stop and should_stop():
            return False
        if _is_logged_in(page):
            progress("登录成功, 开始抓取")
            return True
        time.sleep(1)
    return False


def _open_login_dialog(page):
    """尝试点击首页右上角"登录/注册"直接弹出扫码框; 点不到就交给用户手动点。"""
    try:
        btn = page.ele("text:登录/注册", timeout=2)
        if btn:
            btn.click(timeout=2)
    except Exception:
        pass


def _collect_dom(page, keyword, city_code, ts_str) -> list[dict]:
    """接口数据拿不到时, 直接解析职位卡片 DOM(页面改版时可能失效)。

    注意: DrissionPage 定位符必须带 css: 前缀, 裸的 ".salary" 会被当成文本匹配。
    """
    if not page.ele(f"css:{CARD_SEL}", timeout=6):
        return []
    for _ in range(6):
        try:
            page.scroll.to_bottom()
        except Exception:
            break
        time.sleep(0.3)
    rows = []
    for card in page.eles(f"css:{CARD_SEL}"):
        def txt(sel):
            loc = card.ele(f"css:{sel}", timeout=0)
            return (loc.text or "").strip() if loc else ""

        link = ""
        a = card.ele("tag:a", timeout=0)
        if a:
            link = a.attr("href") or ""
        if isinstance(link, str) and link.startswith("/"):
            link = "https://www.zhipin.com" + link
        info_tags = [(t.text or "").strip() for t in card.eles("css:.job-info .tag-list li", timeout=0)]
        comp_tags = [(t.text or "").strip() for t in card.eles("css:.company-tag-list li", timeout=0)]
        skills = [(t.text or "").strip() for t in card.eles("css:.job-card-footer .tag-list li", timeout=0)]
        salary = txt(".salary")
        rows.append({
            "job": txt(".job-name"),
            "salary": salary,
            "salary_value": parse_salary(salary),
            "area": txt(".job-area"),
            "exp": info_tags[0] if len(info_tags) > 0 else "",
            "edu": info_tags[1] if len(info_tags) > 1 else "",
            "skills": "、".join(s for s in skills if s),
            "company": txt(".company-name"),
            "industry": comp_tags[0] if len(comp_tags) > 0 else "",
            "stage": comp_tags[1] if len(comp_tags) > 1 else "",
            "scale": comp_tags[2] if len(comp_tags) > 2 else "",
            "hr": txt(".info-public") or txt(".boss-name"),
            "hr_title": txt(".info-desc") or txt(".boss-title"),
            "link": link,
            "keyword": keyword,
            "city_code": str(city_code),
            "fetched_at": ts_str,
        })
    return rows


def _try_packet(page, timeout=0.5):
    """尝试取一个监听到的接口包, 没有则返回 None。"""
    try:
        pkt = page.listen.wait(count=1, timeout=timeout, raise_err=False)
    except Exception:
        return None
    if pkt is None:
        return None
    try:
        return pkt.response.body
    except Exception:
        return None


def _drain_packets(page, captured: list, seconds: float):
    """继续收取 seconds 秒内到达的接口包(列表可能分包返回, 收齐再解析)。"""
    end = time.time() + seconds
    while time.time() < end:
        body = _try_packet(page, timeout=0.5)
        if body is not None:
            captured.append(body)


def _api_rows(captured: list) -> list[dict]:
    """合并所有已捕获接口包中的职位, 按 encryptJobId 去重。"""
    seen, out = set(), []
    for data in captured:
        try:
            jl = (data or {}).get("zpData", {}).get("jobList") or []
        except Exception:
            continue
        for it in jl:
            key = it.get("encryptJobId") or id(it)
            if key in seen:
                continue
            seen.add(key)
            out.append(it)
    return out


def _is_blocking(page) -> bool:
    try:
        if "/web/user/" in page.url:
            return True
        if page.ele("text:安全验证", timeout=0):
            return True
    except Exception:
        pass
    return False


def _no_result(page) -> bool:
    try:
        if page.ele("css:.job-empty,.empty-tips", timeout=0):
            return True
        if page.ele("text:暂无相关职位", timeout=0):
            return True
    except Exception:
        pass
    return False


def _wait_list(page, captured: list, progress, timeout: float, warn_block=True, should_stop=None) -> str:
    """等待职位列表出现, 返回 'ready' | 'empty' | 'login' | 'stopped' | 'timeout'。"""
    deadline = time.time() + timeout
    warned = False
    while time.time() < deadline:
        if should_stop and should_stop():
            return "stopped"
        body = _try_packet(page)
        if body is not None:
            captured.append(body)
        ready = False
        if _api_rows(captured):
            ready = True
        try:
            if page.ele(f"css:{CARD_SEL}", timeout=0):
                ready = True
            if not ready and _no_result(page):
                return "empty"
        except Exception:
            pass
        if ready:
            _drain_packets(page, captured, 2.5)  # 等齐延迟到达的分包
            return "ready"
        if _is_blocking(page):
            if "/web/user/" in page.url:
                return "login"  # 登录态失效被重定向到登录页
            if warn_block and not warned:
                warned = True
                progress("搜索页出现安全验证, 请在浏览器窗口中手动完成, 完成后会自动继续…")
        time.sleep(0.3)
    return "timeout"


def _take_page(page, captured, keyword, city_code, ts_str) -> list[dict]:
    items = _api_rows(captured)
    if items:
        return [normalize_api_item(it, keyword, city_code, ts_str) for it in items]
    return _collect_dom(page, keyword, city_code, ts_str)


def _dump_debug(page, tag: str):
    try:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        (DEBUG_DIR / f"{tag}_{stamp}.html").write_text(page.html, encoding="utf-8")
        page.get_screenshot(path=str(DEBUG_DIR), name=f"{tag}_{stamp}.png", full_page=True)
    except Exception:
        pass


def scrape(keyword: str, city: str = "全国", pages: int = 1, progress=None, should_stop=None) -> list[dict]:
    """抓取入口, 返回规范化后的职位列表(每条为一个 dict)。

    should_stop: 可选回调, 返回 True 时在当前步骤结束后尽快终止(用于网页端"停止"按钮)。
    """
    progress = progress or (lambda msg: None)
    keyword = (keyword or "").strip() or "Python"
    city_code = CITY_CODES.get(city, str(city))
    pages = max(1, min(int(pages or 1), 10))
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)

    def now_ts():
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    rows: dict[str, dict] = {}
    stopped = False
    page = None
    try:
        page = _launch_page(progress)
        if not _ensure_login(page, progress, should_stop=should_stop):
            if should_stop and should_stop():
                stopped = True
            else:
                progress("等待登录超时(5 分钟), 已取消本次抓取; 请重试并在窗口中完成登录")
            return list(rows.values())

        page.listen.start("joblist.json")
        captured: list = []
        for pageno in range(1, pages + 1):
            if should_stop and should_stop():
                stopped = True
                break
            progress(f"打开搜索页: {keyword} · {city} (第 {pageno}/{pages} 页)")
            state = ""
            for _attempt in range(3):
                captured.clear()
                try:
                    page.listen.clear()
                except Exception:
                    pass
                try:
                    ok = page.get(search_url(keyword, city_code, pageno), retry=1, interval=1, timeout=60)
                except Exception as e:
                    raise RuntimeError(f"打开搜索页失败: {e}") from e
                if not ok:
                    raise RuntimeError(f"打开搜索页失败: {page.url}")

                state = _wait_list(
                    page, captured, progress,
                    timeout=300 if pageno == 1 else 60,
                    warn_block=pageno == 1,
                    should_stop=should_stop,
                )
                if state != "login":
                    break
                # 登录态失效被重定向: 回首页等用户重新扫码, 成功后重试本页
                if not _ensure_login(page, progress, should_stop=should_stop):
                    if should_stop and should_stop():
                        stopped = True
                    else:
                        progress("等待登录超时, 已取消本次抓取")
                    return list(rows.values())
            if state == "stopped":
                stopped = True
                break
            if state == "login":
                progress("多次登录后仍未进入搜索页, 已停止; 可稍后重试")
                break
            if state == "timeout":
                progress("长时间未出现职位列表(验证未完成或页面结构变化), 已停止; 页面快照见 debug/ 目录")
                _dump_debug(page, f"page{pageno}-timeout")
                break
            if state == "empty":
                progress("当前关键词没有搜索到职位" if pageno == 1 else "后面没有更多职位了")
                break

            page_rows = _take_page(page, captured, keyword, city_code, now_ts())
            if pageno == 1 and not page_rows:
                progress("未能解析到职位数据, 页面快照见 debug/ 目录")
                _dump_debug(page, "page1-empty")
                break
            added = 0
            for r in page_rows:
                if r["link"] not in rows:
                    rows[r["link"]] = r
                    added += 1
            progress(f"第 {pageno}/{pages} 页完成, 新增 {added} 条, 累计 {len(rows)} 条")
            if added == 0:
                progress("没有获取到新的职位, 停止翻页")
                break
            if pageno < pages:
                time.sleep(random.uniform(2.5, 4.5))
        if stopped:
            progress(f"已手动停止, 本次共抓取 {len(rows)} 条")
    finally:
        if page is not None:
            try:
                page.listen.stop()
            except Exception:
                pass
            try:
                page.quit()
            except Exception:
                pass
    return list(rows.values())
