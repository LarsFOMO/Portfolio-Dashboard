/* Portfolio-Analyse – Frontend */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const LS_KEY = "sc-analyse-last";

// ------------------------------------------------------------------ Formatierung
const nf0 = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const isNum = (x) => typeof x === "number" && isFinite(x);
const eur = (x, sign = false) => !isNum(x) ? "–" : (sign && x > 0 ? "+" : "") + (Math.abs(x) < 100 ? nf2 : nf0).format(x).replace("-", "−") + " €";
const pct = (x, d = 1, sign = false) => !isNum(x) ? "–" : (sign && x > 0 ? "+" : "") + (x * 100).toFixed(d).replace(".", ",").replace("-", "−") + " %";
const pp = (x, d = 1) => !isNum(x) ? "–" : (x > 0 ? "+" : "") + (x * 100).toFixed(d).replace(".", ",").replace("-", "−") + " Pkt.";
const num = (x, d = 2) => !isNum(x) ? "–" : x.toFixed(d).replace(".", ",").replace("-", "−");
const int = (x) => !isNum(x) ? "–" : nf0.format(x);
const dde = (s) => { if (!s) return "–"; const [y, m, d] = String(s).slice(0, 10).split("-"); return d ? `${d}.${m}.${y}` : s; };
const tone = (x) => !isNum(x) || Math.abs(x) < 1e-9 ? "" : x > 0 ? "good" : "bad";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

// ------------------------------------------------------------------ Serien (Farbe folgt der Entität, feste Reihenfolge)
const SERIES_META = [
  { key: "port", short: "Mein Depot", color: "--s1" },
  { key: "msci", short: "MSCI World", color: "--s2" },
  { key: "sp500", short: "S&P 500", color: "--s3" },
  { key: "nasdaq100", short: "Nasdaq-100", color: "--s4" },
  { key: "acwi", short: "MSCI ACWI", color: "--s5" },
  { key: "em", short: "MSCI EM", color: "--s6" },
  { key: "dax", short: "DAX", color: "--s7" },
  { key: "stoxx50", short: "Euro Stoxx 50", color: "--s8" },
];
let R = null;                 // Analyse-Ergebnis
let SER = [];                 // verfügbare Serien mit Index-Daten
const state = {
  visible: new Set(["port", "msci", "sp500"]), range: "max", tab: "overview", rendered: new Set(),
  rel: { bench: "msci", mode: "cum", sens: 0.03, agg: "month" },  // Über-/Unterperformance-Ansicht
};
const charts = [];

function buildSeries() {
  const s = R.series;
  SER = [];
  for (const m of SERIES_META) {
    let data = null, name = m.short;
    if (m.key === "port") data = s.twr;
    else if (m.key === "msci") { data = s.bench_twr; name = "MSCI World"; }
    else data = s.extra && s.extra[m.key];
    if (data && data.some(isNum)) {
      const full = m.key === "port" ? "Dein Depot (zeitgewichtet)" : m.key === "msci" ? (R.benchmark?.name || "MSCI World") : (R.benchmarks_extra?.[m.key]?.name || name);
      SER.push({ ...m, name, full, data });
    }
  }
}
const col = (m) => css(m.color);

// ------------------------------------------------------------------ Statistik
function weekday(dstr) { return new Date(dstr + "T12:00:00Z").getUTCDay(); }
function dailyReturns(idx, dates, i0 = 0) {
  const out = new Array(idx.length).fill(null);
  for (let i = Math.max(1, i0 + 1); i < idx.length; i++) {
    const wd = weekday(dates[i]);
    if (wd === 0 || wd === 6) continue;
    let j = i - 1;
    if (isNum(idx[i]) && isNum(idx[j]) && idx[j] > 0) out[i] = idx[i] / idx[j] - 1;
  }
  return out;
}
const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
const std = (a) => { const m = mean(a); return Math.sqrt(a.reduce((x, y) => x + (y - m) ** 2, 0) / (a.length - 1)); };

function seriesStats(ser, i0, i1) {
  const d = R.series.dates, rf = R.risk?.rf ?? 0.02;
  const idx = ser.data;
  let a = i0; while (a <= i1 && !isNum(idx[a])) a++;
  if (a >= i1 || !isNum(idx[i1])) return null;
  const tot = idx[i1] / idx[a] - 1;
  const days = (new Date(d[i1]) - new Date(d[a])) / 864e5;
  const ann = days >= 30 ? Math.pow(1 + tot, 365 / days) - 1 : null;
  const rets = dailyReturns(idx, d, a).slice(a, i1 + 1).filter(isNum);
  const vol = rets.length > 10 ? std(rets) * Math.sqrt(252) : null;
  const down = rets.filter((x) => x < 0);
  const dvol = down.length > 5 ? Math.sqrt(down.reduce((x, y) => x + y * y, 0) / rets.length) * Math.sqrt(252) : null;
  let peak = -Infinity, mdd = 0;
  for (let i = a; i <= i1; i++) if (isNum(idx[i])) { peak = Math.max(peak, idx[i]); mdd = Math.min(mdd, idx[i] / peak - 1); }
  const cur = idx[i1] / peak - 1;
  return {
    tot, ann, vol, mdd, cur, days,
    sharpe: ann != null && vol ? (ann - rf) / vol : null,
    sortino: ann != null && dvol ? (ann - rf) / dvol : null,
    calmar: ann != null && mdd < 0 ? ann / -mdd : null,
    best: rets.length ? Math.max(...rets) : null, worst: rets.length ? Math.min(...rets) : null,
    posDays: rets.length ? rets.filter((x) => x > 0).length / rets.length : null,
  };
}
function relStats(port, bench, i0, i1) {
  const d = R.series.dates, rf = R.risk?.rf ?? 0.02;
  const rp = dailyReturns(port.data, d, i0), rb = dailyReturns(bench.data, d, i0);
  const P = [], B = [];
  for (let i = i0; i <= i1; i++) if (isNum(rp[i]) && isNum(rb[i])) { P.push(rp[i]); B.push(rb[i]); }
  if (P.length < 20) return null;
  const mp = mean(P), mb = mean(B);
  let cov = 0, vp = 0, vb = 0, te = [];
  for (let k = 0; k < P.length; k++) { cov += (P[k] - mp) * (B[k] - mb); vp += (P[k] - mp) ** 2; vb += (B[k] - mb) ** 2; te.push(P[k] - B[k]); }
  const beta = cov / vb, corr = cov / Math.sqrt(vp * vb);
  const sp = seriesStats(port, i0, i1), sb = seriesStats(bench, i0, i1);
  const alpha = sp?.ann != null && sb?.ann != null ? sp.ann - (rf + beta * (sb.ann - rf)) : null;
  const tErr = std(te) * Math.sqrt(252);
  const ir = sp?.ann != null && sb?.ann != null && tErr ? (sp.ann - sb.ann) / tErr : null;
  let upP = 1, upB = 1, dnP = 1, dnB = 1, nu = 0, nd = 0;
  for (let k = 0; k < P.length; k++) {
    if (B[k] > 0) { upP *= 1 + P[k]; upB *= 1 + B[k]; nu++; } else if (B[k] < 0) { dnP *= 1 + P[k]; dnB *= 1 + B[k]; nd++; }
  }
  const upCap = nu ? (Math.pow(upP, 1 / nu) - 1) / (Math.pow(upB, 1 / nu) - 1) : null;
  const dnCap = nd ? (Math.pow(dnP, 1 / nd) - 1) / (Math.pow(dnB, 1 / nd) - 1) : null;
  const beatDays = P.filter((x, k) => x > B[k]).length / P.length;
  return { beta, corr, alpha, te: tErr, ir, upCap, dnCap, beatDays };
}
/** Dieselben Ein-/Auszahlungen am selben Tag in den Index gesteckt. */
function sameFlows(ser) {
  const s = R.series, n = s.dates.length, ni = s.net_invested, idx = ser.data;
  const out = new Array(n).fill(null);
  let sh = 0, prev = 0, last = null;
  for (let i = 0; i < n; i++) {
    const flow = (ni[i] ?? prev) - prev; prev = ni[i] ?? prev;
    const px = idx[i];
    if (isNum(px) && px > 0) {
      last = px;
      if (flow > 0) sh += flow / px;
      else if (flow < 0) sh = Math.max(0, sh + flow / px);
    } else if (flow > 0 && last) sh += flow / last;
    out[i] = last ? sh * last : (Math.abs(flow) > 0 ? flow : null);
  }
  return out;
}
function rangeStart(range) {
  const d = R.series.dates, n = d.length, last = new Date(d[n - 1]);
  const first = R.series.twr.findIndex(isNum);
  let target;
  if (range === "max") return first;
  if (range === "ytd") target = new Date(Date.UTC(last.getUTCFullYear() - 1, 11, 31));
  else { const yrs = { "1y": 1, "3y": 3, "6m": 0.5 }[range]; target = new Date(last.getTime() - yrs * 365.25 * 864e5); }
  const t = target.toISOString().slice(0, 10);
  let i = d.findIndex((x) => x >= t);
  return Math.max(first, i < 0 ? first : i);
}

// ------------------------------------------------------------------ Chart-Basis
function baseOpts({ yFmt = (v) => v, legend = false, stacked = false, xTime = true, zero = false } = {}) {
  const grid = css("--grid"), muted = css("--text-muted"), sec = css("--text-secondary");
  return {
    responsive: true, maintainAspectRatio: false, animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: legend, position: "top", align: "start", labels: { color: sec, boxWidth: 10, boxHeight: 10, usePointStyle: false, font: { size: 12 } } },
      tooltip: {
        backgroundColor: css("--surface-1"), titleColor: css("--text-primary"), bodyColor: css("--text-secondary"),
        borderColor: css("--border"), borderWidth: 1, padding: 10, boxPadding: 4, usePointStyle: true,
        callbacks: {
          title: (it) => it.length ? (xTime ? dde(it[0].label) : it[0].label) : "",
          label: (c) => ` ${c.dataset.label}: ${yFmt(c.parsed.y)}`,
        },
        itemSort: (a, b) => (b.parsed.y ?? -Infinity) - (a.parsed.y ?? -Infinity),
      },
    },
    scales: {
      x: {
        stacked, grid: { display: false }, border: { color: grid },
        ticks: { color: muted, maxRotation: 0, autoSkip: true, maxTicksLimit: 8, font: { size: 11 },
          callback(v) { const l = this.getLabelForValue(v); return xTime && /^\d{4}-\d{2}-\d{2}$/.test(l) ? l.slice(5, 7) + "/" + l.slice(2, 4) : l; } },
      },
      y: {
        stacked, beginAtZero: zero, grid: { color: grid }, border: { display: false },
        ticks: { color: muted, font: { size: 11 }, callback: (v) => yFmt(v), maxTicksLimit: 6 },
      },
    },
  };
}
const crosshair = {
  id: "crosshair",
  afterDraw(chart) {
    const a = chart.tooltip?.getActiveElements?.();
    if (!a || !a.length || chart.config.type !== "line") return;
    const x = a[0].element.x, { top, bottom } = chart.chartArea, ctx = chart.ctx;
    ctx.save(); ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom);
    ctx.lineWidth = 1; ctx.strokeStyle = css("--text-muted"); ctx.setLineDash([3, 3]); ctx.stroke(); ctx.restore();
  },
};
const zeroLine = {
  id: "zeroLine",
  beforeDatasetsDraw(chart) {
    const y = chart.scales.y; if (!y || y.min > 0 || y.max < 0) return;
    const py = y.getPixelForValue(0), { left, right } = chart.chartArea, ctx = chart.ctx;
    ctx.save(); ctx.beginPath(); ctx.moveTo(left, py); ctx.lineTo(right, py); ctx.lineWidth = 1; ctx.strokeStyle = css("--text-muted"); ctx.stroke(); ctx.restore();
  },
};
function mkChart(canvas, cfg) {
  const c = new Chart(canvas, { ...cfg, plugins: [crosshair, zeroLine, ...(cfg.plugins || [])] });
  charts.push(c);
  return c;
}
function line(label, data, color, extra = {}) {
  return { label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, pointHoverBorderWidth: 2, pointHoverBorderColor: css("--surface-1"), tension: 0, spanGaps: true, ...extra };
}
function bar(label, data, color, extra = {}) {
  return { label, data, backgroundColor: color, borderRadius: 4, borderSkipped: "start", borderColor: css("--surface-1"), borderWidth: 0, maxBarThickness: 28, categoryPercentage: 0.8, barPercentage: 0.9, ...extra };
}
function canvasIn(el, cls = "") { const w = document.createElement("div"); w.className = "chart " + cls; const c = document.createElement("canvas"); w.appendChild(c); el.appendChild(w); return c; }

