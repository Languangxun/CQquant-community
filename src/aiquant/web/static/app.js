"use strict";
/* AQ Terminal panel: renders /api/backtest JSON. No external assets,
   no chart library — SVG sparklines/charts are drawn inline. */
const $ = (s) => document.querySelector(s);
const state = { data: null, meta: null, page: "top", selected: null, inflight: false };

const fmt = (v, d = 2) => (v == null || isNaN(v)) ? "--"
  : Number(v).toLocaleString("en-US", {minimumFractionDigits: d, maximumFractionDigits: d});
const fmtPct = (v, d = 2) => (v == null || isNaN(v)) ? "--" : (v > 0 ? "+" : "") + fmt(v, d) + "%";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const cls = (v) => v > 0 ? "up" : (v < 0 ? "down" : "");
const arrow = (v) => v > 0 ? "▲" : (v < 0 ? "▼" : "●");

/* ---------- charts (SVG, amber line, dotted grid, right-axis last label) ---------- */
function lineChart(series, opts = {}) {
  const W = 920, H = opts.height || 230, P = {l: 8, r: 82, t: 10, b: 22};
  const vals = series.filter((v) => v != null && !isNaN(v));
  if (vals.length < 2) return `<div class="empty">NO DATA</div>`;
  const dates = opts.dates || [];
  let mn = Math.min(...vals), mx = Math.max(...vals);
  if (opts.baseline != null) { mn = Math.min(mn, opts.baseline); mx = Math.max(mx, opts.baseline); }
  const pad = (mx - mn) * 0.08 || Math.abs(mx) * 0.02 || 1;
  mn -= pad; mx += pad;
  const x = (i) => P.l + (W - P.l - P.r) * (i / (vals.length - 1));
  const y = (v) => P.t + (H - P.t - P.b) * (1 - (v - mn) / (mx - mn));
  let g = "";
  for (let i = 0; i <= 4; i++) {
    const v = mn + (mx - mn) * i / 4, yy = y(v);
    g += `<line class="grid-line" x1="${P.l}" y1="${yy}" x2="${W - P.r}" y2="${yy}"/>`;
    g += `<text class="axis-lab mono" x="${W - P.r + 6}" y="${yy + 3}">${fmt(v, opts.dp ?? 2)}</text>`;
  }
  if (opts.baseline != null) {
    const yy = y(opts.baseline);
    g += `<line class="base-line" x1="${P.l}" y1="${yy}" x2="${W - P.r}" y2="${yy}"/>`;
    g += `<text class="axis-lab" x="${P.l}" y="${yy - 4}">前值 BASE ${fmt(opts.baseline, opts.dp ?? 2)}</text>`;
  }
  const pts = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const step = Math.max(1, Math.floor(vals.length / 40));
  let dots = "";
  for (let i = 0; i < vals.length; i += step)
    dots += `<rect class="series-dot" x="${x(i) - 1}" y="${y(vals[i]) - 1}" width="2" height="2"/>`;
  const last = vals[vals.length - 1], ly = y(last);
  const d0 = dates[0] || "", dn = dates[dates.length - 1] || "";
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="chart">${g}
    <polyline class="series-line" points="${pts}"/>${dots}
    <line class="base-line" x1="${P.l}" y1="${ly}" x2="${W - P.r}" y2="${ly}"/>
    <rect class="last-tag" x="${W - P.r + 4}" y="${ly - 8}" width="58" height="16" rx="2"/>
    <text class="last-tag-txt mono" x="${W - P.r + 9}" y="${ly + 3}">${fmt(last, opts.dp ?? 2)}</text>
    <text class="axis-lab mono" x="${P.l}" y="${H - 4}">${esc(d0)}</text>
    <text class="axis-lab mono" x="${W - P.r - 70}" y="${H - 4}">${esc(dn)}</text></svg>`;
}

function sparkline(vals, color) {
  if (!vals || vals.length < 2) return `<svg class="spark"></svg>`;
  const mn = Math.min(...vals), mx = Math.max(...vals), rg = (mx - mn) || 1;
  const pts = vals.map((v, i) =>
    `${(i / (vals.length - 1) * 110).toFixed(1)},${(22 - (v - mn) / rg * 20).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 110 24" preserveAspectRatio="none">` +
    `<polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.2"/></svg>`;
}

/* ---------- render ---------- */
function chosen() {
  const list = state.data?.instruments || [];
  return list.find((i) => i.code === state.selected) || list[0] || null;
}

function renderTape() {
  const items = (state.data?.instruments || []).map((i) =>
    `<span class="tape-item mono"><b>${esc(i.code)}</b> ${fmt(i.last)} ` +
    `<span class="${cls(i.change_pct)}">${arrow(i.change_pct)} ${fmtPct(i.change_pct)}</span></span>`).join("");
  const once = items || `<span class="tape-item mono">NO DATA</span>`;
  $("#tapeTrack").innerHTML = once + once; // duplicated for the seamless loop
}

function renderTop() {
  const d = state.data; if (!d) return;
  const m = d.metrics, src = d.source;
  $("#topNote").textContent =
    `TOP · ${d.latest_date || "--"} · ${src.type === "csv" ? "CSV" : src.type === "remote" ? "REMOTE API" : "SYNTHETIC #" + src.seed}`;
  $("#stAsset").textContent = fmt(d.account.asset);
  $("#stAssetSub").textContent = `现金 ${fmt(d.account.cash)} · 已实现 ${fmt(d.account.realized_pnl)}`;
  const rEl = $("#stReturn");
  rEl.textContent = fmtPct(m.total_return * 100);
  rEl.className = "stat-value mono " + cls(m.total_return);
  $("#stReturnSub").textContent = `Sharpe <span class="mono">${fmt(m.sharpe)}</span>`;
  $("#stReturnSub").innerHTML = `Sharpe <span class="mono">${fmt(m.sharpe)}</span>`;
  $("#stDd").textContent = fmtPct(m.max_drawdown * 100);
  $("#stDdSub").innerHTML = `成交 <span class="mono">${m.n_trades}</span> · 卖出胜率 <span class="mono">${fmt(m.win_rate * 100, 0)}%</span>`;
  $("#stTrades").textContent = fmt(m.n_trades, 0);
  $("#stTradesSub").innerHTML = `费用合计 <span class="mono">${fmt(d.fees_total)}</span>`;

  const eq = d.equity || [];
  $("#equityChart").innerHTML = lineChart(eq.map((e) => e.asset),
    {dates: eq.map((e) => e.date), baseline: eq.length ? d.params.capital : null});
  $("#equityNote").textContent =
    `${eq.length ? eq[0].date : ""} → ${eq.length ? eq[eq.length - 1].date : ""} · T 信号 T+1 成交`;

  const rows = d.instruments.map((i, n) => `
    <button type="button" class="t-row universe-row" data-code="${esc(i.code)}">
      <span class="idx mono">${n + 1})</span>
      <span class="code mono">${esc(i.code)}<span class="sub mono">${i.bars} BARS</span></span>
      <span class="spark">${sparkline(i.spark, i.period_pct >= 0 ? "#FB8B1E" : "#FF433D")}</span>
      <span class="val mono num">${fmt(i.last)}</span>
      <span class="mono num ${cls(i.change_pct)}">${arrow(i.change_pct)} ${fmtPct(i.change_pct)}</span>
      <span class="mono num col-period ${cls(i.period_pct)}">${fmtPct(i.period_pct)}</span>
    </button>`).join("");
  $("#universeTable").innerHTML =
    `<div class="t-row head universe-row"><span>#</span><span>代码 CODE</span><span>走势 60D</span>
      <span class="num">现值 LAST</span><span class="num">日涨跌 1D</span><span class="num col-period">区间 PERIOD</span></div>` +
    (rows || `<div class="empty">NO INSTRUMENTS</div>`);
  $("#universeTable").querySelectorAll("[data-code]").forEach((el) =>
    el.addEventListener("click", () => selectInstrument(el.dataset.code, true)));
  $("#topFootnote").textContent = d.generate.description +
    " · 数据为" + (src.type === "csv" ? "本地 CSV" : src.type === "remote"
      ? ("远程行情 API(" + (src.base_url || "") + ")") : "确定性合成数据") + ",不构成投资建议。";
}

function fieldRow(k, v) {
  return `<div class="f-row"><span class="f-key">${esc(k)}</span><span class="f-val">${v}</span></div>`;
}

function renderDetail() {
  const d = state.data, i = chosen(); if (!d || !i) return;
  $("#detailTitle").textContent = `GP · ${i.code} DES`;
  $("#detailNote").textContent = `DES · ${i.last_date}`;
  $("#detailSrc").textContent =
    `${d.source.type === "csv" ? "CSV · LOCAL FILE" : d.source.type === "remote"
      ? "REMOTE API · " + (d.source.base_url || "") : "SYNTHETIC · SEED " + d.source.seed} · ${i.bars} BARS · ${i.first_date} → ${i.last_date}`;
  $("#detailName").textContent = i.code;
  $("#detailLast").textContent = fmt(i.last);
  const delta = i.last - i.prev_close;
  const dEl = $("#detailDelta");
  dEl.textContent = `${arrow(i.change_pct)} ${delta >= 0 ? "+" : ""}${fmt(delta)}`;
  dEl.className = "quote-delta mono " + cls(i.change_pct);
  const pEl = $("#detailPct");
  pEl.textContent = fmtPct(i.change_pct);
  pEl.className = "quote-pct mono " + cls(i.change_pct);
  $("#detailSub").textContent =
    `日涨跌 · 前收 ${fmt(i.prev_close)} · 区间 ${fmtPct(i.period_pct)} · ${i.first_date} → ${i.last_date}`;
  $("#detailChart").innerHTML = lineChart(i.closes,
    {dates: [i.first_date, i.last_date], baseline: i.closes[0]});
  $("#detailChartNote").textContent = `前值 ${fmt(i.closes[0])} · ${i.bars} 交易日`;

  const myTrades = d.trades.filter((t) => t.code === i.code);
  const myFees = myTrades.reduce((s, t) => s + t.fee, 0);
  const myPnl = myTrades.filter((t) => t.side === "SELL")
    .reduce((s, t) => s + t.realized_pnl, 0);
  $("#detailFields").innerHTML = [
    fieldRow("最新收盘 LAST", `<span class="mono">${fmt(i.last)}</span>`),
    fieldRow("前收 PREV", `<span class="mono">${fmt(i.prev_close)}</span>`),
    fieldRow("日涨跌 1D", `<span class="mono ${cls(i.change_pct)}">${fmtPct(i.change_pct)}</span>`),
    fieldRow("区间涨跌 PERIOD", `<span class="mono ${cls(i.period_pct)}">${fmtPct(i.period_pct)}</span>`),
    fieldRow("最高 HIGH", `<span class="mono">${fmt(i.high)}</span>`),
    fieldRow("最低 LOW", `<span class="mono">${fmt(i.low)}</span>`),
    fieldRow("总成交量 VOL", `<span class="mono">${fmt(i.vol, 0)}</span>`),
    fieldRow("本标的成交 FILLS", `<span class="mono">${myTrades.length}</span> 笔 · 费用 <span class="mono">${fmt(myFees)}</span>`),
    fieldRow("已实现盈亏 REALIZED", `<span class="mono ${cls(myPnl)}">${fmt(myPnl)}</span>`),
  ].join("");

  const m = d.metrics;
  $("#detailNotes").innerHTML = [
    `当前策略 <span class="mono">${esc(d.generate.strategy)}</span>:${esc(d.generate.description || "")} T 日收盘生成信号,T+1 开盘执行,费用与整手/涨跌停/单票上限由风控层裁决。`,
    `组合口径:最大持仓 ${d.params.max_positions} · 单票上限 ${fmt(d.params.max_position_pct, 0)}% · 目标仓位 ${fmt(d.params.order_pct, 0)}%。`,
    `组合 ${fmtPct(m.total_return * 100)} / 最大回撤 ${fmtPct(m.max_drawdown * 100)} / Sharpe <span class="mono">${fmt(m.sharpe)}</span> —— 仅为该数据源上的回测结果,不代表未来表现。`,
  ].map((t, n) => `<div class="note-row"><span class="note-no mono">${n + 1})</span><span class="note-txt">${t}</span></div>`).join("");
}

function renderTrades() {
  const d = state.data; if (!d) return;
  $("#tradesNote").textContent = `TRD · ${d.latest_date || "--"}`;
  $("#posNote").innerHTML = `现金 <span class="mono">${fmt(d.account.cash)}</span> · 总资产 <span class="mono">${fmt(d.account.asset)}</span>`;
  $("#positionsTable").innerHTML =
    `<div class="t-row head pos-row"><span>#</span><span>代码</span><span>股数 SHARES</span><span class="num">成本 COST</span><span class="num col-extra">现价</span><span class="num">市值 VALUE</span></div>` +
    (d.positions.length ? d.positions.map((p, n) => `
      <button type="button" class="t-row pos-row" data-code="${esc(p.code)}">
        <span class="idx mono">${n + 1})</span><span class="code mono">${esc(p.code)}</span>
        <span class="mono num">${fmt(p.shares, 0)}</span>
        <span class="mono num">${fmt(p.cost)}</span>
        <span class="mono num col-extra">${fmt(p.price)}</span>
        <span class="mono num val">${fmt(p.value)}</span></button>`).join("")
      : `<div class="empty">空仓 — 无持仓</div>`);
  $("#positionsTable").querySelectorAll("[data-code]").forEach((el) =>
    el.addEventListener("click", () => selectInstrument(el.dataset.code, true)));

  $("#fillsNote").textContent = `${d.trades.length} 笔成交 · 费用合计 ${fmt(d.fees_total)}`;
  $("#tradesTable").innerHTML =
    `<div class="t-row head trade-row"><span>#</span><span>日期</span><span>方向</span><span>代码</span><span class="num col-extra">股数</span><span class="num">价格</span><span class="num col-extra">已实现</span></div>` +
    (d.trades.length ? [...d.trades].reverse().map((t, n) => `
      <div class="t-row trade-row" style="cursor:default">
        <span class="idx mono">${d.trades.length - n})</span>
        <span class="mono">${esc(t.date)}</span>
        <span class="mono ${t.side === "BUY" ? "amber" : "down"}">${esc(t.side)}</span>
        <span class="code mono">${esc(t.code)}</span>
        <span class="mono num col-extra">${fmt(t.shares, 0)}</span>
        <span class="mono num">${fmt(t.price)}</span>
        <span class="mono num col-extra ${cls(t.realized_pnl)}">${t.side === "SELL" ? fmt(t.realized_pnl) : "--"}</span>
      </div>`).join("") : `<div class="empty">无成交</div>`);

  const j = [...(d.journal || [])].reverse();
  $("#journalList").innerHTML = j.length ? j.map((r) => `
    <div class="t-row journal-row" style="cursor:default">
      <span class="mono dim col-extra">${esc(String(r.time || "").slice(11, 19))}</span>
      <span class="mono">${esc(r.code || "")}</span>
      <span class="mono amp">${esc(r.action || "")}</span>
      <span class="status mono st-${esc(r.status || "")}">${esc(r.status || "")}</span>
      <span class="col-extra dim">${esc(r.reason || "")}</span>
    </div>`).join("") : `<div class="empty">无订单日志</div>`;
}

function sourceLabel(src) {
  if (!src) return "—";
  if (src.type === "csv") return `本地 CSV · ${src.csv_dir || ""}`;
  if (src.type === "remote") return `远程行情 API · ${src.base_url || ""}`;
  return "合成数据(同步种子生成)";
}
function renderSys() {
  const d = state.data, meta = state.meta; if (!d) return;
  const p = d.params, br = state.settings?.broker || {};
  $("#profileFields").innerHTML = [
    fieldRow("项目 PROJECT", `<span class="mono">CQquant-community</span> v<span class="mono">${esc(meta?.version || "0.1.0")}</span>`),
    fieldRow("数据源 SOURCE", esc(sourceLabel(d.source))),
    fieldRow("策略 STRATEGY", `<span class="mono">${esc(d.generate.strategy)}</span> · ${esc(d.generate.description || "")}`),
    fieldRow("执行口径 EXECUTION", esc(d.generate.execution)),
    fieldRow("组合参数", `本金 <span class="mono">${fmt(p.capital, 0)}</span> · 最大持仓 <span class="mono">${p.max_positions}</span> · 单票上限 <span class="mono">${fmt(p.max_position_pct, 0)}%</span>`),
    fieldRow("预测 PREDICTOR", state.settings?.predictor?.api_key_configured
      ? "平台预测已配 Key" : "平台预测未配 Key" + " · 本地 predect " +
        (state.settings?.predictor?.local_cli_enabled ? "已开" : "未开")),
    fieldRow("经纪商 BROKER", br.name && br.name !== "none"
      ? `<span class="mono">${esc(br.name)}</span> · ${br.enabled ? "已启用" : "未启用"} · ${br.live ? '<span class="down">实盘已开</span>' : "模拟/未实盘"}`
      : "未配置(仅回测/模拟盘)"),
    fieldRow("状态 STATUS", `<span class="up">●</span> 本地运行 · 设置在 SYS 页修改,无需命令行`),
  ].join("");
  $("#aboutLine").textContent =
    `CQquant-community v${meta?.version || "0.1.0"} · ${d.source.type.toUpperCase()} · OPEN SOURCE`;
  $("#formMsg").textContent = sourceLabel(d.source);
}

function renderAll() { renderTape(); renderTop(); renderDetail(); renderTrades(); renderSys(); }

/* ---------- navigation & commands ---------- */
function setPage(page) {
  state.page = page;
  document.querySelectorAll(".page").forEach((el) =>
    el.classList.toggle("active", el.id === "page-" + page));
  document.querySelectorAll(".fn-btn").forEach((el) =>
    el.classList.toggle("active", el.dataset.page === page));
  window.scrollTo({top: 0});
}
function selectInstrument(code, gotoDetail) {
  state.selected = code;
  renderDetail();
  if (gotoDetail) setPage("detail");
}
function showError(msg) {
  const bar = $("#errbar");
  bar.hidden = !msg;
  bar.textContent = msg ? "ERR " + msg : "";
  if (msg) setTimeout(() => showError(""), 6000);
}

function runCommand(text) {
  const tokens = String(text || "").trim().toUpperCase().split(/\s+/).filter(Boolean);
  if (!tokens.length) return;
  const head = tokens[0].replace(/\)$/, "");
  const pageMap = {"TOP": "top", "1": "top", "GP": "detail", "DES": "detail", "2": "detail",
                   "TRD": "trades", "3": "trades", "SYS": "sys", "4": "sys", "PDFU": "sys", "AQ": "top", "CQ": "top",
                   "PREDICT": "sys", "PRED": "sys"};
  // CQ TOP / GP <CODE> / <CODE> 形式
  let code = null, page = null;
  for (const t of tokens) {
    if (pageMap[t]) page = pageMap[t];
    else if (state.data?.instruments.some((i) => i.code === t)) code = t;
  }
  if (code) state.selected = code;
  if (!page && code) page = "detail";
  if (!page) { showError(`未知命令 ${tokens.join(" ")} — 试 TOP / GP <代码> / TRD / SYS`); return; }
  if (code) renderDetail();
  setPage(page);
  $("#cmdInput").value = tokens.join(" ");
}

