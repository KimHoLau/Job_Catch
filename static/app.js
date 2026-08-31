/* Job Catch 前端逻辑: 拉取数据 / 客户端筛选排序 / 抓取状态轮询 / 导出 */
let jobs = [];
let sortKey = "fetched_at";
let sortDir = -1;

const $ = (s) => document.querySelector(s);
const esc = (s) => (s ?? "").toString().replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* 与后端 parse_salary 对齐, 把薪资文案估算为月薪, 仅用于排序与均值 */
function salaryNum(s) {
  if (!s) return -1;
  let m = s.match(/(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*万\/年/);
  if (m) return (+m[1] + +m[2]) / 2 * 10000 / 12;
  m = s.match(/(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*万\/月/);
  if (m) return (+m[1] + +m[2]) / 2 * 10000;
  m = s.match(/(\d+)\s*[-–~]\s*(\d+)\s*[Kk千]/);
  if (m) return (+m[1] + +m[2]) / 2 * 1000;
  m = s.match(/(\d+)\s*[-–~]\s*(\d+)\s*元\/月/);
  if (m) return (+m[1] + +m[2]) / 2;
  m = s.match(/(\d+)\s*[-–~]\s*(\d+)\s*元\/天/);
  if (m) return (+m[1] + +m[2]) / 2 * 22;
  m = s.match(/(\d+)\s*[Kk千]/);
  if (m) return +m[1] * 1000;
  return -1;
}

function status(msg, isErr = false) {
  const el = $("#scrape-status");
  el.textContent = msg;
  el.classList.toggle("err", isErr);
  el.hidden = !msg;
}

async function load() {
  try {
    const res = await fetch("/api/jobs");
    const data = await res.json();
    jobs = data.jobs || [];
    render();
  } catch (e) {
    $("#stats").textContent = "数据加载失败, 请确认 server.py 正在运行";
  }
}

function currentView() {
  const kw = $("#search").value.trim().toLowerCase();
  let rows = kw
    ? jobs.filter((j) => ["job", "company", "skills", "area", "industry", "keyword", "hr"]
        .some((f) => (j[f] || "").toString().toLowerCase().includes(kw)))
    : jobs.slice();
  const num = document.querySelector(`#tbl thead th[data-k="${sortKey}"]`)?.dataset.num;
  rows.sort((a, b) => {
    const va = num ? salaryNum(a[sortKey]) : (a[sortKey] || "").toString();
    const vb = num ? salaryNum(b[sortKey]) : (b[sortKey] || "").toString();
    return va < vb ? -sortDir : va > vb ? sortDir : 0;
  });
  return rows;
}

function render() {
  const rows = currentView();
  $("#tbl tbody").innerHTML = rows.map((j) => `
    <tr>
      <td><a href="${esc(j.link)}" target="_blank" rel="noopener">${esc(j.job) || "查看"}</a></td>
      <td class="salary">${esc(j.salary)}</td>
      <td>${esc(j.area)}</td>
      <td>${esc(j.exp)}</td>
      <td>${esc(j.edu)}</td>
      <td>${(j.skills || "").split("、").filter(Boolean).map((s) => `<span class="pill">${esc(s)}</span>`).join("")}</td>
      <td>${esc(j.company)}</td>
      <td>${esc(j.industry)}${j.scale ? ` <span class="dim">/ ${esc(j.scale)}</span>` : ""}</td>
      <td>${esc(j.hr)}${j.hr_title ? ` <span class="dim">${esc(j.hr_title)}</span>` : ""}</td>
      <td class="dim">${esc(j.fetched_at)}</td>
    </tr>`).join("");

  $("#empty").hidden = rows.length > 0;
  const nums = rows.map((j) => salaryNum(j.salary)).filter((v) => v > 0);
  const avg = nums.length ? Math.round(nums.reduce((a, b) => a + b, 0) / nums.length) : 0;
  const avgText = avg ? (avg >= 10000 ? (avg / 10000).toFixed(1) + " 万" : avg + " 元") : "";
  $("#stats").textContent = `共 ${rows.length} 条` + (avgText ? ` · 月薪估算均值 ${avgText}` : "");

  document.querySelectorAll("#tbl thead th").forEach((th) =>
    th.classList.toggle("sorted", th.dataset.k === sortKey));
}

/* 开始抓取: POST /api/scrape 后每 1.2s 轮询状态, 直到任务结束再刷新表格 */
$("#btn-scrape").onclick = async () => {
  const body = {
    keyword: $("#f-keyword").value.trim(),
    city: $("#f-city").value.trim() || "全国",
    pages: +$("#f-pages").value || 1,
  };
  if (!body.keyword) return status("请先填写职位关键词", true);
  const res = await fetch("/api/scrape", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!data.ok) return status(data.msg || "启动失败", true);

  $("#btn-scrape").disabled = true;
  $("#btn-stop").hidden = false;
  status("任务启动中, 将打开浏览器窗口 — 如弹出登录/安全验证, 请在窗口中手动完成, 之后自动继续");
  const timer = setInterval(async () => {
    const s = await (await fetch("/api/scrape/status")).json();
    status((s.error ? "⚠ " + s.error : s.msg) + (s.finished_at ? `  (${s.finished_at})` : ""));
    if (!s.running) {
      clearInterval(timer);
      $("#btn-scrape").disabled = false;
      $("#btn-stop").hidden = true;
      load();
    }
  }, 1200);
};

$("#btn-stop").onclick = async () => {
  $("#btn-stop").disabled = true;
  try {
    const res = await fetch("/api/scrape/stop", { method: "POST" });
    const data = await res.json();
    if (!data.ok) status(data.msg || "停止失败", true);
  } catch (e) {
    status("停止请求发送失败", true);
  } finally {
    $("#btn-stop").disabled = false;
  }
};

const kwQuery = () => {
  const v = $("#search").value.trim();
  return v ? "?kw=" + encodeURIComponent(v) : "";
};

$("#btn-pdf").onclick = () => {
  if (!jobs.length) return status("暂无数据可导出, 请先抓取", true);
  window.location.href = "/api/jobs.pdf" + kwQuery();
};
$("#btn-csv").onclick = () => {
  if (!jobs.length) return status("暂无数据可导出, 请先抓取", true);
  window.location.href = "/api/jobs.csv" + kwQuery();
};
$("#btn-clear").onclick = async () => {
  if (!jobs.length) return;
  if (!confirm("确定清空本地已抓取的所有数据?")) return;
  await fetch("/api/clear", { method: "POST" });
  load();
};

document.querySelectorAll("#tbl thead th").forEach((th) => {
  th.onclick = () => {
    const k = th.dataset.k;
    if (!k) return;
    if (sortKey === k) sortDir *= -1;
    else { sortKey = k; sortDir = -1; }
    render();
  };
});
$("#search").addEventListener("input", render);

load();