// ------------------------------------------------------------------ HTML-Bausteine
const kpi = (l, v, s = "", t = "") => `<div class="kpi"><div class="l">${l}</div><div class="v ${t}">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`;
function card(title, desc = "", extraHead = "") {
  const el = document.createElement("div"); el.className = "card";
  el.innerHTML = `<header><h3>${title}</h3>${extraHead}</header>${desc ? `<p class="desc">${desc}</p>` : ""}`;
  return el;
}
function grid(cls, ...children) { const g = document.createElement("div"); g.className = "grid " + cls; children.forEach((c) => g.appendChild(c)); return g; }
function html(s) { const t = document.createElement("template"); t.innerHTML = s.trim(); return t.content.firstElementChild; }
const sw = (c) => `<span class="sw" style="background:${c}"></span>`;

/** Sortierbare Tabelle. cols: {k, label, fmt(v,row), cls(v,row), l (links), sort:false} */
function table(cols, rows, { sortKey = null, desc = true, maxRows = 0, rowCls = null } = {}) {
  const wrap = document.createElement("div"); wrap.className = "tw";
  let key = sortKey, dsc = desc;
  function render() {
    let rs = rows.slice();
    if (key) {
      const c = cols.find((x) => x.k === key);
      const val = c.sortVal || ((r) => r[key]);
      rs.sort((a, b) => { const x = val(a), y = val(b); if (x == null) return 1; if (y == null) return -1; return (x < y ? -1 : x > y ? 1 : 0) * (dsc ? -1 : 1); });
    }
    if (maxRows) rs = rs.slice(0, maxRows);
    wrap.innerHTML = `<table><thead><tr>${cols.map((c) => `<th class="${c.l ? "l" : ""} ${c.sort === false ? "" : "sortable"}" data-k="${c.k}">${c.label}${key === c.k ? (dsc ? " ↓" : " ↑") : ""}</th>`).join("")}</tr></thead>
      <tbody>${rs.map((r) => `<tr class="${rowCls ? rowCls(r) : ""}">${cols.map((c) => { const v = r[c.k]; return `<td class="${c.l ? "l" : ""} ${c.cls ? c.cls(v, r) : ""}">${c.fmt ? c.fmt(v, r) : esc(v)}</td>`; }).join("")}</tr>`).join("")}</tbody></table>`;
    wrap.querySelectorAll("th.sortable").forEach((th) => th.addEventListener("click", () => {
      const k = th.dataset.k; if (key === k) dsc = !dsc; else { key = k; dsc = true; } render();
    }));
  }
  render();
  return wrap;
}

// ------------------------------------------------------------------ Tabs
const TABS = [
  ["overview", "Übersicht", renderOverview],
  ["bench", "Index-Vergleich", renderBench],
  ["returns", "Rendite & Verlauf", renderReturns],
  ["risk", "Risiko", renderRisk],
  ["positions", "Positionen", renderPositions],
  ["timing", "Timing & Handel", renderTiming],
  ["income", "Dividenden & Kosten", renderIncome],
  ["notes", "Hinweise", renderNotes],
];
function setupTabs() {
  const nav = $("#tabs"), panes = $("#panes");
  nav.innerHTML = ""; panes.innerHTML = "";
  for (const [id, label] of TABS) {
    const b = html(`<button class="tab" role="tab" data-id="${id}">${label}</button>`);
    b.addEventListener("click", () => showTab(id));
    nav.appendChild(b);
    const p = document.createElement("div"); p.className = "pane hidden"; p.id = "pane-" + id; panes.appendChild(p);
  }
}
function showTab(id) {
  state.tab = id;
  document.querySelectorAll(".tab").forEach((b) => b.setAttribute("aria-selected", b.dataset.id === id));
  document.querySelectorAll("#panes > .pane").forEach((p) => p.classList.toggle("hidden", p.id !== "pane-" + id));
  if (!state.rendered.has(id)) {
    state.rendered.add(id);
    const p = $("#pane-" + id); p.innerHTML = "";
    TABS.find((t) => t[0] === id)[2](p);
  }
  history.replaceState(null, "", "#" + id);
}
function rerenderAll() {
  charts.splice(0).forEach((c) => c.destroy());
  state.rendered.clear();
  document.querySelectorAll("#panes > .pane").forEach((p) => (p.innerHTML = ""));
  showTab(state.tab);
}

// ================================================================== 1. Übersicht
function renderOverview(p) {
  const k = R.kpis, port = SER[0], msci = SER.find((s) => s.key === "msci");
  const hero = card("Gesamtergebnis", `${dde(R.first)} bis ${dde(R.as_of)} · ${int(k.span_days)} Tage · ${int(R.transactions)} Transaktionen`);
  hero.insertAdjacentHTML("beforeend", `<div class="hero">
      <div><div class="muted">Depotwert</div><div class="big">${eur(k.value)}</div></div>
      <div><div class="muted">Gewinn gesamt</div><div class="big ${tone(k.profit)}">${eur(k.profit, true)}</div></div>
      <div><div class="muted">Zeitgewichtete Rendite p. a.</div><div class="big ${tone(k.twr_ann)}">${pct(k.twr_ann, 1, true)}</div></div>
      <div><div class="muted">vs. MSCI World p. a.</div><div class="big ${tone(k.excess_ann)}">${pp(k.excess_ann)}</div></div>
    </div>`);
  p.appendChild(hero);

  p.appendChild(html(`<div class="kpis">
    ${kpi("Netto investiert", eur(k.net_invested), `${eur(k.external_in)} gekauft · ${eur(k.proceeds)} verkauft`)}
    ${kpi("Rendite gesamt (TWR)", pct(k.twr, 1, true), `MSCI World ${pct(k.bench_twr, 1, true)}`, tone(k.twr))}
    ${kpi("Geldgewichtet (XIRR) p. a.", pct(k.irr, 1, true), `MSCI World gleiche Käufe ${pct(k.bench_irr, 1, true)}`, tone(k.irr))}
    ${kpi("Gleiche Käufe im MSCI World", eur(k.benchmark_value), `Differenz ${eur(k.timing_gap, true)}`, "")}
    ${kpi("Dividenden (brutto)", eur(k.dividends), `netto ${eur(k.dividends_net)}`)}
    ${kpi("Kosten", eur(k.fees + (k.account_fees || 0) + k.trade_tax), `Order ${eur(k.fees)} · Kontoentgelt ${eur(k.account_fees)}`)}
    ${kpi("Gewinn nach allen Kosten", eur(k.profit_net, true), `Gewinn gesamt minus Kontoentgelte ${eur(k.account_fees)}`, tone(k.profit_net))}
    ${kpi("Max. Drawdown", pct(k.max_drawdown), `aktuell ${pct(k.current_drawdown)}`, "bad")}
    ${kpi("Volatilität p. a.", pct(k.vol_ann), `Sharpe ${num(k.sharpe)} · Beta ${num(k.beta)}`)}
    ${kpi("Monate besser als MSCI World", `${k.beat_months} / ${k.months}`, `${pct(k.beat_months / k.months, 0)} der Monate`)}
    ${kpi("Konzentration Top 5", pct(k.top5, 0), `effektiv ${num(R.allocation?.effective_n, 1)} Positionen`)}
  </div>`));

  // Ranking aller Indizes seit Start
  const i1 = R.series.dates.length - 1, i0 = rangeStart("max");
  const rank = SER.map((s) => ({ s, st: seriesStats(s, i0, i1) })).filter((x) => x.st).sort((a, b) => b.st.ann - a.st.ann);
  const rc = card("Rangliste seit Start", "Zeitgewichtete Rendite p. a. – unabhängig davon, wann und wie viel du eingezahlt hast.");
  const maxAbs = Math.max(...rank.map((x) => Math.abs(x.st.ann)));
  rc.appendChild(html(`<div class="tw"><table><thead><tr><th>#</th><th class="l">Depot / Index</th><th>p. a.</th><th class="l"></th><th>gesamt</th></tr></thead><tbody>${rank.map((x, i) => `
     <tr class="${x.s.key === "port" ? "me" : ""}"><td>${i + 1}</td><td class="l">${sw(col(x.s))}${esc(x.s.name)}</td><td class="${tone(x.st.ann)}">${pct(x.st.ann, 1, true)}</td>
     <td class="l" style="width:40%"><span class="bar-in" style="width:${Math.max(2, (Math.abs(x.st.ann) / maxAbs) * 100)}%;background:${col(x.s)}"></span></td><td>${pct(x.st.tot, 1, true)}</td></tr>`).join("")}</tbody></table></div>`));

  const vc = card("Depotwert vs. eingezahltes Kapital", "Depotwert, netto investiertes Geld und derselbe Geldfluss im MSCI World.");
  const s = R.series;
  mkChart(canvasIn(vc), {
    type: "line",
    data: { labels: s.dates, datasets: [
      line("Depotwert", s.value, col(port)),
      line("Netto investiert", s.net_invested, css("--text-muted"), { borderDash: [5, 4], borderWidth: 1.5 }),
      ...(msci ? [line("Gleiche Käufe im MSCI World", s.benchmark_value, col(msci))] : []),
    ] },
    options: baseOpts({ yFmt: eur, legend: true }),
  });
  p.appendChild(grid("g2", vc, rc));

  // Abgleich mit der Scalable-App (dort: "Portfolio" ohne Krypto, "+x %" = Kursgewinn offener Positionen)
  const hold = R.holdings || [];
  const isCrypto = (h) => h.bucket === "Krypto";
  const sec = hold.filter((h) => !isCrypto(h)), cry = hold.filter(isCrypto);
  const sum = (a, k) => a.reduce((x, h) => x + (h[k] || 0), 0);
  const secVal = sum(sec, "value"), secCost = sum(sec, "cost"), secUnr = sum(sec, "unrealized");
  const realized = sum(hold, "realized") + sum(R.closed || [], "realized");
  const ac = card("Abgleich mit der Scalable-App", `Bewertet mit Schlusskursen vom ${dde(R.as_of)}. Die App rechnet mit Live-Kursen, kleine Abweichungen (unter 1 % je Position) sind normal.`);
  ac.appendChild(html(`<div class="tw"><table><tbody>
    <tr><td>Wertpapiere ohne Krypto <span class="muted">= „Portfolio“ in der App</span></td><td><b>${eur(secVal)}</b></td></tr>
    <tr><td>Krypto <span class="muted">(in der App separat)</span></td><td>${eur(sum(cry, "value"))}</td></tr>
    <tr><td>Kursgewinn offener Wertpapiere <span class="muted">≈ „+x %“ neben „Portfolio“</span></td><td class="${tone(secUnr)}">${eur(secUnr, true)} (${pct(secCost ? secUnr / secCost : null, 2, true)})</td></tr>
    <tr><td>+ realisierte Gewinne/Verluste</td><td class="${tone(realized)}">${eur(realized, true)}</td></tr>
    <tr><td>+ Dividenden netto, Kryptokursgewinn, − Ordergebühren</td><td>${eur((k.profit_securities ?? k.profit) - secUnr - realized, true)}</td></tr>
    <tr><td>+ Zinsen auf das Guthaben <span class="muted">(netto)</span></td><td class="${tone(k.interest)}">${eur(k.interest || 0, true)}</td></tr>
    <tr><td>+ Steuererstattungen${k.other_taxes ? " − sonstige Steuern" : ""}</td><td class="${tone(k.tax_refunds - (k.other_taxes || 0))}">${eur(k.tax_refunds - (k.other_taxes || 0), true)}</td></tr>
    <tr><td><b>= Gewinn gesamt</b> <span class="muted">≈ „seit Kauf“ in der App</span></td><td class="${tone(k.profit)}"><b>${eur(k.profit, true)}</b></td></tr>
    <tr><td>− Kontoentgelte <span class="muted">(PRIME+, zieht die App nicht ab)</span></td><td class="bad">${eur(-(k.account_fees || 0), true)}</td></tr>
  </tbody></table></div>`));
  ac.insertAdjacentHTML("beforeend", `<p class="desc" style="margin-top:10px">Das Guthaben selbst zählt nicht zum Depotwert, seine Zinsen aber zum Gewinn – so rechnet auch die App. Unterschiede zu „seit Kauf“ kommen von den Kursen (hier Schlusskurse, in der App Spätkurse). Nach einer Fondsfusion setzt die App den Einstand neu an; hier zählt der ursprüngliche Kaufpreis, damit die Rendite seit dem Kauf stimmt.</p>`);
  p.appendChild(ac);

  const ic = card("Wichtigste Erkenntnisse");
  ic.appendChild(html(`<div class="insights">${(R.insights || []).map((i) => `<div class="ins ${i.tone}"><span class="tag ${i.tone === "good" ? "good" : i.tone === "bad" ? "bad" : "muted"}">${i.tone === "good" ? "✓ positiv" : i.tone === "bad" ? "✕ kritisch" : "• Info"}</span><b>${esc(i.title)}</b><p>${esc(i.text)}</p></div>`).join("")}</div>`));
  p.appendChild(ic);
}