/* ---------- data fetching ---------- */
function paramsFromForm() {
  const fd = new FormData($("#paramForm"));
  const o = {};
  for (const [k, v] of fd.entries()) o[k] = String(v).trim();
  for (const k of ["capital", "order_pct", "max_position_pct"]) o[k] = parseFloat(o[k]);
  for (const k of ["days", "seed", "fast", "slow", "max_positions"]) o[k] = parseInt(o[k], 10);
  o.codes = o.codes.split(",").map((s) => s.trim()).filter(Boolean);
  o.source = collectSource();
  const sname = $("#stratSelect")?.value;
  if (sname) o.strategy = {name: sname, params: collectStratParams()};
  return o;
}

/* ---------- settings (data source / strategy / broker) ---------- */
function collectSource() {
  return {type: $("#srcType").value, base_url: $("#srcBaseUrl").value.trim(),
          csv_dir: $("#srcCsvDir").value.trim()};
}
function collectStratParams() {
  const o = {};
  document.querySelectorAll("[data-strat-param]").forEach((el) => {
    const v = parseFloat(el.value);
    if (!isNaN(v)) o[el.dataset.stratParam] = Number.isInteger(v) ? Math.trunc(v) : v;
  });
  return o;
}
function collectPredictor() {
  const o = {platform_base_url: $("#predBaseUrl").value.trim(),
             local_cli_enabled: $("#localCliEnabled").checked,
             local_cli_command: $("#localCliCmd").value.trim(),
             local_cli_timeout: parseInt($("#localCliTimeout").value, 10) || 60};
  const k = $("#predApiKey").value.trim();
  if (k) o.api_key = k;
  return o;
}
function fmtPredict(r) {
  if (!r) return "无结果";
  if (Array.isArray(r.results)) {
    return r.results.map((x) =>
      `${x.code} prob=${x.prob_up ?? "--"} market=${x.market || "--"} thr=${x.threshold ?? "--"} ts=${x.ts || "--"} model=${x.model || "--"}`).join("\n") +
      (r.cost_yuan != null ? `\n费用 ¥${r.cost_yuan} · 余额 ¥${r.balance_yuan ?? "--"}` : "");
  }
  if (r.text != null) return (r.prob_up != null ? `prob_up=${r.prob_up}\n` : "") + r.text;
  return JSON.stringify(r, null, 1).slice(0, 1600);
}
async function callPredict(codes, outEl) {
  outEl.textContent = "调用平台预测中(按条计费)…";
  try {
    const r = await apiPost("/api/predict", {codes});
    outEl.textContent = r.ok ? fmtPredict(r) : ("失败:" + (r.error || "未知错误"));
  } catch (e) { outEl.textContent = "失败:" + e.message; }
}
async function callLocal(code, outEl) {
  outEl.textContent = "运行本地 predect 中 …";
  try {
    const r = await apiPost("/api/predict/local", {code});
    outEl.textContent = r.ok ? fmtPredict(r) : ("失败:" + (r.error || "未知错误"));
  } catch (e) { outEl.textContent = "失败:" + e.message; }
}
function collectBrokerCreds() {
  const o = {};
  document.querySelectorAll("[data-cred]").forEach((el) => {
    if (el.value.trim()) o[el.dataset.cred] = el.value.trim();
  });
  return o;
}
async function apiPost(path, body) {
  const resp = await fetch(path, {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})});
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok && data.ok !== false) throw new Error(data.error || ("HTTP " + resp.status));
  return data;
}
function showSettings(result) {
  state.settings = result;
  const br = result.broker || {};
  $("#brokerSelect").value = br.name || "none";
  $("#brokerEnabled").checked = !!br.enabled;
  $("#brokerLive").checked = !!br.live;
  renderBrokerCreds();
  $("#srcType").value = result.data_source?.type || "synthetic";
  if (result.data_source?.base_url) $("#srcBaseUrl").value = result.data_source.base_url;
  if (result.data_source?.csv_dir) $("#srcCsvDir").value = result.data_source.csv_dir;
  const st = result.strategy || {};
  if (st.custom_code && !document.querySelector(`#stratSelect option[value="${CSS.escape(st.custom_name || "custom")}"]`)) {
    const opt = document.createElement("option");
    opt.value = st.custom_name || "custom";
    opt.textContent = `${opt.value} (自定义)`;
    $("#stratSelect").appendChild(opt);
  }
  if (st.name) $("#stratSelect").value = st.name;
  if (st.custom_code) { $("#customCode").value = st.custom_code; $("#customName").value = st.custom_name || ""; }
  const pr = result.predictor || {};
  if (pr.platform_base_url) $("#predBaseUrl").value = pr.platform_base_url;
  $("#predApiKey").value = "";
  $("#predApiKey").placeholder = pr.api_key_configured
    ? `已存:${pr.api_key || ""}` : "sk-... (仅本地保存,接口回掩码)";
  $("#localCliEnabled").checked = !!pr.local_cli_enabled;
  if (pr.local_cli_command) $("#localCliCmd").value = pr.local_cli_command;
  if (pr.local_cli_timeout) $("#localCliTimeout").value = pr.local_cli_timeout;
  const sp = st.params || {};
  if (sp.fast != null) fillForm({fast: sp.fast});
  if (sp.slow != null) fillForm({slow: sp.slow});
  renderStratParams();
  renderSys();
}
async function saveSettings(partial, msgEl) {
  try {
    const saved = await apiPost("/api/settings", partial);
    showSettings(saved);
    if (msgEl) msgEl.textContent = "已保存 · " + new Date().toLocaleTimeString("en-GB");
    return saved;
  } catch (e) {
    if (msgEl) msgEl.textContent = "保存失败:" + e.message;
    showError(e.message);
    return null;
  }
}
function saveAllSettings() {
  return saveSettings({
    data_source: collectSource(),
    broker: {name: $("#brokerSelect").value, enabled: $("#brokerEnabled").checked,
             live: $("#brokerLive").checked, credentials: collectBrokerCreds()},
    strategy: {name: $("#stratSelect").value, params: collectStratParams()},
    predictor: collectPredictor(),
  }, $("#settingsMsg"));
}
const BROKER_FIELDS = {
  none: [], binance: ["api_key", "api_secret", "base_url"],
  okx: ["api_key", "api_secret", "passphrase", "base_url"],
  longbridge: ["app_key", "app_secret", "access_token"],
};
const BROKER_HINTS = {
  api_key: "API Key", api_secret: "API Secret(密码)", passphrase: "OKX 密码短语",
  app_key: "App Key", app_secret: "App Secret(密码)", access_token: "Access Token(密码)",
  base_url: "留空=默认主站;Binance 测试网 testnet.binance.vision",
};
function renderBrokerCreds() {
  const name = $("#brokerSelect").value;
  const metaFields = state.meta?.brokers?.[name]?.fields || BROKER_FIELDS[name] || [];
  const configured = state.settings?.broker?.credentials || {};
  const configuredKeys = state.settings?.broker?.credentials_configured || [];
  $("#brokerCreds").innerHTML = metaFields.map((f) => `
    <label><span>${esc(f.toUpperCase())}</span>
      <input class="mono" data-cred="${esc(f)}" type="${f === "base_url" ? "text" : "password"}"
        placeholder="${configuredKeys.includes(f) ? "已存:" + esc(configured[f] || "") : esc(BROKER_HINTS[f] || "")}"></label>`).join("")
    || `<div class="empty">该经纪商无需凭据</div>`;
}
function stratSchema(name) {
  return (state.meta?.strategies || []).find((s) => s.name === name) || null;
}
function renderStratParams() {
  const name = $("#stratSelect").value;
  const schema = stratSchema(name);
  $("#stratDesc").value = schema ? (schema.description || "") :
    (name === (state.settings?.strategy?.custom_name || "") ? "Web 自定义策略(已保存)" : "—");
  const saved = state.settings?.strategy?.params || {};
  const ps = (schema?.params || []).filter((p) => p.name !== "target_pct");
  $("#stratParams").innerHTML = ps.map((p) => `
    <label><span>${esc(p.name.toUpperCase())}</span>
      <input class="mono" data-strat-param="${esc(p.name)}" type="number" step="any"
        value="${saved[p.name] ?? p.default ?? ""}"></label>`).join("");
  document.querySelectorAll("[data-strat-param]").forEach((el) =>
    el.addEventListener("input", () => {
      if (["fast", "slow"].includes(el.dataset.stratParam)) fillForm({[el.dataset.stratParam]: el.value});
    }));
}
function populateStratSelect() {
  const sel = $("#stratSelect");
  sel.innerHTML = (state.meta?.strategies || []).map((s) =>
    `<option value="${esc(s.name)}">${esc(s.name)}</option>`).join("");
}
function addCodeToUniverse(code) {
  const el = $("#paramForm").elements.namedItem("codes");
  const cur = el.value.split(",").map((s) => s.trim()).filter(Boolean);
  if (!cur.includes(code)) cur.push(code);
  el.value = cur.slice(-12).join(",");
  $("#srcTestOut").textContent = `已加入运行参数:${code}(点 RUN <GO> 生效)`;
}
function renderCodeButtons(rows, title) {
  const btns = rows.map((r) => {
    const code = typeof r === "string" ? r : r.code;
    const label = typeof r === "string" ? code : `${code}${r.name && r.name !== code ? " " + r.name : ""}`;
    const val = typeof r === "object" && r.close != null ? ` ${fmt(r.close)} ${fmtPct((r.change_pct || 0) * 100)}` : "";
    return `<button type="button" class="quick-code mono" data-code="${esc(code)}" title="加入运行参数">${esc(label)}${val}</button>`;
  }).join("");
  return `<div class="extra-group"><span class="gname mono">${esc(title)}</span>${btns || '<span class="dim">无结果</span>'}</div>`;
}
async function testSource() {
  const out = $("#srcTestOut");
  out.textContent = "测试中 …";
  try {
    const r = await apiPost("/api/source/test", {data_source: collectSource()});
    out.textContent = r.ok ? ("OK · " + JSON.stringify(r).slice(0, 160))
      : ("失败:" + (r.error || JSON.stringify(r)));
  } catch (e) { out.textContent = "失败:" + e.message; }
}
async function searchSource() {
  const q = $("#srcSearchQ").value.trim();
  const box = $("#srcExtraOut");
  if (!q) { box.innerHTML = `<div class="empty">先输入关键字</div>`; return; }
  box.innerHTML = `<div class="loading mono">SEARCHING …</div>`;
  try {
    const cs = collectSource();
    const path = "/api/source/search?q=" + encodeURIComponent(q) +
      "&type=" + encodeURIComponent(cs.type) +
      "&base_url=" + encodeURIComponent(cs.base_url);
    const resp = await fetch(path);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
    box.innerHTML = renderCodeButtons(data.results || [], "SEARCH " + q.toUpperCase());
  } catch (e) { box.innerHTML = `<div class="empty">搜索失败:${esc(e.message)}(需先选远程源并保存/测试)</div>`; }
}
async function fetchMarkets() {
  const box = $("#srcExtraOut");
  box.innerHTML = `<div class="loading mono">LOADING MARKETS …</div>`;
  try {
    const cs = collectSource();
    const resp = await fetch("/api/source/markets?type=" + encodeURIComponent(cs.type) +
      "&base_url=" + encodeURIComponent(cs.base_url));
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
    let html = renderCodeButtons(data.headlines || [], "HEADLINES 热门");
    for (const [k, rows] of Object.entries(data.markets || {}))
      html += renderCodeButtons(rows, k.toUpperCase());
    box.innerHTML = html;
  } catch (e) { box.innerHTML = `<div class="empty">拉取失败:${esc(e.message)}</div>`; }
}
async function previewCustom() {
  const out = $("#customOut");
  out.textContent = "试运行中 …";
  try {
    const codes = $("#paramForm").elements.namedItem("codes").value;
    const r = await apiPost("/api/strategies/preview",
      {code: $("#customCode").value, name: $("#customName").value.trim(), codes});
    out.textContent = r.ok
      ? `OK 策略 ${r.strategy} · 末日信号 ${r.n_signals} 条\n` +
        r.signals.map((s) => `${s.signal_date} ${s.action} ${s.code} ${s.reason}`).join("\n")
      : "失败:" + (r.error || "未知错误");
  } catch (e) { out.textContent = "失败:" + e.message; }
}
async function saveCustom() {
  const name = $("#customName").value.trim() || "custom";
  const saved = await saveSettings(
    {strategy: {name, custom_name: $("#customName").value.trim(),
                custom_code: $("#customCode").value}}, $("#customOut"));
  if (saved) {
    $("#customOut").textContent = `已保存为当前策略:${name}。点下方 RUN <GO> 即用它回测。`;
    await load();
  }
}
async function testBroker() {
  const out = $("#brokerOut");
  out.textContent = "只读测试中(现金+持仓)…";
  try {
    const r = await apiPost("/api/broker/test",
      {name: $("#brokerSelect").value, credentials: collectBrokerCreds()});
    out.textContent = (r.ok ? "OK · " : "失败 · ") + JSON.stringify(r, null, 1).slice(0, 1200);
  } catch (e) { out.textContent = "失败:" + e.message; }
}
async function placeOrder() {
  const out = $("#brokerOut");
  const body = {code: $("#ordCode").value.trim(), side: $("#ordSide").value,
    shares: parseFloat($("#ordShares").value), confirm: $("#ordConfirm").value.trim()};
  const px = parseFloat($("#ordPrice").value);
  if (!isNaN(px)) body.price = px;
  if (body.confirm !== "LIVE") { out.textContent = "下单被拦截:确认框需输入 LIVE"; return; }
  out.textContent = "下单中 …";
  try {
    const r = await apiPost("/api/broker/order", body);
    out.textContent = JSON.stringify(r, null, 1);
  } catch (e) { out.textContent = "下单失败:" + e.message; }
}
function fillForm(p) {
  const f = $("#paramForm");
  for (const [k, v] of Object.entries(p)) {
    const el = f.elements.namedItem(k);
    if (el) el.value = Array.isArray(v) ? v.join(",") : v;
  }
}
async function load(params) {
  if (state.inflight) return;
  state.inflight = true;
  showError("");
  try {
    const resp = await fetch("/api/backtest", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(params || paramsFromForm())});
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(body.error || ("HTTP " + resp.status));
    state.data = body;
    if (!body.instruments.some((i) => i.code === state.selected))
      state.selected = body.instruments[0]?.code || null;
    fillForm(body.params);
    renderAll();
  } catch (e) {
    showError(e.message);
  } finally {
    state.inflight = false;
  }
}