// ================================================================== 2. Index-Vergleich
function benchControls(onChange) {
  const el = html(`<div class="filters"><div class="chips"></div><div class="seg"></div></div>`);
  const chips = $(".chips", el), seg = $(".seg", el);
  for (const s of SER) {
    const c = html(`<span class="chip" role="button" tabindex="0" aria-pressed="${state.visible.has(s.key)}" title="${esc(s.full)}">${sw(col(s))}${esc(s.name)}</span>`);
    const toggle = () => { state.visible.has(s.key) ? state.visible.delete(s.key) : state.visible.add(s.key); c.setAttribute("aria-pressed", state.visible.has(s.key)); onChange(); };
    c.addEventListener("click", toggle); c.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    chips.appendChild(c);
  }
  for (const [k, l] of [["6m", "6M"], ["ytd", "YTD"], ["1y", "1J"], ["3y", "3J"], ["max", "Max"]]) {
    const b = html(`<button type="button" aria-pressed="${state.range === k}">${l}</button>`);
    b.addEventListener("click", () => { state.range = k; seg.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b)); onChange(); });
    seg.appendChild(b);
  }
  return el;
}
function renderBench(p) {
  const ctrl = card("Vergleichsindizes & Zeitraum", "Alle Indizes als thesaurierende ETFs in Euro (Total Return). Zeitraum gilt für Chart und Kennzahlen.");
  p.appendChild(ctrl);
  const body = document.createElement("div"); body.className = "stack";
  p.appendChild(body);
  const draw = () => {
    charts.filter((c) => body.contains(c.canvas)).forEach((c) => { c.destroy(); charts.splice(charts.indexOf(c), 1); });
    body.innerHTML = "";
    drawBench(body);
  };
  ctrl.appendChild(benchControls(draw));
  draw();
}
function drawBench(p) {
  const s = R.series, n = s.dates.length, i1 = n - 1, i0 = rangeStart(state.range);
  const vis = SER.filter((x) => state.visible.has(x.key));
  const port = SER[0];

  // Index-Chart (auf 0 % zum Start des Zeitraums)
  const c1 = card("Wertentwicklung im Vergleich", `Zeitgewichtet, ab ${dde(s.dates[i0])} auf 0 % normiert – zeigt die reine Anlage-Performance ohne Effekt deiner Ein- und Auszahlungen.`);
  const labels = s.dates.slice(i0);
  mkChart(canvasIn(c1, "lg"), {
    type: "line",
    data: { labels, datasets: vis.map((x) => { const b = x.data[i0] ?? x.data.slice(i0).find(isNum); return line(x.name, x.data.slice(i0).map((v) => isNum(v) && b ? v / b - 1 : null), col(x), x.key === "port" ? { borderWidth: 2.5 } : {}); }) },
    options: baseOpts({ yFmt: (v) => pct(v, 0, true), legend: true }),
  });
  p.appendChild(c1);

  // Über- und Unterperformance gegenüber einem Index
  const relRoot = document.createElement("div"); relRoot.className = "stack";
  p.appendChild(relRoot);
  renderRelPerf(relRoot, i0, i1);

  // Kennzahlen-Tabelle
  const rows = SER.map((x) => {
    const st = seriesStats(x, i0, i1); if (!st) return null;
    const rel = x.key === "port" ? null : relStats(port, x, i0, i1);
    return { key: x.key, name: x.name, color: col(x), ...st, ...(rel || {}), diff: x.key === "port" ? null : (seriesStats(port, i0, i1)?.ann ?? NaN) - st.ann };
  }).filter(Boolean);
  const c2 = card("Kennzahlen im Zeitraum", "Rendite, Risiko und risikobereinigte Kennzahlen. Beta, Korrelation, Alpha usw. beschreiben dein Depot relativ zum jeweiligen Index (auf Tagesbasis).");
  const P = (v) => pct(v, 1, true);
  c2.appendChild(table([
    { k: "name", label: "Depot / Index", l: true, fmt: (v, r) => sw(r.color) + esc(v), sortVal: (r) => r.name },
    { k: "tot", label: "Gesamt", fmt: P, cls: tone }, { k: "ann", label: "p. a.", fmt: P, cls: tone },
    { k: "diff", label: "Depot − Index p. a.", fmt: (v) => pp(v), cls: tone },
    { k: "vol", label: "Volatilität", fmt: (v) => pct(v) }, { k: "sharpe", label: "Sharpe", fmt: (v) => num(v) },
    { k: "sortino", label: "Sortino", fmt: (v) => num(v) }, { k: "mdd", label: "Max DD", fmt: (v) => pct(v), cls: () => "bad" },
    { k: "calmar", label: "Calmar", fmt: (v) => num(v) },
    { k: "beta", label: "Beta", fmt: (v) => num(v) }, { k: "corr", label: "Korrelation", fmt: (v) => num(v) },
    { k: "alpha", label: "Alpha p. a.", fmt: (v) => pp(v), cls: tone }, { k: "te", label: "Tracking Error", fmt: (v) => pct(v) },
    { k: "ir", label: "Info-Ratio", fmt: (v) => num(v), cls: tone },
    { k: "upCap", label: "Upside-Capture", fmt: (v) => pct(v, 0) }, { k: "dnCap", label: "Downside-Capture", fmt: (v) => pct(v, 0) },
    { k: "beatDays", label: "Tage besser", fmt: (v) => pct(v, 0) },
  ], rows, { sortKey: "ann", rowCls: (r) => (r.key === "port" ? "me" : "") }));
  p.appendChild(c2);

  // Gleiche Geldflüsse
  const wealth = s.wealth;
  const sims = SER.filter((x) => x.key !== "port").map((x) => ({ x, v: sameFlows(x) }));
  const c3 = card("Was wäre, wenn …", "Jeder Kauf und Verkauf wurde am selben Tag mit demselben Betrag in den Index gesteckt. Verglichen mit deinem Depotwert inkl. ausgezahlter Dividenden. Hier zählt neben der Auswahl auch, wann du wie viel gekauft hast.");
  mkChart(canvasIn(c3), {
    type: "line",
    data: { labels: s.dates.slice(i0), datasets: [
      line("Dein Depot inkl. Dividenden", wealth.slice(i0), col(port), { borderWidth: 2.5 }),
      ...sims.filter((y) => state.visible.has(y.x.key)).map((y) => line(y.x.name, y.v.slice(i0), col(y.x))),
      line("Netto investiert", s.net_invested.slice(i0), css("--text-muted"), { borderDash: [5, 4], borderWidth: 1.5 }),
    ] },
    options: baseOpts({ yFmt: eur, legend: true }),
  });
  const wEnd = wealth[i1], ni = s.net_invested[i1];
  const simRows = [{ key: "port", name: "Dein Depot", color: col(port), end: wEnd, gain: wEnd - ni, gap: 0 },
    ...sims.map((y) => ({ key: y.x.key, name: y.x.name, color: col(y.x), end: y.v[i1], gain: y.v[i1] - ni, gap: wEnd - y.v[i1] }))];
  c3.appendChild(table([
    { k: "name", label: "Anlage", l: true, fmt: (v, r) => sw(r.color) + esc(v) },
    { k: "end", label: "Wert heute", fmt: (v) => eur(v) }, { k: "gain", label: "Gewinn", fmt: (v) => eur(v, true), cls: tone },
    { k: "gap", label: "Dein Depot besser/schlechter um", fmt: (v, r) => (r.key === "port" ? "–" : eur(v, true)), cls: (v, r) => (r.key === "port" ? "" : tone(v)) },
  ], simRows, { sortKey: "end", rowCls: (r) => (r.key === "port" ? "me" : "") }));
  p.appendChild(c3);

  // Kalenderjahre & Zeiträume
  const yrs = R.yearly || [];
  const yv = (y, key) => key === "port" ? y.port : key === "msci" ? y.bench : y.extra?.[key];
  const c4 = card("Kalenderjahre", "Zeitgewichtete Rendite je Jahr (erstes und laufendes Jahr anteilig).");
  mkChart(canvasIn(c4), {
    type: "bar",
    data: { labels: yrs.map((y) => y.label), datasets: vis.map((x) => bar(x.name, yrs.map((y) => yv(y, x.key) ?? null), col(x))) },
    options: baseOpts({ yFmt: (v) => pct(v, 0, true), legend: true, xTime: false }),
  });
  c4.appendChild(table([{ k: "label", label: "Jahr", l: true, sort: false }, ...SER.map((x) => ({ k: x.key, label: x.name, fmt: (v) => pct(v, 1, true), cls: tone, sort: false }))],
    yrs.map((y) => Object.fromEntries([["label", y.label], ...SER.map((x) => [x.key, yv(y, x.key)])]))));
  const c5 = card("Rendite nach Zeitraum", "Bis zum letzten Kurstag, zeitgewichtet.");
  const per = R.periods || [];
  c5.appendChild(table([{ k: "label", label: "Zeitraum", l: true, sort: false }, ...SER.map((x) => ({ k: x.key, label: x.name, fmt: (v) => pct(v, 1, true), cls: tone, sort: false }))],
    per.map((q) => Object.fromEntries([["label", q.label], ...SER.map((x) => [x.key, x.key === "port" ? q.port : x.key === "msci" ? q.bench : q.extra?.[x.key]])]))));
  p.appendChild(grid("g2", c4, c5));

  // Rollierende 1-Jahres-Rendite aller sichtbaren Serien
  const c6 = card("Rollierende 12-Monats-Rendite", "Rendite der jeweils letzten 365 Tage für Depot und alle eingeblendeten Indizes.");
  const roll = (x) => s.dates.map((d, i) => { const j = i - 365; return j >= 0 && isNum(x.data[i]) && isNum(x.data[j]) ? x.data[i] / x.data[j] - 1 : null; }).slice(i0);
  mkChart(canvasIn(c6), { type: "line", data: { labels: s.dates.slice(i0), datasets: vis.map((x) => line(x.name, roll(x), col(x))) }, options: baseOpts({ yFmt: (v) => pct(v, 0, true), legend: true }) });
  p.appendChild(c6);
}

// ================================================================== Über-/Unterperformance
/**
 * Relative Stärke (Depot ÷ Index) in Phasen zerlegen (Zickzack): Eine neue Phase beginnt erst, wenn sich die
 * relative Stärke um mindestens `th` gegen die laufende Richtung bewegt. Liefert [{s, e, kind}] mit
 * kind 1 = Depot vorn, -1 = Index vorn, 0 = seitwärts (Bewegung unter th/2).
 */
function relPhases(rs, a, b, th) {
  const piv = [a];
  let dir = 0, hi = a, lo = a;
  for (let i = a + 1; i <= b; i++) {
    if (!isNum(rs[i])) continue;
    if (rs[i] > rs[hi]) hi = i;
    if (rs[i] < rs[lo]) lo = i;
    if (dir === 0) {
      if (rs[hi] / rs[a] - 1 >= th) {
        if (lo > a && lo < hi && 1 - rs[lo] / rs[a] >= th / 2) piv.push(lo);
        dir = 1; lo = i;
      } else if (1 - rs[lo] / rs[a] >= th) {
        if (hi > a && hi < lo && rs[hi] / rs[a] - 1 >= th / 2) piv.push(hi);
        dir = -1; hi = i;
      }
    } else if (dir === 1 && 1 - rs[i] / rs[hi] >= th) { piv.push(hi); dir = -1; lo = i; }
    else if (dir === -1 && rs[i] / rs[lo] - 1 >= th) { piv.push(lo); dir = 1; hi = i; }
  }
  if (piv[piv.length - 1] !== b) piv.push(b);
  const out = [];
  for (let k = 0; k + 1 < piv.length; k++) {
    const s0 = piv[k], e0 = piv[k + 1], r = rs[e0] / rs[s0] - 1;
    const kind = Math.abs(r) < th * 0.5 ? 0 : r > 0 ? 1 : -1;
    const prev = out[out.length - 1];
    if (prev && prev.kind === kind) prev.e = e0;
    else out.push({ s: s0, e: e0, kind });
  }
  return out;
}

/** Hintergrundbänder für die Phasen (hervorgehobene Phase kräftiger). */
const phaseBands = {
  id: "phaseBands",
  beforeDatasetsDraw(chart, _args, opts) {
    const ph = opts && opts.phases;
    if (!ph || !ph.length) return;
    const { top, bottom } = chart.chartArea, x = chart.scales.x, ctx = chart.ctx;
    ctx.save();
    ph.forEach((p, k) => {
      if (!p.kind) return;
      const x0 = x.getPixelForValue(p.s - opts.offset), x1 = x.getPixelForValue(p.e - opts.offset);
      ctx.fillStyle = css(p.kind > 0 ? "--div-pos" : "--div-neg") + (opts.hover === k ? "50" : "1c");
      ctx.fillRect(x0, top, Math.max(1, x1 - x0), bottom - top);
    });
    ctx.restore();
  },
};

function renderRelPerf(root, i0, i1) {
  charts.filter((c) => root.contains(c.canvas)).forEach((c) => { c.destroy(); charts.splice(charts.indexOf(c), 1); });
  root.innerHTML = "";
  const st = state.rel, d = R.series.dates, port = SER[0];
  const benches = SER.filter((x) => x.key !== "port");
  if (!benches.length) return;
  if (!benches.some((x) => x.key === st.bench)) st.bench = benches[0].key;
  const B = benches.find((x) => x.key === st.bench), P = port.data, X = B.data;
  let a = i0;
  while (a < i1 && !(isNum(P[a]) && isNum(X[a]))) a++;
  const redraw = () => renderRelPerf(root, i0, i1);

  // Relative Stärke und Differenzreihe der gewählten Ansicht
  const rs = d.map((_, i) => (isNum(P[i]) && isNum(X[i]) ? P[i] / X[i] : null));
  const win = { "3m": 91, "6m": 182, "12m": 365 }[st.mode];
  const winLabel = { "3m": "3 Monate", "6m": "6 Monate", "12m": "12 Monate" }[st.mode];
  const portRet = [], benchRet = [], diff = [];
  for (let i = a; i <= i1; i++) {
    const j = win ? i - win : a;
    const ok = j >= 0 && isNum(P[i]) && isNum(P[j]) && isNum(X[i]) && isNum(X[j]);
    const pr = ok ? P[i] / P[j] - 1 : null, br = ok ? X[i] / X[j] - 1 : null;
    portRet.push(pr); benchRet.push(br);
    diff.push(ok ? (win ? pr - br : rs[i] / rs[a] - 1) : null);
  }
  const phases = relPhases(rs, a, i1, st.sens);
  const rel = (ph) => rs[ph.e] / rs[ph.s] - 1;
  const days = (i, j) => Math.round((new Date(d[j]) - new Date(d[i])) / 864e5);
  const span = (ph) => `${dde(d[ph.s])} – ${dde(d[ph.e])}`;

  // ---- Karte mit Auswahl, Kennzahlen und Chart
  const c = card(`Über- und Unterperformance gegenüber ${esc(B.name)}`, win
    ? `Rendite der jeweils letzten ${winLabel}: Depot minus Index in Prozentpunkten. Über null war dein Depot in diesem Fenster vorn, darunter der Index.`
    : `Relativer Vorsprung seit ${dde(d[a])}: um wie viel dein Depot mehr (oder weniger) gewachsen ist als der Index. Steigt die Linie, schlägst du den Index gerade; fällt sie, liegt der Index vorn.`);
  const ctl = html(`<div class="filters" style="margin-bottom:12px"><div class="chips"></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><div class="seg" data-g="mode"></div><div class="seg" data-g="sens" title="Ab welcher relativen Gegenbewegung eine neue Phase beginnt"></div></div></div>`);
  for (const x of benches) {
    const chip = html(`<span class="chip" role="button" tabindex="0" aria-pressed="${x.key === st.bench}">${sw(col(x))}${esc(x.name)}</span>`);
    const pick = () => { st.bench = x.key; redraw(); };
    chip.addEventListener("click", pick);
    chip.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    $(".chips", ctl).appendChild(chip);
  }
  const seg = (g, opts) => opts.forEach(([v, l]) => {
    const b = html(`<button type="button" aria-pressed="${st[g] === v}">${l}</button>`);
    b.addEventListener("click", () => { st[g] = v; redraw(); });
    $(`.seg[data-g="${g}"]`, ctl).appendChild(b);
  });
  seg("mode", [["cum", "Kumuliert"], ["3m", "Rollierend 3M"], ["6m", "6M"], ["12m", "12M"]]);
  seg("sens", [[0.06, "Grob"], [0.03, "Mittel"], [0.015, "Fein"]]);
  c.appendChild(ctl);

  const total = rs[i1] / rs[a] - 1, pTot = P[i1] / P[a] - 1, bTot = X[i1] / X[a] - 1;
  let aheadDays = 0, behindDays = 0;
  phases.forEach((ph) => { if (ph.kind > 0) aheadDays += days(ph.s, ph.e); else if (ph.kind < 0) behindDays += days(ph.s, ph.e); });
  const up = phases.filter((x) => x.kind > 0), down = phases.filter((x) => x.kind < 0);
  const best = up.slice().sort((x, y) => rel(y) - rel(x))[0];
  const worst = down.slice().sort((x, y) => rel(x) - rel(y))[0];
  c.appendChild(html(`<div class="kpis" style="margin-bottom:14px">
    ${kpi("Relativer Vorsprung im Zeitraum", pct(total, 1, true), `Depot ${pct(pTot, 1, true)} · ${esc(B.name)} ${pct(bTot, 1, true)}`, tone(total))}
    ${kpi("Zeit in Outperformance", aheadDays + behindDays ? pct(aheadDays / (aheadDays + behindDays), 0) : "–", `${up.length} Phasen vorn · ${down.length} hinten`)}
    ${kpi("Stärkste Outperformance", best ? pct(rel(best), 1, true) : "–", best ? `${span(best)} (${days(best.s, best.e)} Tage)` : "keine Phase erkannt", best ? "good" : "")}
    ${kpi("Stärkste Underperformance", worst ? pct(rel(worst), 1, true) : "–", worst ? `${span(worst)} (${days(worst.s, worst.e)} Tage)` : "keine Phase erkannt", worst ? "bad" : "")}
  </div>`));

  const pos = css("--div-pos"), neg = css("--div-neg");
  const opts = baseOpts({ yFmt: (v) => (win ? pp(v, 0) : pct(v, 0, true)) });
  opts.plugins.phaseBands = { phases, offset: a, hover: null };
  opts.plugins.tooltip.itemSort = undefined;
  opts.plugins.tooltip.callbacks.label = (cx) => {
    const k = cx.dataIndex;
    const ph = phases.find((x) => a + k >= x.s && a + k <= x.e);
    return [
      ` ${win ? "Differenz" : "Vorsprung"}: ${win ? pp(cx.parsed.y, 1) : pct(cx.parsed.y, 1, true)}`,
      ` Depot: ${pct(portRet[k], 1, true)}`, ` ${B.name}: ${pct(benchRet[k], 1, true)}`,
      ...(ph && ph.kind ? [` Phase: ${ph.kind > 0 ? "vorn" : "hinten"} ${pct(rel(ph), 1, true)} (${span(ph)})`] : []),
    ];
  };
  const ch = mkChart(canvasIn(c, "lg"), {
    type: "line",
    data: {
      labels: d.slice(a, i1 + 1),
      datasets: [line(win ? "Depot − Index" : "Relativer Vorsprung", diff, pos, {
        fill: { target: { value: 0 }, above: pos + "30", below: neg + "30" },
        segment: { borderColor: (cx) => (((cx.p0.parsed.y || 0) + (cx.p1.parsed.y || 0)) / 2 >= 0 ? pos : neg) },
      })],
    },
    options: opts,
    plugins: [phaseBands],
  });
  c.insertAdjacentHTML("beforeend", `<p class="desc" style="margin:10px 0 0">
    <span class="sw" style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${pos}55"></span> Phase vorn &nbsp;
    <span class="sw" style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${neg}55"></span> Phase hinten ·
    Eine neue Phase beginnt ab ${pct(st.sens, 1)} relativer Gegenbewegung. Der Tooltip zeigt Depot- und Index-Rendite ${win ? "im jeweiligen Fenster" : "seit Zeitraumbeginn"}.</p>`);
  root.appendChild(c);

  // ---- Phasentabelle (Überfahren hebt die Phase im Chart hervor)
  const tc = card("Erkannte Phasen", "Zeile überfahren, um die Phase oben im Chart hervorzuheben. Sortierbar.");
  const rows = phases.map((ph, k) => ({
    k, kind: ph.kind, from: d[ph.s], to: d[ph.e], days: days(ph.s, ph.e),
    port: P[ph.e] / P[ph.s] - 1, bench: X[ph.e] / X[ph.s] - 1, rel: rel(ph), open: ph.e === i1,
  }));
  const tw = table([
    { k: "kind", label: "", l: true, sortVal: (r) => r.kind,
      fmt: (v, r) => (v > 0 ? '<span class="good">▲ vorn</span>' : v < 0 ? '<span class="bad">▼ hinten</span>' : '<span class="muted">• seitwärts</span>') + (r.open ? ' <span class="muted">(läuft)</span>' : "") },
    { k: "from", label: "von", l: true, fmt: dde }, { k: "to", label: "bis", l: true, fmt: dde },
    { k: "days", label: "Tage", fmt: int },
    { k: "port", label: "Depot", fmt: (v) => pct(v, 1, true), cls: tone },
    { k: "bench", label: esc(B.name), fmt: (v) => pct(v, 1, true), cls: tone },
    { k: "rel", label: "Vorsprung", fmt: (v) => pct(v, 1, true), cls: tone },
  ], rows, { sortKey: "from", desc: true, rowCls: (r) => `ph-${r.k}` });
  const setHover = (k) => { if (ch.options.plugins.phaseBands.hover !== k) { ch.options.plugins.phaseBands.hover = k; ch.update("none"); } };
  tw.addEventListener("mouseover", (e) => {
    const tr = e.target.closest("tbody tr");
    const m = tr && /ph-(\d+)/.exec(tr.className);
    setHover(m ? +m[1] : null);
  });
  tw.addEventListener("mouseleave", () => setHover(null));
  tc.appendChild(tw);

  // ---- Vorsprung je Monat / Quartal / Jahr
  const keyOf = (ds) => (st.agg === "year" ? ds.slice(0, 4)
    : st.agg === "quarter" ? `${ds.slice(0, 4)}-Q${Math.floor((+ds.slice(5, 7) - 1) / 3) + 1}` : ds.slice(0, 7));
  const lastIdx = new Map();
  for (let i = a; i <= i1; i++) lastIdx.set(keyOf(d[i]), i);
  let prev = a;
  const per = [...lastIdx.entries()].map(([k, e]) => {
    const pr = P[e] / P[prev] - 1, br = X[e] / X[prev] - 1;
    prev = e;
    return { k, pr, br, ex: pr - br };
  });
  const months = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
  const lbl = (k) => (st.agg === "month" ? `${months[+k.slice(5, 7) - 1]} ${k.slice(2, 4)}` : k);
  const unit = { month: ["Monat", "Monaten"], quarter: ["Quartal", "Quartalen"], year: ["Jahr", "Jahren"] }[st.agg];
  const ahead = per.filter((x) => x.ex > 0).length;
  const bc = card(`Vorsprung je ${unit[0]}`,
    `In ${ahead} von ${per.length} ${unit[1]} lag dein Depot vor dem ${esc(B.name)} (Depot-Rendite minus Index-Rendite, erster und letzter Abschnitt anteilig).`,
    '<div class="seg" data-g="agg"></div>');
  [["month", "Monat"], ["quarter", "Quartal"], ["year", "Jahr"]].forEach(([v, l]) => {
    const b = html(`<button type="button" aria-pressed="${st.agg === v}">${l}</button>`);
    b.addEventListener("click", () => { st.agg = v; redraw(); });
    $(".seg", bc).appendChild(b);
  });
  const bo = baseOpts({ yFmt: (v) => pp(v, 0), xTime: false });
  bo.plugins.tooltip.callbacks.label = (cx) => {
    const x = per[cx.dataIndex];
    return [` Differenz: ${pp(x.ex, 1)}`, ` Depot: ${pct(x.pr, 1, true)}`, ` ${B.name}: ${pct(x.br, 1, true)}`];
  };
  mkChart(canvasIn(bc), {
    type: "bar",
    data: { labels: per.map((x) => lbl(x.k)), datasets: [bar("Depot − Index", per.map((x) => x.ex), per.map((x) => (x.ex >= 0 ? pos : neg)), { maxBarThickness: 18 })] },
    options: bo,
  });
  root.appendChild(grid("g2", tc, bc));
}