/* ---------- wiring ---------- */
document.querySelectorAll(".fn-btn").forEach((el) =>
  el.addEventListener("click", () => setPage(el.dataset.page)));
$("#goBtn").addEventListener("click", () => runCommand($("#cmdInput").value));
$("#cmdInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") runCommand(e.target.value);
});
$("#cancelBtn").addEventListener("click", () => setPage("top"));
$("#detailGoTrades").addEventListener("click", () => setPage("trades"));
$("#paramForm").addEventListener("submit", (e) => { e.preventDefault(); load(); });
$("#srcTestBtn").addEventListener("click", testSource);
$("#srcSearchBtn").addEventListener("click", searchSource);
$("#srcSearchQ").addEventListener("keydown", (e) => { if (e.key === "Enter") searchSource(); });
$("#srcMarketsBtn").addEventListener("click", fetchMarkets);
$("#srcExtraOut").addEventListener("click", (e) => {
  const b = e.target.closest("[data-code]");
  if (b) addCodeToUniverse(b.dataset.code);
});
$("#stratSelect").addEventListener("change", renderStratParams);
$("#customPreviewBtn").addEventListener("click", previewCustom);
$("#customSaveBtn").addEventListener("click", saveCustom);
$("#brokerSelect").addEventListener("change", renderBrokerCreds);
$("#brokerSaveBtn").addEventListener("click", () =>
  saveSettings({broker: {name: $("#brokerSelect").value,
    enabled: $("#brokerEnabled").checked, live: $("#brokerLive").checked,
    credentials: collectBrokerCreds()}}, $("#brokerOut")));