// ================================================================== 3. Rendite & Verlauf
function divColor(v, cap = 0.08) {
  if (!isNum(v)) return "transparent";
  const t = Math.min(1, Math.abs(v) / cap), a = css("--div-mid"), b = css(v >= 0 ? "--div-pos" : "--div-neg");
  const h = (x) => [1, 3, 5].map((i) => parseInt(x.slice(i, i + 2), 16));
  const [r1, g1, b1] = h(a), [r2, g2, b2] = h(b);
  return `rgb(${Math.round(r1 + (r2 - r1) * t)},${Math.round(g1 + (g2 - g1) * t)},${Math.round(b1 + (b2 - b1) * t)})`;
}
function renderReturns(p) {
  const s = R.series, port = SER[0], msci = SER.find((x) => x.key === "msci");
  // Heatmap
  const hm = R.heatmap || {}, years = Object.keys(hm).sort();
  const months = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
  const yearly = Object.fromEntries((R.yearly || []).map((y) => [y.key, y]));
  const hc = card("Monatsrenditen", "Zeitgewichtete Rendite je Monat. Blau = Gewinn, Rot = Verlust; Intensität nach Größe. Hover zeigt den MSCI-World-Vergleich.");
  const monthly = Object.fromEntries((R.monthly || []).map((m) => [m.key, m]));
  let h = `<div class="heat" style="grid-template-columns:52px repeat(12,1fr) 70px 70px"><div></div>${months.map((m) => `<div class="h">${m}</div>`).join("")}<div class="h">Jahr</div><div class="h">MSCI W.</div>`;
  for (const y of years) {
    h += `<div class="y">${y}</div>`;
    hm[y].forEach((v, i) => {
      const m = monthly[`${y}-${String(i + 1).padStart(2, "0")}`];
      h += `<div class="c" style="background:${divColor(v)}" data-tip="${isNum(v) ? `${months[i]} ${y}: Depot ${pct(v, 1, true)} · MSCI World ${pct(m?.bench, 1, true)} · Differenz ${pp(m?.excess)}` : ""}">${isNum(v) ? num(v * 100, 1) : ""}</div>`;
    });
    const Y = yearly[y];
    h += `<div class="c" style="background:${divColor(Y?.port, 0.3)};font-weight:600">${pct(Y?.port, 1)}</div><div class="c" style="background:${divColor(Y?.bench, 0.3)}">${pct(Y?.bench, 1)}</div>`;
  }
  hc.appendChild(html(h + "</div>"));
  p.appendChild(hc);

  // Monatliche Differenz
  const mc = card("Monatlicher Vorsprung gegenüber MSCI World", `In ${R.kpis.beat_months} von ${R.kpis.months} Monaten lag dein Depot vorn.`);
  const ml = R.monthly || [];
  mkChart(canvasIn(mc, "sm"), { type: "bar", data: { labels: ml.map((m) => m.label), datasets: [bar("Depot − MSCI World", ml.map((m) => m.excess), ml.map((m) => (m.excess >= 0 ? css("--div-pos") : css("--div-neg"))), { maxBarThickness: 14 })] },
    options: baseOpts({ yFmt: (v) => pp(v, 1), xTime: false }) });
  // Gewinn in Euro je Monat
  const ec = card("Gewinn/Verlust in Euro je Monat", "Wertveränderung ohne Ein-/Auszahlungen.");
  mkChart(canvasIn(ec, "sm"), { type: "bar", data: { labels: ml.map((m) => m.label), datasets: [bar("Ergebnis", ml.map((m) => m.euro), ml.map((m) => (m.euro >= 0 ? css("--div-pos") : css("--div-neg"))), { maxBarThickness: 14 })] },
    options: baseOpts({ yFmt: eur, xTime: false }) });
  p.appendChild(grid("g2", mc, ec));

  // Gewinnverlauf
  const gc = card("Gewinn in Euro über die Zeit", "Depotwert + ausgezahlte Dividenden − netto investiert.");
  mkChart(canvasIn(gc), { type: "line", data: { labels: s.dates, datasets: [line("Gewinn", s.profit, col(port), { fill: { target: "origin", above: col(port) + "22", below: css("--div-neg") + "22" } })] }, options: baseOpts({ yFmt: eur }) });
  // Drawdown
  const dc = card("Drawdown (Abstand zum Höchststand)", "Auf dem zeitgewichteten Index – Einzahlungen verfälschen nichts.");
  const bdd = (() => { if (!msci) return null; let pk = -Infinity; return msci.data.map((v) => { if (!isNum(v)) return null; pk = Math.max(pk, v); return v / pk - 1; }); })();
  mkChart(canvasIn(dc), { type: "line", data: { labels: s.dates, datasets: [
    line("Dein Depot", s.drawdown, col(port), { fill: { target: "origin", below: col(port) + "26" } }),
    ...(bdd ? [line("MSCI World", bdd, col(msci), { borderWidth: 1.5 })] : []),
  ] }, options: baseOpts({ yFmt: (v) => pct(v, 0), legend: true }) });
  p.appendChild(grid("g2", gc, dc));

  // Drawdown-Episoden + Serien
  const ddc = card("Größte Rückschläge", "Höchststand → Tiefpunkt → Erholung.");
  ddc.appendChild(table([
    { k: "peak", label: "Hoch", l: true, fmt: dde }, { k: "trough", label: "Tief", fmt: dde }, { k: "recovery", label: "Erholt", fmt: (v) => (v ? dde(v) : "noch nicht") },
    { k: "depth", label: "Tiefe", fmt: (v) => pct(v), cls: () => "bad" }, { k: "days_down", label: "Tage Fall", fmt: int }, { k: "days_to_recover", label: "Tage Erholung", fmt: int },
  ], R.drawdowns || [], { sortKey: "depth", desc: false }));
  const stc = card("Serien gegenüber dem MSCI World", "Zusammenhängende Monate vor bzw. hinter dem Index.");
  const streakRows = [...(R.streaks_ahead || []).map((x) => ({ ...x, t: "vorn" })), ...(R.streaks_behind || []).map((x) => ({ ...x, t: "hinten" }))];
  stc.appendChild(table([
    { k: "t", label: "", l: true, fmt: (v) => `<span class="${v === "vorn" ? "good" : "bad"}">${v === "vorn" ? "▲ vorn" : "▼ hinten"}</span>` },
    { k: "from", label: "von", l: true }, { k: "to", label: "bis", l: true }, { k: "months", label: "Monate" },
    { k: "port", label: "Depot", fmt: (v) => pct(v, 1, true), cls: tone }, { k: "bench", label: "MSCI W.", fmt: (v) => pct(v, 1, true), cls: tone }, { k: "excess", label: "Diff.", fmt: (v) => pp(v), cls: tone },
  ], streakRows, { sortKey: "months", maxRows: 12 }));
  p.appendChild(grid("g2", ddc, stc));
}

// ================================================================== 4. Risiko
function renderRisk(p) {
  const r = R.risk || {}, k = R.kpis;
  p.appendChild(html(`<div class="kpis">
    ${kpi("Volatilität p. a.", pct(r.vol_ann), `MSCI World ${pct(r.bench_vol_ann)}`)}
    ${kpi("Sharpe Ratio", num(r.sharpe), `risikoloser Zins ${pct(r.rf, 1)}`)}
    ${kpi("Sortino Ratio", num(r.sortino), "nur Abwärtsschwankung")}
    ${kpi("Calmar Ratio", num(r.calmar), "Rendite p. a. ÷ Max DD")}
    ${kpi("Max. Drawdown", pct(r.max_drawdown), `aktuell ${pct(k.current_drawdown)}`, "bad")}
    ${kpi("Beta zum MSCI World", num(r.beta), `Korrelation ${num(r.correlation)}`)}
    ${kpi("Jensen-Alpha p. a.", pp(r.alpha_ann), "risikobereinigte Über-/Unterrendite", tone(r.alpha_ann))}
    ${kpi("Tracking Error", pct(r.tracking_error), `Information Ratio ${num(r.information_ratio)}`)}
    ${kpi("Upside / Downside Capture", `${pct(r.up_capture, 0)} / ${pct(r.down_capture, 0)}`, "Anteil an Index-Auf-/Abwärtstagen")}
    ${kpi("Value at Risk 95 % (1 Tag)", pct(r.var95_1d), `CVaR ${pct(r.cvar95_1d)} · ≈ ${eur(r.var95_1d * k.value)}`, "bad")}
    ${kpi("Bester Tag", pct(r.best_day?.ret, 2, true), dde(r.best_day?.date), "good")}
    ${kpi("Schlechtester Tag", pct(r.worst_day?.ret, 2), dde(r.worst_day?.date), "bad")}
    ${kpi("Positive Tage", pct(r.positive_days, 0), `${int(r.days)} Handelstage`)}
  </div>`));

  // Verteilung der Tagesrenditen
  const s = R.series, port = SER[0], msci = SER.find((x) => x.key === "msci");
  const rp = dailyReturns(port.data, s.dates).filter(isNum), rb = msci ? dailyReturns(msci.data, s.dates).filter(isNum) : [];
  const bins = []; for (let x = -0.05; x <= 0.0501; x += 0.005) bins.push(+x.toFixed(3));
  const hist = (arr) => bins.map((b, i) => arr.filter((v) => (i === 0 ? v < b + 0.0025 : i === bins.length - 1 ? v >= b - 0.0025 : v >= b - 0.0025 && v < b + 0.0025)).length / arr.length);
  const hc = card("Verteilung der Tagesrenditen", "Wie oft dein Depot an einem Tag wie viel bewegt hat (Ränder gesammelt).");
  mkChart(canvasIn(hc), { type: "bar", data: { labels: bins.map((b) => pct(b, 1, true)), datasets: [bar("Dein Depot", hist(rp), col(port)), ...(msci ? [bar("MSCI World", hist(rb), col(msci))] : [])] },
    options: baseOpts({ yFmt: (v) => pct(v, 0), legend: true, xTime: false }) });
  // Rollierende Volatilität
  const vc = card("Rollierende Volatilität (60 Handelstage, p. a.)", "Wie stark das Depot zuletzt geschwankt hat.");
  const rollVol = (x) => { const r = dailyReturns(x.data, s.dates); const out = []; const win = []; for (let i = 0; i < r.length; i++) { if (isNum(r[i])) { win.push(r[i]); if (win.length > 60) win.shift(); } out.push(win.length >= 40 ? std(win) * Math.sqrt(252) : null); } return out; };
  mkChart(canvasIn(vc), { type: "line", data: { labels: s.dates, datasets: [line("Dein Depot", rollVol(port), col(port)), ...(msci ? [line("MSCI World", rollVol(msci), col(msci))] : [])] }, options: baseOpts({ yFmt: (v) => pct(v, 0), legend: true }) });
  p.appendChild(grid("g2", hc, vc));

  // Risiko/Rendite-Streudiagramm
  const i0 = rangeStart("max"), i1 = s.dates.length - 1;
  const pts = SER.map((x) => ({ x, st: seriesStats(x, i0, i1) })).filter((y) => y.st && y.st.vol != null);
  const sc = card("Rendite vs. Risiko seit Start", "Oben links ist besser: mehr Rendite bei weniger Schwankung.");
  mkChart(canvasIn(sc), { type: "scatter", data: { datasets: pts.map((y) => ({ label: y.x.name, data: [{ x: y.st.vol, y: y.st.ann }], backgroundColor: col(y.x), borderColor: css("--surface-1"), borderWidth: 2, pointRadius: y.x.key === "port" ? 9 : 7, pointHoverRadius: 10 })) },
    options: (() => { const o = baseOpts({ yFmt: (v) => pct(v, 0), legend: true, xTime: false }); o.interaction = { mode: "nearest", intersect: true };
      o.scales.x = { ...o.scales.x, type: "linear", grid: { color: css("--grid") }, title: { display: true, text: "Volatilität p. a.", color: css("--text-muted") }, ticks: { ...o.scales.x.ticks, callback: (v) => pct(v, 0) } };
      o.scales.y.title = { display: true, text: "Rendite p. a.", color: css("--text-muted") };
      o.plugins.tooltip.callbacks = { title: (it) => it[0]?.dataset.label, label: (c) => ` Rendite ${pct(c.parsed.y, 1)} · Volatilität ${pct(c.parsed.x, 1)}` }; return o; })() });
  const rc = card("Rückschläge des MSCI World zum Vergleich");
  rc.appendChild(table([
    { k: "peak", label: "Hoch", l: true, fmt: dde }, { k: "trough", label: "Tief", fmt: dde }, { k: "recovery", label: "Erholt", fmt: (v) => (v ? dde(v) : "noch nicht") },
    { k: "depth", label: "Tiefe", fmt: (v) => pct(v), cls: () => "bad" }, { k: "days_total", label: "Tage gesamt", fmt: int },
  ], R.drawdowns_benchmark || []));
  rc.insertAdjacentHTML("beforeend", `<p class="desc" style="margin-top:12px">Dein größter Rückschlag: <b class="bad">${pct(r.max_drawdown)}</b> · MSCI World: <b class="bad">${pct(R.drawdowns_benchmark?.[0]?.depth)}</b></p>`);
  p.appendChild(grid("g2", sc, rc));
}

// ================================================================== 5. Positionen
function sparkSvg(vals, w = 80, h = 22) {
  const v = (vals || []).filter(isNum); if (v.length < 2) return "";
  const mn = Math.min(...v), mx = Math.max(...v), r = mx - mn || 1;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * w},${h - 2 - ((x - mn) / r) * (h - 4)}`).join(" ");
  const c = v[v.length - 1] >= v[0] ? css("--good") : css("--bad");
  return `<svg class="spark" width="${w}" height="${h}"><polyline fill="none" stroke="${c}" stroke-width="1.5" points="${pts}"/></svg>`;
}
function renderPositions(p) {
  const hold = R.holdings || [], al = R.allocation || {};
  const P = (v) => pct(v, 1, true);
  const hc = card(`Offene Positionen (${hold.length})`, "Spalten anklicken zum Sortieren. Rendite p. a. ist geldgewichtet (XIRR); „vs. MSCI W.“ vergleicht mit denselben Käufen im MSCI World.");
  hc.appendChild(table([
    { k: "name", label: "Position", l: true, fmt: (v, r) => `<div class="name" title="${esc(v)} · ${r.isin}">${esc(v)}</div>`, sortVal: (r) => r.name },
    { k: "bucket", label: "Art", l: true },
    { k: "spark", label: "Verlauf", sort: false, fmt: (v) => sparkSvg(v) },
    { k: "value", label: "Wert", fmt: (v) => eur(v) }, { k: "weight", label: "Anteil", fmt: (v) => pct(v) },
    { k: "cost", label: "Einstand", fmt: (v) => eur(v) },
    { k: "unrealized", label: "Kursgewinn", fmt: (v) => eur(v, true), cls: tone }, { k: "unrealized_pct", label: "%", fmt: P, cls: tone },
    { k: "dividends", label: "Dividenden", fmt: (v) => (v ? eur(v) : "–") },
    { k: "profit", label: "Gewinn gesamt", fmt: (v) => eur(v, true), cls: tone },
    { k: "irr", label: "p. a.", fmt: P, cls: tone }, { k: "alpha", label: "vs. MSCI W.", fmt: (v) => pp(v), cls: tone },
    { k: "contribution", label: "Beitrag", fmt: (v) => pp(v), cls: tone },
    { k: "holding_days", label: "Ø Haltedauer", fmt: (v) => int(v) + " T" },
  ], hold, { sortKey: "value" }));
  p.appendChild(hc);

  // Gewinnbeitrag
  const cc = card("Gewinnbeitrag je Position", "Gewinn in Euro (inkl. Dividenden und realisierter Gewinne), offene und geschlossene Positionen.");
  const all = [...hold, ...(R.closed || [])].filter((x) => isNum(x.profit)).sort((a, b) => b.profit - a.profit);
  const wrap = document.createElement("div"); wrap.className = "chart"; wrap.style.height = Math.max(240, all.length * 20 + 40) + "px";
  const cv = document.createElement("canvas"); wrap.appendChild(cv); cc.appendChild(wrap);
  const short = (s) => (s.length > 32 ? s.slice(0, 31) + "…" : s);
  mkChart(cv, { type: "bar", data: { labels: all.map((x) => short(x.name) + (x.open ? "" : " (verkauft)")), datasets: [bar("Gewinn", all.map((x) => x.profit), all.map((x) => (x.profit >= 0 ? css("--div-pos") : css("--div-neg"))), { maxBarThickness: 14 })] },
    options: (() => { const o = baseOpts({ yFmt: eur, xTime: false }); o.indexAxis = "y"; const t = o.scales.x; o.scales.x = { ...o.scales.y }; o.scales.y = { ...t, ticks: { ...t.ticks, maxTicksLimit: 100, autoSkip: false, callback(v) { return this.getLabelForValue(v); } } };
      o.plugins.tooltip.callbacks.label = (c) => ` ${eur(c.parsed.x, true)}`; o.interaction = { mode: "nearest", axis: "y", intersect: false }; return o; })() });

  // Allokation
  const ac = card("Aufteilung", `Effektiv ${num(al.effective_n, 1)} gleichgewichtete Positionen · Top 1 ${pct(al.top1, 0)} · Top 3 ${pct(al.top3, 0)} · Top 5 ${pct(al.top5, 0)} · Top 10 ${pct(al.top10, 0)}`);
  const bk = R.buckets || [];
  ac.appendChild(table([
    { k: "label", label: "Anlageart", l: true }, { k: "value", label: "Wert", fmt: (v) => eur(v) },
    { k: "weight", label: "Anteil", fmt: (v) => `${pct(v)} <span class="bar-in" style="width:${v * 80}px"></span>` },
    { k: "profit", label: "Gewinn", fmt: (v) => eur(v, true), cls: tone }, { k: "contribution", label: "Beitrag", fmt: (v) => pp(v), cls: tone },
  ], bk, { sortKey: "value" }));
  ac.insertAdjacentHTML("beforeend", `<h3 style="margin:16px 0 6px">Fondsdomizil / Land der ISIN</h3>`);
  ac.appendChild(table([{ k: "code", label: "Land", l: true }, { k: "weight", label: "Anteil", fmt: (v) => `${pct(v)} <span class="bar-in" style="width:${v * 80}px"></span>` }], al.domicile || [], { sortKey: "weight" }));
  const top = hold.slice().sort((a, b) => b.weight - a.weight).slice(0, 10);
  ac.insertAdjacentHTML("beforeend", `<h3 style="margin:16px 0 6px">Größte Positionen</h3>`);
  ac.appendChild(table([{ k: "name", label: "Position", l: true, fmt: (v) => `<div class="name">${esc(v)}</div>` }, { k: "weight", label: "Anteil", fmt: (v) => `${pct(v)} <span class="bar-in" style="width:${v * 120}px"></span>` }], top));
  p.appendChild(grid("g2", cc, ac));

  // Allokationsverlauf
  const ah = R.allocation_history || [];
  const keys = [...new Set(ah.flatMap((x) => Object.keys(x).filter((k) => !["date", "total"].includes(k))))];
  const hc2 = card("Entwicklung der Aufteilung", "Depotwert je Anlageart am Monatsende.");
  const cols = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];
  mkChart(canvasIn(hc2), { type: "bar", data: { labels: ah.map((x) => x.date), datasets: keys.map((k, i) => bar(k, ah.map((x) => x[k] || 0), css(cols[i % 8]), { borderRadius: 0, borderWidth: { top: 2 }, borderSkipped: false, maxBarThickness: 22 })) },
    options: baseOpts({ yFmt: eur, legend: true, stacked: true }) });
  p.appendChild(hc2);

  // Geschlossene
  const cl = R.closed || [];
  if (cl.length) {
    const c = card(`Geschlossene Positionen (${cl.length})`);
    c.appendChild(table([
      { k: "name", label: "Position", l: true, fmt: (v) => `<div class="name">${esc(v)}</div>`, sortVal: (r) => r.name },
      { k: "first", label: "Erster Kauf", fmt: dde }, { k: "last", label: "Letzte Bewegung", fmt: dde },
      { k: "external_in", label: "Gekauft für", fmt: (v) => eur(v) }, { k: "proceeds", label: "Verkauft für", fmt: (v) => eur(v) },
      { k: "realized", label: "Realisiert", fmt: (v) => eur(v, true), cls: tone }, { k: "dividends", label: "Dividenden", fmt: (v) => (v ? eur(v) : "–") },
      { k: "profit", label: "Gewinn", fmt: (v) => eur(v, true), cls: tone }, { k: "simple_return", label: "%", fmt: P, cls: tone },
      { k: "irr", label: "p. a.", fmt: P, cls: tone }, { k: "alpha", label: "vs. MSCI W.", fmt: (v) => pp(v), cls: tone },
    ], cl, { sortKey: "profit" }));
    p.appendChild(c);
  }
}

// ================================================================== 6. Timing & Handel
function renderTiming(p) {
  const t = R.timing || {}, q = t.quality || {}, ls = t.lump_sum || {}, sel = R.selling || {}, b = R.behavior || {};
  p.appendChild(html(`<div class="kpis">
    ${kpi("Timing-Effekt p. a.", pp(t.timing_effect), "XIRR − TWR: positiv = gut getimte Einzahlungen", tone(t.timing_effect))}
    ${kpi("Einmalanlage am ersten Tag", eur(ls.lump_sum_value), `alles am ${dde(ls.first_buy)} in den MSCI World statt gestaffelt: ${eur(ls.diff, true)}`)}
    ${kpi("Kaufkurs vs. 52-Wochen-Spanne", pct(q.pct52w, 0), "0 % = Tief, 100 % = Hoch (Ø über alle Käufe)")}
    ${kpi("Käufe im Dip", pct(q.dip_share, 0), "unter dem 30-Tage-Schnitt gekauft")}
    ${kpi("Günstiger als später", pct(q.cheaper_than_after_share, 0), "Kaufkurs unter dem Ø-Kurs danach")}
    ${kpi("Rendite nach Kauf", `${pct(q.fwd_30d, 1, true)} / ${pct(q.fwd_90d, 1, true)} / ${pct(q.fwd_365d, 1, true)}`, "30 / 90 / 365 Tage, Ø")}
    ${kpi("Ø Kapitalalter", int(t.avg_capital_age_days) + " Tage", `Ø Kaufdatum ${dde(t.avg_buy_date)}`)}
    ${kpi("Trefferquote Verkäufe", pct(sel.win_rate, 0), `${sel.winners ?? 0} Gewinner · ${sel.losers ?? 0} Verlierer`)}
    ${kpi("Realisiert gesamt", eur(sel.realized_total, true), `Ø Haltedauer ${int(sel.avg_holding_days)} Tage`, tone(sel.realized_total))}
    ${kpi("Nach Verkauf gestiegen", `${sel.sold_then_rose ?? 0} von ${(sel.sold_then_rose ?? 0) + (sel.sold_then_fell ?? 0)}`, `Ø ${pct(sel.avg_after_sale_ret, 1, true)} seit Verkauf`)}
    ${kpi("Käufe / Verkäufe", `${b.buys} / ${b.sells}`, `Ø Kauf ${eur(b.avg_buy)} · Median ${eur(b.median_buy)}`)}
    ${kpi("Ø Sparleistung je Monat", eur(b.avg_monthly_net), `in ${b.active_months} aktiven Monaten · Umschlag ${pct(b.turnover, 0)}`)}
  </div>`));

  // Kohorten
  const vy = R.vintages?.year || [], vq = R.vintages?.quarter || [];
  const P = (v) => pct(v, 1, true);
  const vc = card("Käufe nach Jahrgang", "Wie haben sich die Käufe eines Jahres/Quartals entwickelt – im Vergleich zu denselben Beträgen im MSCI World?");
  const vcol = [{ k: "key", label: "Jahrgang", l: true }, { k: "buys", label: "Käufe" }, { k: "invested", label: "Investiert", fmt: (v) => eur(v) }, { k: "value", label: "Wert", fmt: (v) => eur(v) },
    { k: "profit", label: "Gewinn", fmt: (v) => eur(v, true), cls: tone }, { k: "ret", label: "Rendite", fmt: P, cls: tone }, { k: "bench_ret", label: "MSCI W.", fmt: P, cls: tone },
    { k: "excess", label: "Diff.", fmt: (v) => pp(v), cls: tone }, { k: "ret_ann", label: "p. a.", fmt: P, cls: tone }];
  vc.appendChild(table(vcol, vy));
  const qc = card("Quartale");
  mkChart(canvasIn(qc, "sm"), { type: "bar", data: { labels: vq.map((x) => x.key), datasets: [bar("Deine Käufe", vq.map((x) => x.ret), col(SER[0])), bar("MSCI World", vq.map((x) => x.bench_ret), col(SER[1] || SER[0]))] },
    options: baseOpts({ yFmt: (v) => pct(v, 0, true), legend: true, xTime: false }) });
  qc.appendChild(table(vcol.map((c) => (c.k === "key" ? { ...c, label: "Quartal" } : c)), vq, { maxRows: 0 }));
  p.appendChild(grid("g2", vc, qc));

  // Beste/schlechteste Käufe
  const bb = card("Beste Kaufzeitpunkte", "Gemessen am Kaufkurs gegenüber dem Durchschnittskurs danach.");
  const bcol = [{ k: "date", label: "Datum", l: true, fmt: dde }, { k: "name", label: "Position", l: true, fmt: (v) => `<div class="name">${esc(v)}</div>` }, { k: "cost", label: "Betrag", fmt: (v) => eur(v) },
    { k: "vs_avg_after", label: "vs. Ø danach", fmt: P, cls: (v) => tone(-v) }, { k: "pct52w", label: "52W-Lage", fmt: (v) => pct(v, 0) }];
  bb.appendChild(table(bcol, q.best_buys || []));
  const wb = card("Ungünstigste Kaufzeitpunkte");
  wb.appendChild(table(bcol, q.worst_buys || []));
  p.appendChild(grid("g2", bb, wb));

  // Einzelkäufe
  const lots = R.lots || [];
  const lc = card(`Alle Kauf-Tranchen (${lots.length})`, "Jede Tranche einzeln: Rendite seit Kauf und was derselbe Betrag im MSCI World gebracht hätte.");
  lc.appendChild(table([
    { k: "date", label: "Datum", l: true, fmt: dde }, { k: "name", label: "Position", l: true, fmt: (v) => `<div class="name">${esc(v)}</div>` },
    { k: "cost", label: "Betrag", fmt: (v) => eur(v) }, { k: "value", label: "Wert heute", fmt: (v) => eur(v) }, { k: "pnl", label: "G/V", fmt: (v) => eur(v, true), cls: tone },
    { k: "ret", label: "Rendite", fmt: P, cls: tone }, { k: "ret_ann", label: "p. a.", fmt: P, cls: tone }, { k: "bench_ret", label: "MSCI W.", fmt: P, cls: tone },
    { k: "excess", label: "Diff.", fmt: (v) => pp(v), cls: tone }, { k: "pct52w", label: "52W-Lage", fmt: (v) => pct(v, 0) },
  ], lots, { sortKey: "date", maxRows: 0 }));
  p.appendChild(lc);

  // Verkäufe
  const rl = R.realized || [];
  const rc = card(`Realisierte Verkäufe (${rl.length})`, "FIFO-Zuordnung. „Danach“ zeigt, wie sich der Kurs seit dem Verkauf entwickelt hat.");
  rc.appendChild(table([
    { k: "name", label: "Position", l: true, fmt: (v) => `<div class="name">${esc(v)}</div>` }, { k: "buy_date", label: "Kauf", fmt: dde }, { k: "sell_date", label: "Verkauf", fmt: dde },
    { k: "days", label: "Tage", fmt: int }, { k: "cost", label: "Einstand", fmt: (v) => eur(v) }, { k: "proceeds", label: "Erlös", fmt: (v) => eur(v) },
    { k: "gain", label: "Gewinn", fmt: (v) => eur(v, true), cls: tone }, { k: "ret", label: "%", fmt: P, cls: tone }, { k: "bench_ret", label: "MSCI W.", fmt: P, cls: tone },
    { k: "after_sale_ret", label: "Danach", fmt: P, cls: tone },
  ], rl, { sortKey: "sell_date" }));
  // Sparverhalten
  const cf = R.cashflows || [];
  const sc = card("Ein- und Auszahlungen je Monat", "Käufe minus Verkäufe minus ausgezahlte Dividenden.");
  mkChart(canvasIn(sc, "sm"), { type: "bar", data: { labels: cf.map((x) => x.month), datasets: [bar("Netto", cf.map((x) => x.net), cf.map((x) => (x.net >= 0 ? css("--div-pos") : css("--div-neg"))), { maxBarThickness: 14 })] }, options: baseOpts({ yFmt: eur, xTime: false }) });
  const wd = b.by_weekday || [];
  sc.insertAdjacentHTML("beforeend", `<h3 style="margin:16px 0 6px">Käufe nach Wochentag</h3>`);
  const wmax = Math.max(1, ...wd);
  sc.appendChild(html(`<div class="tw"><table><tbody>${["Mo", "Di", "Mi", "Do", "Fr"].map((d, i) => `<tr><td>${d}</td><td class="l" style="width:70%"><span class="bar-in" style="width:${(wd[i] / wmax) * 100}%"></span></td><td>${wd[i] ?? 0}</td></tr>`).join("")}</tbody></table></div>`));
  p.appendChild(grid("g2", rc, sc));
}

// ================================================================== 7. Dividenden & Kosten
function renderIncome(p) {
  const d = R.dividends || {}, c = R.costs || {};
  p.appendChild(html(`<div class="kpis">
    ${kpi("Dividenden brutto", eur(d.gross), `netto ${eur(d.net)}`)}
    ${kpi("Steuern auf Ausschüttungen", eur(d.withholding), `Quote ${pct(d.tax_rate)} · Quellen- und Kapitalertragsteuer`, "bad")}
    ${kpi("Ausgezahlt / reinvestiert", `${eur(d.cash)} / ${eur(d.reinvested)}`)}
    ${kpi("Letzte 12 Monate", eur(d.ttm_gross), `Yield on Cost ${pct(d.yield_on_cost_ttm, 2)}`)}
    ${d.interest ? kpi("Zinsen auf das Guthaben", eur(d.interest.net), `netto, Steuer ${eur(d.interest.tax)} · ${(d.interest.by_year || []).map((y) => `${y.year}: ${eur(y.net)}`).join(" · ")}`, "good") : ""}
    ${kpi("Ordergebühren", eur(c.fees), `${pct(c.fees_pct_invested, 2)} des Kaufvolumens`, "bad")}
    ${kpi("Kontoentgelte", eur(c.account_fees), "z. B. PRIME+-Abo, nicht in der Rendite enthalten", "bad")}
    ${kpi("Steuererstattungen", eur(c.refunds), `Steuern auf Verkäufe ${eur(c.trade_tax)}${c.other_taxes ? ` · weitere Steuern ${eur(c.other_taxes)}` : ""}`, "good")}
  </div>`));
  const by = d.by_year || [];
  const yc = card("Dividenden je Jahr");
  mkChart(canvasIn(yc, "sm"), { type: "bar", data: { labels: by.map((x) => String(x.year)), datasets: [bar("Netto", by.map((x) => x.net), col(SER[0])), bar("Steuern", by.map((x) => x.tax), css("--s4"))] },
    options: baseOpts({ yFmt: eur, legend: true, stacked: true, xTime: false }) });
  yc.appendChild(table([{ k: "year", label: "Jahr", l: true }, { k: "n", label: "Zahlungen" }, { k: "gross", label: "Brutto", fmt: (v) => eur(v) }, { k: "tax", label: "Steuer", fmt: (v) => eur(v) },
    { k: "net", label: "Netto", fmt: (v) => eur(v) }, { k: "reinvested", label: "reinvestiert", fmt: (v) => eur(v) }], by));
  const bm = d.by_month || [];
  const mc = card("Dividenden je Monat (netto)");
  mkChart(canvasIn(mc, "sm"), { type: "bar", data: { labels: bm.map((x) => x.month), datasets: [bar("Netto", bm.map((x) => x.net), col(SER[0]), { maxBarThickness: 14 })] }, options: baseOpts({ yFmt: eur, xTime: false }) });
  // Saisonalität
  const season = Array(12).fill(0); bm.forEach((x) => { season[+x.month.slice(5, 7) - 1] += x.net; });
  mc.insertAdjacentHTML("beforeend", `<h3 style="margin:16px 0 6px">Summe je Kalendermonat</h3>`);
  mkChart(canvasIn(mc, "sm"), { type: "bar", data: { labels: ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"], datasets: [bar("Netto", season, css("--s3"))] }, options: baseOpts({ yFmt: eur, xTime: false }) });
  p.appendChild(grid("g2", yc, mc));
  const pc = card("Dividenden je Position");
  pc.appendChild(table([
    { k: "name", label: "Position", l: true, fmt: (v, r) => `<div class="name">${esc(v)}${r.open ? "" : " <span class='muted'>(verkauft)</span>"}</div>` },
    { k: "payments", label: "Zahlungen" }, { k: "gross", label: "Brutto", fmt: (v) => eur(v) }, { k: "tax", label: "Steuer", fmt: (v) => eur(v) },
    { k: "tax_rate", label: "Quote", fmt: (v) => pct(v) }, { k: "net", label: "Netto", fmt: (v) => eur(v) }, { k: "ttm_gross", label: "12 Mon.", fmt: (v) => eur(v) },
    { k: "yield_on_cost", label: "Yield on Cost", fmt: (v) => pct(v, 2) },
  ], d.by_position || [], { sortKey: "gross" }));
  const cc = card("Kosten je Jahr");
  cc.appendChild(table([{ k: "year", label: "Jahr", l: true }, { k: "fees", label: "Ordergebühren", fmt: (v) => eur(v) }, { k: "trade_tax", label: "Steuern Trades", fmt: (v) => eur(v) },
    { k: "account_fees", label: "Kontoentgelte", fmt: (v) => eur(v) }, { k: "withholding", label: "Steuern Ausschüttungen", fmt: (v) => eur(v) }, { k: "refunds", label: "Erstattungen", fmt: (v) => eur(v) }], c.by_year || []));
  p.appendChild(grid("g2", pc, cc));
}

// ================================================================== 8. Hinweise
function renderNotes(p) {
  const a = R.assumptions || {};
  const wc = card("Hinweise zu den Daten");
  wc.appendChild(html(`<ul class="plain">${(R.warnings || []).map((w) => `<li>${esc(w)}</li>`).join("") || "<li>Keine Auffälligkeiten.</li>"}</ul>`));
  const mc = card("Methodik");
  mc.appendChild(html(`<ul class="plain">
    <li><b>Zeitgewichtete Rendite (TWR):</b> täglich verkettet; Käufe und Verkäufe zählen zum Tagesende, die Differenz zwischen Ausführungs- und Schlusskurs wird herausgerechnet. Misst die Qualität der Anlagen, unabhängig von Zeitpunkt und Höhe deiner Einzahlungen – direkt mit Indizes vergleichbar.</li>
    <li><b>Geldgewichtete Rendite (XIRR):</b> interner Zinsfuß deiner tatsächlichen Geldflüsse – „was hat mein Geld verdient“.</li>
    <li><b>Gleiche Käufe im Index:</b> jeder Kauf/Verkauf am selben Tag mit demselben Betrag im jeweiligen Index-ETF.</li>
    <li><b>Benchmarks:</b> ${esc(R.benchmark?.name)} (${esc(R.benchmark?.symbol)})${Object.values(R.benchmarks_extra || {}).map((b) => `, ${esc(b.name)} (${esc(b.symbol)})`).join("")} – thesaurierend, Xetra-Kurse in EUR.</li>
    <li><b>Risikoloser Zins:</b> ${pct(a.rf, 2)} p. a. · <b>Einstand:</b> ${esc(a.cost_basis)} · <b>Dividenden:</b> ${esc(a.dividend_amount)} · <b>Drawdown:</b> ${esc(a.drawdown)} · <b>Volatilität:</b> ${esc(a.volatility)}</li>
    <li>Kurse von Yahoo Finance; fehlende Kurse werden mit den Handelspreisen der CSV überbrückt. Keine Anlageberatung.</li>
  </ul>`));
  const cnt = R.counts || {};
  mc.insertAdjacentHTML("beforeend", `<p class="desc" style="margin-top:10px">${int(R.transactions)} Transaktionen: ${cnt.buys} Käufe, ${cnt.sells} Verkäufe, ${cnt.dividends} Ausschüttungen, ${cnt.reinvested} Wiederanlagen.</p>`);
  p.appendChild(grid("g2", wc, mc));
  const dl = card("Export");
  const b = html(`<button class="btn ghost" type="button">Ergebnis als JSON herunterladen</button>`);
  b.addEventListener("click", () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(R)], { type: "application/json" })); a.download = `portfolio-analyse-${R.as_of}.json`; a.click(); });
  dl.appendChild(b);
  p.appendChild(dl);
}

// ------------------------------------------------------------------ Speicher
// Zwei Ebenen:
//  1. Server (Upstash Redis auf Vercel, Datei lokal): die zuletzt hochgeladene CSV samt Ergebnis, auf allen
//     Geräten verfügbar. Auf Vercel nur mit Passwort (APP_PASSWORD).
//  2. Browser (localStorage): Kopie als Schnellstart und als Ersatz, wenn kein Server-Speicher eingerichtet ist.
const STORE = { csv: "sc-last-csv", result: LS_KEY, meta: "sc-last-meta" };
const REFRESH_AFTER_MS = 3 * 3600 * 1000;  // Kurse nach 3 Stunden auffrischen
let SESSION = { auth_required: false, authenticated: true, storage: null, saved: null };
const serverStore = () => !!SESSION.storage;

function loadStore() {
  const get = (k) => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return null; } };
  return { csv: get(STORE.csv), result: get(STORE.result), meta: get(STORE.meta) || {} };
}
function saveStore({ csv, result, meta }) {
  const put = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } };
  if (csv) put(STORE.csv, csv);
  if (meta) put(STORE.meta, meta);
  if (result && !put(STORE.result, result)) localStorage.removeItem(STORE.result);  // zu groß: CSV reicht zum Neuberechnen
}
function clearStore() { Object.values(STORE).forEach((k) => localStorage.removeItem(k)); }

/** Dateien als Text lesen (UTF-8, sonst Windows-1252), damit sie gespeichert und erneut gesendet werden können. */
async function readFiles(files) {
  const out = [];
  for (const f of files) {
    const buf = await f.arrayBuffer();
    let text;
    try { text = new TextDecoder("utf-8", { fatal: true }).decode(buf); } catch (e) { text = new TextDecoder("windows-1252").decode(buf); }
    out.push({ name: f.name, text });
  }
  return out;
}

/** fetch mit JSON-Antwort; bei abgelaufener Anmeldung zurück zum Login. */
async function api(url, opts = {}) {
  const r = await fetch(url, { credentials: "same-origin", ...opts });
  const txt = await r.text();
  let j;
  try { j = JSON.parse(txt); } catch (e) {
    throw new Error(r.status === 504 ? "Zeitlimit des Servers überschritten. Bitte erneut versuchen – Kurse aus dem ersten Versuch sind dann teilweise schon zwischengespeichert." : `Server-Antwort ${r.status}`);
  }
  if (r.status === 401 && j.auth) { showLogin(); throw new Error("Bitte zuerst anmelden."); }
  if (!r.ok) throw Object.assign(new Error(j.error || `Fehler ${r.status}`), { status: r.status });
  return j;
}

/** Analyse auf dem Server: lokal als Job mit Fortschritt, auf Vercel direkt in der Antwort. Liefert {result, saved}. */
async function runAnalysis(csvFiles, opts, onProgress = () => {}) {
  const fd = new FormData();
  csvFiles.forEach((f) => fd.append("files", new Blob([f.text], { type: "text/csv" }), f.name));
  fd.append("rf", String(opts.rf ?? 2));
  if (opts.offline) fd.append("offline", "1");
  const t0 = Date.now();
  const tick = setInterval(() => onProgress(`${Math.round((Date.now() - t0) / 1000)} s – Kurse werden geladen …`), 500);
  let j;
  try { j = await api("/api/analyze", { method: "POST", body: fd }); } finally { clearInterval(tick); }
  if (j.result) return j;  // Sofort-Modus (Vercel)
  for (;;) {
    await new Promise((res) => setTimeout(res, 700));
    const s = await api("/api/job/" + j.job);
    onProgress(`${Math.round(s.elapsed)} s – beim ersten Mal werden Kurse geladen, danach geht es schneller.`, s.log || []);
    if (s.status === "done") return s;
    if (s.status === "error" || s.error) throw new Error(s.error || "Analyse fehlgeschlagen");
  }
}

// ------------------------------------------------------------------ Ansichten
function setSync(text, tone = "") {
  const el = $("#sync");
  el.textContent = text || "";
  el.className = "sync " + tone;
}
function views(name) {
  for (const v of ["login", "upload", "dash"]) $("#view-" + v).classList.toggle("hidden", v !== name);
  $("#btn-new").classList.toggle("hidden", name !== "dash");
  $("#btn-refresh").classList.toggle("hidden", name !== "dash" || !(serverStore() || loadStore().csv));
  $("#btn-logout").classList.toggle("hidden", !(SESSION.auth_required && SESSION.authenticated));
}
function updateHeader(meta) {
  const files = ((meta || {}).files || []).join(", ");
  $("#subtitle").textContent = `${files ? files + " · " : ""}Stand ${dde(R.as_of)} · seit ${dde(R.first)} · Vergleich mit ${SER.length - 1} Indizes`;
}
function showDashboard(result, { keep = false, meta = null } = {}) {
  const tab = keep ? state.tab : null, y = keep ? window.scrollY : 0;
  R = result;
  buildSeries();
  views("dash");
  setupTabs();
  charts.splice(0).forEach((c) => c.destroy());
  state.rendered.clear();
  const want = tab || location.hash.slice(1);
  showTab(TABS.some((t) => t[0] === want) ? want : "overview");
  updateHeader(meta || loadStore().meta);
  if (keep) window.scrollTo(0, y);
}
function showUpload() {
  views("upload");
  setSync("");
  $("#subtitle").textContent = "Scalable-Capital-Transaktionen auswerten und mit Indizes vergleichen";
  const local = loadStore();
  const meta = SESSION.saved || local.meta;
  const has = !!(SESSION.saved || local.result || local.csv);
  $("#last-hint").classList.toggle("hidden", !has);
  if (has) {
    $("#last-info").textContent = `Gespeichert${serverStore() ? " auf dem Server" : " in diesem Browser"}: ${(meta.files || ["letzte Analyse"]).join(", ")}`
      + (meta.uploadedAt ? ` · hochgeladen am ${new Date(meta.uploadedAt).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" })}` : "");
  }
  $("#store-info").innerHTML = serverStore()
    ? "✓ Die hochgeladene CSV wird auf dem Server gespeichert und ist auf allen Geräten verfügbar" + (SESSION.auth_required ? " (mit Passwort geschützt)." : ".")
    : `Die CSV wird nur in diesem Browser gespeichert.${SESSION.storage_hint ? ` <span class="muted">${esc(SESSION.storage_hint)}</span>` : ""}`;
}
function showLogin(msg = "") {
  views("login");
  setSync("");
  $("#login-error").textContent = msg;
  $("#login-error").classList.toggle("hidden", !msg);
  setTimeout(() => $("#pw").focus(), 50);
}