$("#brokerTestBtn").addEventListener("click", testBroker);
$("#brokerClearBtn").addEventListener("click", () =>
  saveSettings({broker: {_clear_credentials: true}}, $("#brokerOut")));
$("#ordBtn").addEventListener("click", placeOrder);
$("#settingsSaveBtn").addEventListener("click", saveAllSettings);
$("#predModelsBtn").addEventListener("click", async () => {
  const out = $("#predOut"); out.textContent = "拉取模型列表中 …";
  try {
    const r = await (await fetch("/api/predict/models")).json();
    out.textContent = r.ok ? (r.models || []).map((m) => `${m.id} · ${m.description || ""}`).join("\n")
      : "失败:" + (r.error || "未知错误");
  } catch (e) { out.textContent = "失败:" + e.message; }
});
$("#predBalanceBtn").addEventListener("click", async () => {
  const out = $("#predOut"); out.textContent = "查余额中 …";
  try {
    const r = await apiPost("/api/predict/balance", {});
    out.textContent = r.ok ? JSON.stringify(r.balance, null, 1) : "失败:" + (r.error || "");
  } catch (e) { out.textContent = "失败:" + e.message; }
});
$("#predSnapBtn").addEventListener("click", () =>
  callPredict($("#paramForm").elements.namedItem("codes").value.split(",")
    .map((s) => s.trim()).filter(Boolean), $("#predOut")));
$("#detailPredBtn").addEventListener("click", () =>
  callPredict([state.selected || chosen()?.code].filter(Boolean), $("#detailPredOut")));
$("#detailLocalBtn").addEventListener("click", () =>
  callLocal(state.selected || chosen()?.code, $("#detailPredOut")));
$("#localTestBtn").addEventListener("click", () => {
  const code = $("#paramForm").elements.namedItem("codes").value.split(",")[0]?.trim();
  callLocal(code, $("#predOut"));
});
setInterval(() => { $("#clock").textContent = new Date().toLocaleTimeString("en-GB"); }, 1000);
$("#clock").textContent = new Date().toLocaleTimeString("en-GB");

(async () => {
  try {
    const meta = await (await fetch("/api/meta")).json();
    state.meta = meta;
    if (meta.defaults) fillForm(meta.defaults);
    populateStratSelect();
  } catch (_) { /* defaults already in the form */ }
  try {
    const settings = await (await fetch("/api/settings")).json();
    showSettings(settings);
  } catch (_) { /* in-memory defaults */ }
  await load();  // uses form + SYS settings (source/strategy/broker-independent)
})();