// ------------------------------------------------------------------ Abläufe
async function upload(files) {
  if (!files.length) return;
  const err = $("#upload-error"); err.classList.add("hidden");
  const opts = { rf: $("#rf").value, offline: $("#offline").checked };
  $("#drop").classList.add("hidden"); $("#progress").classList.remove("hidden"); $("#last-hint").classList.add("hidden");
  $("#progress-title").textContent = `Analysiere ${[...files].map((f) => f.name).join(", ")} …`;
  $("#progress-log").textContent = "";
  try {
    const csv = await readFiles([...files]);
    const j = await runAnalysis(csv, opts, (t, log) => { $("#progress-time").textContent = t; if (log) $("#progress-log").textContent = log.join("\n"); });
    const now = Date.now(), meta = { files: csv.map((f) => f.name), uploadedAt: now, analyzedAt: now, opts };
    clearStore();  // neue CSV ersetzt die alte vollständig
    saveStore({ csv, result: j.result, meta });
    if (j.saved) SESSION.saved = meta;
    $("#progress").classList.add("hidden"); $("#drop").classList.remove("hidden");
    showDashboard(j.result, { meta });
    if (j.save_error) setSync(j.save_error, "bad");
    else setSync(j.saved ? "Auf dem Server gespeichert · auf allen Geräten verfügbar" : `Im Browser gespeichert · Kurse vom ${dde(j.result.as_of)}`, j.saved ? "good" : "muted");
  } catch (e) {
    $("#progress").classList.add("hidden"); $("#drop").classList.remove("hidden");
    if ($("#view-login").classList.contains("hidden")) {
      showUpload();
      err.textContent = "Fehler: " + e.message; err.classList.remove("hidden");
    }
  }
}

let refreshing = false;
/** Gespeicherte CSV mit aktuellen Kursen neu auswerten; das Dashboard bleibt dabei bedienbar. */
async function refreshInBackground() {
  const local = loadStore();
  if (refreshing || !(serverStore() || local.csv)) return;
  refreshing = true;
  $("#btn-refresh").disabled = true;
  const t0 = Date.now();
  const tick = setInterval(() => setSync(`Aktualisiere Kurse … ${Math.round((Date.now() - t0) / 1000)} s`, "muted"), 500);
  setSync("Aktualisiere Kurse …", "muted");
  try {
    let result, meta;
    if (serverStore()) {
      const j = await api("/api/saved/refresh", { method: "POST" });
      result = j.result; meta = j.meta; SESSION.saved = meta;
      saveStore({ result, meta });
    } else {
      const j = await runAnalysis(local.csv, local.meta.opts || {});
      result = j.result; meta = { ...local.meta, analyzedAt: Date.now() };
      saveStore({ result, meta });
    }
    if (!$("#view-dash").classList.contains("hidden")) showDashboard(result, { keep: true, meta });
    clearInterval(tick);
    setSync(`Kurse aktualisiert · Stand ${dde(result.as_of)}`, "good");
  } catch (e) {
    clearInterval(tick);
    setSync(`Aktualisierung fehlgeschlagen – gespeicherte Daten werden angezeigt (${e.message})`, "bad");
  } finally {
    refreshing = false;
    $("#btn-refresh").disabled = false;
  }
}

/** Gespeicherte Daten anzeigen: zuerst die Browser-Kopie (sofort), dann den Server-Stand. */
async function startFromStore() {
  const local = loadStore();
  if (serverStore() && SESSION.saved) {
    const sameAsLocal = local.result && local.meta.uploadedAt === SESSION.saved.uploadedAt && local.meta.analyzedAt === SESSION.saved.analyzedAt;
    if (sameAsLocal) showDashboard(local.result, { meta: local.meta });
    else {
      views("upload");
      $("#drop").classList.add("hidden"); $("#progress").classList.remove("hidden"); $("#last-hint").classList.add("hidden");
      $("#progress-title").textContent = `Lade gespeicherte Analyse (${(SESSION.saved.files || []).join(", ")}) …`;
      $("#progress-time").textContent = ""; $("#progress-log").textContent = "";
    }
    try {
      const j = sameAsLocal ? { result: local.result, meta: local.meta, stale: Date.now() - (local.meta.analyzedAt || 0) > REFRESH_AFTER_MS }
        : await api("/api/saved");
      if (!sameAsLocal) {
        clearStore();
        saveStore({ result: j.result, meta: j.meta });
        $("#progress").classList.add("hidden"); $("#drop").classList.remove("hidden");
        showDashboard(j.result, { meta: j.meta });
      }
      if (j.stale) refreshInBackground();
      else setSync(`Vom Server geladen · Kurse vom ${dde(j.result.as_of)}`, "muted");
      return true;
    } catch (e) {
      $("#progress").classList.add("hidden"); $("#drop").classList.remove("hidden");
      if (local.result) { showDashboard(local.result, { meta: local.meta }); setSync(`Server nicht erreichbar – zeige Kopie aus diesem Browser (${e.message})`, "bad"); return true; }
      if (!$("#view-login").classList.contains("hidden")) return true;
      showUpload(); $("#upload-error").textContent = "Fehler: " + e.message; $("#upload-error").classList.remove("hidden");
      return true;
    }
  }
  // nur Browser-Speicher
  if (local.result) {
    showDashboard(local.result, { meta: local.meta });
    const age = Date.now() - (local.meta.analyzedAt || 0);
    if (local.csv && age > REFRESH_AFTER_MS) refreshInBackground();
    else if (local.csv) setSync(`Im Browser gespeichert · Kurse vom ${dde(local.result.as_of)}`, "muted");
    else setSync("Ältere Speicherung ohne CSV – für automatische Kursaktualisierung die CSV einmal neu hochladen", "muted");
    return true;
  }
  if (local.csv) {  // Ergebnis passte nicht in den Speicher: aus der gespeicherten CSV neu berechnen
    views("upload");
    $("#drop").classList.add("hidden"); $("#progress").classList.remove("hidden"); $("#last-hint").classList.add("hidden");
    $("#progress-title").textContent = `Lade ${(local.meta.files || []).join(", ")} …`;
    try {
      const j = await runAnalysis(local.csv, local.meta.opts || {}, (t) => { $("#progress-time").textContent = t; });
      const meta = { ...local.meta, analyzedAt: Date.now() };
      saveStore({ result: j.result, meta });
      $("#progress").classList.add("hidden"); $("#drop").classList.remove("hidden");
      showDashboard(j.result, { meta });
    } catch (e) {
      $("#progress").classList.add("hidden"); $("#drop").classList.remove("hidden");
      showUpload(); $("#upload-error").textContent = "Fehler: " + e.message; $("#upload-error").classList.remove("hidden");
    }
    return true;
  }
  return false;
}

async function boot() {
  try {
    SESSION = await (await fetch("/api/session", { credentials: "same-origin" })).json();
  } catch (e) {
    SESSION = { auth_required: false, authenticated: true, storage: null, saved: null, storage_hint: "Server nicht erreichbar." };
  }
  if (SESSION.auth_required && !SESSION.authenticated) { showLogin(); return; }
  if (!(await startFromStore())) showUpload();
}

function init() {
  const drop = $("#drop"), file = $("#file");
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => upload(e.dataTransfer.files));
  file.addEventListener("change", () => { upload(file.files); file.value = ""; });
  $("#btn-new").addEventListener("click", showUpload);
  $("#btn-refresh").addEventListener("click", refreshInBackground);
  $("#btn-last").addEventListener("click", async () => { if (!(await startFromStore())) showUpload(); });
  $("#btn-clear").addEventListener("click", async () => {
    const where = serverStore() ? "vom Server (alle Geräte) und aus diesem Browser" : "aus diesem Browser";
    if (!confirm(`Gespeicherte CSV und Analyse ${where} löschen?`)) return;
    try { if (serverStore()) await api("/api/saved", { method: "DELETE" }); } catch (e) { alert("Löschen auf dem Server fehlgeschlagen: " + e.message); return; }
    clearStore(); SESSION.saved = null; R = null; showUpload();
  });
  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#login-btn"); btn.disabled = true;
    try {
      await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: $("#pw").value }) });
      $("#pw").value = "";
      await boot();
    } catch (err) {
      showLogin(err.message);
    } finally { btn.disabled = false; }
  });
  $("#btn-logout").addEventListener("click", async () => {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    clearStore(); R = null; SESSION.authenticated = false; showLogin();
  });
  $("#btn-theme").addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.dataset.theme = dark ? "light" : "dark";
    localStorage.setItem("sc-theme", document.documentElement.dataset.theme);
    if (R) rerenderAll();
  });
  const th = localStorage.getItem("sc-theme"); if (th) document.documentElement.dataset.theme = th;
  // Tooltip für Heatmap-Zellen
  const tip = $("#tip");
  document.addEventListener("mousemove", (e) => {
    const t = e.target.closest?.("[data-tip]");
    if (t && t.dataset.tip) { tip.textContent = t.dataset.tip; tip.classList.remove("hidden"); tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px"; }
    else tip.classList.add("hidden");
  });
  // Beim Zurückkehren in einen länger offenen Tab ebenfalls auffrischen
  document.addEventListener("visibilitychange", () => {
    const meta = SESSION.saved || loadStore().meta;
    if (document.visibilityState === "visible" && R && Date.now() - (meta.analyzedAt || 0) > REFRESH_AFTER_MS) refreshInBackground();
  });
  if (typeof Chart === "undefined") { $("#upload-error").textContent = "Chart.js konnte nicht geladen werden (keine Internetverbindung?)."; $("#upload-error").classList.remove("hidden"); }
  else { Chart.defaults.font.family = getComputedStyle(document.body).fontFamily; }
  boot();
}
init();
