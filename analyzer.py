"""Scalable-Capital-CSV -> Portfolio-Auswertung gegen MSCI World.

Einstieg: ``analyze(csv_text, with_prices=True)`` liefert ein JSON-fähiges dict
(Performance, Kaufzeitpunkt-Analyse, Risiko, Beiträge, Dividenden, Kosten, Allokation, Handelsverhalten).
"""

from __future__ import annotations

from collections import defaultdict
from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from math import isfinite
from statistics import median

from engine import bucket_of, load_transactions, parse_date, parse_num, simulate  # noqa: F401  (Re-Export)
from metrics import annualize, drawdown_episodes, risk_stats, xirr
from prices import (
    BENCHMARK_ISIN, BENCHMARK_NAME, BENCHMARK_SYMBOL, EXTRA_BENCHMARKS, PROXIED, benchmark_history, histories_for,
)

RF_DEFAULT = 0.02  # risikoloser Zins für Sharpe/Sortino/Alpha (p. a.)
_PRICE_KINDS = ("buy", "sell", "reinvestment_distribution", "security_transfer", "corporate_action")


# ---------------------------------------------------------------- Hilfsfunktionen

def _ffill(calendar: list[date], points: dict[date, float]) -> list[float | None]:
    out: list[float | None] = []
    last, idx = None, 0
    known = sorted(points)
    for d in calendar:
        while idx < len(known) and known[idx] <= d:
            last = points[known[idx]]
            idx += 1
        out.append(last)
    return out


def _sim_bench(filled: list[float | None], buys: list[float], sells: list[float]) -> tuple[list[float], float]:
    """Dieselben Käufe/Verkäufe am selben Tag in die Benchmark gelegt. Liefert (Wert je Tag, Fehlbetrag)."""
    sh, short, vals = 0.0, 0.0, []
    for i, px in enumerate(filled):
        if px:
            if buys[i] > 0:
                sh += buys[i] / px
            if sells[i] > 0:
                take = min(sh * px, sells[i])
                short += max(0.0, sells[i] - take)
                sh = max(0.0, sh - take / px)
        vals.append(sh * px if px else (vals[-1] if vals else 0.0))
    return vals, short


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _wmean(pairs: list[tuple[float, float]]) -> float | None:
    w = sum(b for _, b in pairs)
    return sum(a * b for a, b in pairs) / w if w else None


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, float):
        return obj if isfinite(obj) else None
    return obj


def _eur(n: float) -> str:
    sign = "−" if n < 0 else ""
    v = abs(n)
    s = f"{v:,.0f}".replace(",", ".")
    if v < 100:
        s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}{s} €"


def _pct(n: float | None, digits: int = 1) -> str:
    if n is None:
        return "—"
    return f"{'−' if n < 0 else ''}{abs(n) * 100:.{digits}f} %".replace(".", ",")


def _pp(n: float | None) -> str:
    if n is None:
        return "—"
    sign = "+" if n > 0 else "−" if n < 0 else ""
    return f"{sign}{abs(n) * 100:.1f} Punkte".replace(".", ",")


def _fmt_month(d: date) -> str:
    return f"{'Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez'.split()[d.month - 1]} {d.year}"


def _de(d: date | None) -> str:
    return d.strftime("%d.%m.%Y") if d else "—"


# ---------------------------------------------------------------- Hauptfunktion

def analyze(csv_text: str, with_prices: bool = True, rf: float = RF_DEFAULT, extra_benchmarks: bool = True) -> dict:
    txs, warnings = load_transactions(csv_text)
    first_day = txs[0].day
    last_tx = max(t.day for t in txs)
    today = date.today()

    names: dict[str, str] = {}
    all_names: dict[str, list[str]] = defaultdict(list)
    ref_px: dict[str, list[tuple[str, float]]] = defaultdict(list)  # Handelspreise zur Symbolprüfung
    for t in txs:
        if t.isin and t.name:
            names[t.isin] = t.name
            if t.name not in all_names[t.isin]:
                all_names[t.isin].append(t.name)
        if t.isin and t.kind in ("buy", "sell", "security_transfer") and t.price > 0 and t.currency.upper() in ("EUR", ""):
            ref_px[t.isin].append((t.day.isoformat(), t.price))

    # ---- 1. Kurse laden (inkl. 400 Tage Vorlauf für 52-Wochen-Spannen)
    raw: dict[str, dict[str, float]] = {}
    bench_raw: dict[str, float] = {}
    extra_raw: dict[str, dict[str, float]] = {}
    price_isins = sorted({t.isin for t in txs if t.isin and t.kind in _PRICE_KINDS})
    if with_prices and price_isins:
        lookback = first_day - timedelta(days=400)
        print("Lade Kurse und Vergleichsindizes …")
        # Indizes parallel zu den Einzelkursen laden (spart auf Vercel ohne warmen Cache viel Zeit)
        from concurrent.futures import ThreadPoolExecutor

        bench_syms = {"__main__": BENCHMARK_SYMBOL}
        if extra_benchmarks:
            bench_syms.update({k: m["symbol"] for k, m in EXTRA_BENCHMARKS.items()})
        with ThreadPoolExecutor(max_workers=4) as pool:
            bench_futs = {k: pool.submit(benchmark_history, lookback, today, sym) for k, sym in bench_syms.items()}
            raw = histories_for([(i, list(reversed(all_names.get(i) or [i]))) for i in price_isins], lookback, today, refs=ref_px)
            for key, fut in bench_futs.items():
                try:
                    series = fut.result()
                except Exception as exc:  # noqa: BLE001
                    if key == "__main__":
                        warnings.append(f"MSCI-World-Kurs ({BENCHMARK_SYMBOL}) nicht geladen: {exc}")
                    else:
                        meta = EXTRA_BENCHMARKS[key]
                        warnings.append(f"Vergleichsindex {meta['name']} ({meta['symbol']}) nicht geladen: {exc}")
                    continue
                if key == "__main__":
                    bench_raw = series
                else:
                    extra_raw[key] = series
        if not bench_raw:
            extra_raw = {}
        for isin, sym in PROXIED.items():
            if isin in raw:
                warnings.append(
                    f"Für {names.get(isin, isin)} gibt es keine eigene Kurshistorie mehr. Näherung: Kursverlauf von {sym} "
                    "(gleicher Index), an jedem Handelstag auf deinen Handelspreis skaliert."
                )
    elif not with_prices:
        warnings.append(
            "Es wurden keine Börsenkurse geladen. Bewertet wird nur zu den Handelspreisen der CSV (stufenweise), "
            "Risiko-, Timing- und Benchmark-Auswertungen sind dadurch eingeschränkt."
        )
    mkt_last = [date.fromisoformat(k) for s in [*raw.values(), bench_raw] for k in s]
    end_day = max(last_tx, min(max(mkt_last), today)) if mkt_last else last_tx

    # ---- 2. Chronologisch nachbuchen
    sim = simulate(txs, end_day, warnings)
    calendar: list[date] = sim["calendar"]
    n = len(calendar)
    last_i = n - 1
    as_of = calendar[last_i]
    hist, canon, positions = sim["hist"], sim["canon"], sim["positions"]
    buy_cf, sell_cf, div_cash = sim["buy_cf"], sim["sell_cf"], sim["div_cash"]
    trade_px = sim["trade_px"]

    mk_dates: dict[str, list[date]] = {}
    mk_vals: dict[str, list[float]] = {}
    filled: dict[str, list[float | None]] = {}
    for isin in hist:
        pts = sorted((date.fromisoformat(k), float(v)) for k, v in (raw.get(isin) or {}).items() if v and v > 0)
        mk_dates[isin] = [d for d, _ in pts]
        mk_vals[isin] = [v for _, v in pts]
        merged = dict(trade_px.get(isin, {}))
        merged.update(dict(pts))
        filled[isin] = _ffill(calendar, merged)
        if with_prices and len(pts) < 20:
            warnings.append(
                f"Für {names.get(isin, isin)} gibt es keine Börsenkurse. Bewertet wird mit den Handelspreisen der CSV."
            )

    def bench_series(points: dict[str, float]) -> list[float | None]:
        return _ffill(calendar, {date.fromisoformat(k): float(v) for k, v in points.items() if v})

    fb = bench_series(bench_raw)
    has_bench = bool(fb[-1] and fb[0] is not None)
    fbx = {key: bench_series(s) for key, s in extra_raw.items() if s}
    if not has_bench:
        warnings.append("Ohne MSCI-World-Kurs gibt es keinen Benchmark-Vergleich.")

    # ---- 3. Bewertung je Tag (Fondstausch: alte ISIN wird der neuen zugeschlagen)
    val_c: dict[str, list[float]] = {}
    for isin, arr in hist.items():
        f = filled[isin]
        v = [0.0] * n
        for i in range(n):
            if abs(arr[i]) > 1e-10 and f[i]:
                v[i] = arr[i] * f[i]
        c = canon(isin)
        val_c[c] = [a + b for a, b in zip(val_c[c], v)] if c in val_c else v
    cf_c: dict[str, list[float]] = {}
    for isin, d in sim["cf_isin"].items():
        arr = cf_c.setdefault(canon(isin), [0.0] * n)
        for i, x in d.items():
            arr[i] += x
    values = [sum(v[i] for v in val_c.values()) for i in range(n)]
    cfs = [buy_cf[i] - sell_cf[i] - div_cash[i] for i in range(n)]  # extern: + Einzahlung, − Rückfluss
    cum_div, cum_cap, wealth = [], [], []
    cd = cc = 0.0
    for i in range(n):
        cd += div_cash[i]
        cc += buy_cf[i] - sell_cf[i]
        cum_div.append(cd)
        cum_cap.append(cc)
        wealth.append(values[i] + cd)

    zeros = [0.0] * n
    b_vals, b_short = _sim_bench(fb, buy_cf, sell_cf)
    bb_vals, _ = _sim_bench(fb, buy_cf, zeros)  # nur Käufe: Basis für den Einmalanlage-Vergleich

    # ---- 4. Zeitgewichtete Rendite (täglich verkettet, Geldflüsse zum Tagesende)
    start_i = next((i for i, v in enumerate(values) if v > 1), None)
    if start_i is None:
        raise ValueError("Es konnte kein Depotwert berechnet werden.")
    twr: list[float | None] = [None] * n
    r: list[float | None] = [None] * n
    rb: list[float | None] = [None] * n
    twr[start_i] = 100.0
    index = 100.0
    extreme: list[tuple] = []
    # Käufe/Verkäufe werden zum Ausführungskurs gebucht, der Depotwert aber zum Schlusskurs bewertet. Diese
    # Differenz je Handelstag herausrechnen, damit die Tagesrendite genau die Entwicklung der Vortagesbestände
    # (abzüglich Gebühren) misst. Früher: Modified Dietz mit Flüssen zur Tagesmitte – das verzerrte an Tagen mit
    # großen Kursbewegungen (Gegentest: Depot aus nur dem MSCI-World-ETF lag +0,25 Pkt. p. a. "vor" dem Index).
    slip = [0.0] * n
    for idx_t, t in enumerate(txs):
        if idx_t in sim["ignored"] or not t.isin or t.price <= 0 or t.kind not in ("buy", "sell", "security_transfer"):
            continue
        i = (t.day - first_day).days
        close = filled.get(t.isin, [None] * n)[i] if 0 <= i < n else None
        if close:
            signed = abs(t.shares) if (t.kind == "buy" or (t.kind == "security_transfer" and t.shares > 0)) else -abs(t.shares)
            slip[i] += signed * (close - t.price)
    for i in range(start_i + 1, n):
        bmv, emv, cf = values[i - 1], values[i], cfs[i]
        # Flüsse am Tagesende (Basis = Vortageswert). Ist der Vortagesbestand im Verhältnis zum Zufluss winzig
        # (z. B. Neustart nach Komplettverkauf), den Zufluss zur Basis zählen, damit Gebühren nicht explodieren.
        denom = bmv if bmv >= 0.2 * abs(cf) else bmv + max(cf, 0.0)
        ri = (emv - bmv - cf - slip[i]) / denom if denom > 1 else 0.0
        if not isfinite(ri):
            ri = 0.0
        if abs(ri) > 0.6 and (bmv > 50 or emv > 50):
            extreme.append((calendar[i], ri))
        r[i] = ri
        index *= 1.0 + ri
        twr[i] = index
        if has_bench and fb[i] and fb[i - 1]:
            rb[i] = fb[i] / fb[i - 1] - 1.0
    if extreme:
        d0, r0 = max(extreme, key=lambda x: abs(x[1]))
        warnings.append(
            f"Am {_de(d0)} springt der Depotwert um {r0 * 100:.0f} %. "
            "Das kann an einem fehlenden Kurs, einem Split oder einem unvollständigen Export liegen."
        )

    def idx_series(prices: list[float | None]) -> list[float | None]:
        base = prices[start_i]
        if not base:
            return [None] * n
        return [100.0 * p / base if (i >= start_i and p) else None for i, p in enumerate(prices)]

    btwr = idx_series(fb) if has_bench else [None] * n
    xtwr = {k: idx_series(v) for k, v in fbx.items()}

    def total(series: list[float | None]) -> float | None:
        v = series[last_i] if series else None
        return v / 100.0 - 1.0 if v else None

    twr_return, bench_return = total(twr), total(btwr)
    span_days = (calendar[last_i] - calendar[start_i]).days
    twr_ann = annualize(twr_return, span_days)
    bench_ann = annualize(bench_return, span_days)
    excess_ann = twr_ann - bench_ann if twr_ann is not None and bench_ann is not None else None
    extra_summary = {}
    for key, s in xtwr.items():
        tot = total(s)
        extra_summary[key] = {
            "name": EXTRA_BENCHMARKS[key]["name"], "symbol": EXTRA_BENCHMARKS[key]["symbol"],
            "twr": tot, "twr_ann": annualize(tot, span_days),
        }

    # ---- 5. Drawdown (auf dem TWR-Index, nicht auf dem Depotwert, damit Einzahlungen nichts verfälschen)
    drawdown: list[float | None] = [None] * n
    peak = 0.0
    for i in range(start_i, n):
        peak = max(peak, twr[i])
        drawdown[i] = twr[i] / peak - 1.0
    episodes = drawdown_episodes(calendar, twr)
    max_dd = min(d for d in drawdown if d is not None)
    current_dd = drawdown[last_i] or 0.0
    bench_episodes = drawdown_episodes(calendar, btwr, top=3) if has_bench else []

    # ---- 6. Zeiträume, Monate, Jahre
    def window_return(series: list[float | None], i0: int) -> float | None:
        if series[last_i] and series[i0]:
            return series[last_i] / series[i0] - 1.0
        return None

    periods = []
    for label, days in (("1 Monat", 30), ("3 Monate", 91), ("6 Monate", 182), ("Laufendes Jahr", -1),
                        ("1 Jahr", 365), ("3 Jahre", 1095), ("Seit Start", 0)):
        s = date(as_of.year - 1, 12, 31) if days == -1 else (as_of - timedelta(days=days) if days > 0 else calendar[start_i])
        if days > 0 and s < calendar[start_i]:
            continue
        i0 = max((s - first_day).days, start_i)
        p_ret, b_ret = window_return(twr, i0), window_return(btwr, i0)
        periods.append(
            {
                "label": label, "from": calendar[i0].isoformat(), "port": p_ret, "bench": b_ret,
                "excess": (p_ret - b_ret) if p_ret is not None and b_ret is not None else None,
                "extra": {k: window_return(s_, i0) for k, s_ in xtwr.items()},
            }
        )

    def grouped(yearly: bool) -> list[dict]:
        buckets: dict[str, dict] = {}
        for i in range(start_i + 1, n):
            d = calendar[i]
            key = f"{d.year}" if yearly else f"{d.year}-{d.month:02d}"
            b = buckets.setdefault(
                key, {"port": 1.0, "bench": 1.0, "bench_ok": False, "euro": 0.0, "buys": 0.0, "sells": 0.0,
                      "div": 0.0, "days": 0, "end": d, "x": defaultdict(lambda: 1.0)}
            )
            b["port"] *= 1.0 + r[i]
            if rb[i] is not None:
                b["bench"] *= 1.0 + rb[i]
                b["bench_ok"] = True
            for k, s_ in xtwr.items():
                if s_[i] and s_[i - 1]:
                    b["x"][k] *= s_[i] / s_[i - 1]
            b["euro"] += values[i] - values[i - 1] - cfs[i]
            b["buys"] += buy_cf[i]
            b["sells"] += sell_cf[i]
            b["div"] += div_cash[i]
            b["days"] += 1
            b["end"] = d
        rows = []
        for key in sorted(buckets):
            b = buckets[key]
            pr = b["port"] - 1.0
            br = (b["bench"] - 1.0) if b["bench_ok"] else None
            rows.append(
                {
                    "key": key,
                    "label": key if yearly else _fmt_month(date(int(key[:4]), int(key[5:7]), 1)),
                    "port": pr, "bench": br, "excess": (pr - br) if br is not None else None,
                    "euro": round(b["euro"], 2), "buys": round(b["buys"], 2), "sells": round(b["sells"], 2),
                    "dividends": round(b["div"], 2), "days": b["days"],
                    "extra": {k: v - 1.0 for k, v in b["x"].items()},
                }
            )
        return rows

    monthly, yearly = grouped(False), grouped(True)
    heatmap: dict[str, list[float | None]] = defaultdict(lambda: [None] * 12)
    for m in monthly:
        heatmap[m["key"][:4]][int(m["key"][5:7]) - 1] = m["port"]

    def streaks(sign: int) -> list[dict]:
        runs, cur = [], None
        for row in monthly:
            ex = row["excess"]
            ok = ex is not None and ((ex > 0.0005) if sign > 0 else (ex < -0.0005))
            if ok:
                if cur is None:
                    cur = {"from": row["label"], "to": row["label"], "port": 1.0, "bench": 1.0, "months": 0}
                cur["to"] = row["label"]
                cur["port"] *= 1.0 + row["port"]
                cur["bench"] *= 1.0 + row["bench"]
                cur["months"] += 1
            elif cur is not None:
                runs.append(cur)
                cur = None
        if cur:
            runs.append(cur)
        return [
            {"from": x["from"], "to": x["to"], "months": x["months"], "port": x["port"] - 1.0,
             "bench": x["bench"] - 1.0, "excess": x["port"] - x["bench"]}
            for x in runs
        ]

    beat, lag = streaks(1), streaks(-1)
    beat_months = sum(1 for m in monthly if m["excess"] is not None and m["excess"] > 0.0005)
    lag_months = sum(1 for m in monthly if m["excess"] is not None and m["excess"] < -0.0005)

    # gleitende 12-Monats-Rendite zum Monatsende
    rolling = []
    for i in range(start_i + 365, n):
        d = calendar[i]
        if i == last_i or (calendar[i + 1].month != d.month):
            p_ = b_ = None
            if twr[i] and twr[i - 365]:
                p_ = twr[i] / twr[i - 365] - 1.0
            if btwr[i] and btwr[i - 365]:
                b_ = btwr[i] / btwr[i - 365] - 1.0
            if p_ is not None:
                rolling.append({"date": d.isoformat(), "port": p_, "bench": b_})

    # ---- 7. Risiko
    rd, pr_, br_, rd_all, pr_all = [], [], [], [], []
    for i in range(start_i + 1, n):
        if calendar[i].weekday() >= 5 or r[i] is None:
            continue
        rd_all.append(calendar[i])
        pr_all.append(r[i])
        if rb[i] is not None:
            rd.append(calendar[i])
            pr_.append(r[i])
            br_.append(rb[i])
    risk = risk_stats(rd, pr_, br_, rf) if has_bench and len(pr_) >= 20 else risk_stats(rd_all, pr_all, None, rf)
    risk["max_drawdown"] = max_dd
    risk["calmar"] = (twr_ann / abs(max_dd)) if twr_ann is not None and max_dd < -0.001 else None

    # ---- 8. Positionen
    def bench_at(d: date) -> float | None:
        return fb[min(max((d - first_day).days, 0), n - 1)] if has_bench else None

    lots_by_isin: dict[str, list] = defaultdict(list)
    for lot in sim["lots"]:
        lots_by_isin[lot.isin].append(lot)
    div_ttm: dict[str, float] = defaultdict(float)
    cutoff = as_of - timedelta(days=365)
    for d in sim["div_records"]:
        if d["day"] > cutoff and d["isin"]:
            div_ttm[d["isin"]] += d["gross"]

    denoms = [None] * n
    for i in range(start_i + 1, n):
        dn = values[i - 1] + 0.5 * cfs[i]
        denoms[i] = dn if dn > 1 else None
    raw_contrib: dict[str, float] = {}
    for isin, v in val_c.items():
        cf = cf_c.get(isin) or [0.0] * n
        raw_contrib[isin] = sum((v[i] - v[i - 1] - cf[i]) / denoms[i] for i in range(start_i + 1, n) if denoms[i])
    contrib_sum = sum(raw_contrib.values())
    contrib_scale = (twr_return / contrib_sum) if twr_return is not None and abs(contrib_sum) > 1e-12 else 1.0

    holdings, closed = [], []
    for isin, p in positions.items():
        is_open = p.shares > 1e-6
        if not is_open and not (p.external_in > 1 or abs(p.realized) > 1 or abs(p.div_net) > 1):
            continue
        f = filled.get(isin)
        px = f[last_i] if f else None
        mv = p.shares * px if (px and is_open) else 0.0
        unrealized = (mv - p.cost) if is_open else 0.0
        profit = unrealized + p.realized + p.div_net
        flows = [(d, a) for d, a, _ in p.flows]
        if mv > 1:
            flows.append((as_of, mv))
        irr = xirr(flows, 60) if p.external_in > 1 else None
        b_flows, b_sh = [], 0.0
        if has_bench and p.external_in > 1:
            for d, amount, tag in sorted(p.flows, key=lambda x: (x[0], x[2] != "buy")):
                pxb = bench_at(d)
                if tag == "div" or not pxb:
                    continue
                if tag == "buy":
                    b_sh += -amount / pxb
                    b_flows.append((d, amount))
                else:
                    take = min(amount, b_sh * pxb)
                    b_sh = max(0.0, b_sh - take / pxb)
                    b_flows.append((d, take))
            if b_flows:
                b_flows.append((as_of, b_sh * fb[last_i]))
        b_irr = xirr(b_flows, 60) if b_flows else None
        ext = [l for l in lots_by_isin.get(isin, []) if l.external and (l.shares > 1e-9 if is_open else True)]
        w = [((l.cost if is_open else l.orig_cost), l.day.toordinal()) for l in ext]
        avg_day = date.fromordinal(round(_wmean([(o, c) for c, o in w]))) if w and sum(c for c, _ in w) > 0 else None
        row = {
            "isin": isin, "name": p.name, "bucket": bucket_of(p.name, isin),
            "shares": p.shares if is_open else 0.0, "price": px or 0.0, "value": mv,
            "cost": p.cost if is_open else 0.0, "avg_cost": (p.cost / p.shares) if is_open else 0.0,
            "unrealized": unrealized, "unrealized_pct": (unrealized / p.cost) if is_open and p.cost > 0 else None,
            "realized": p.realized, "dividends": p.div_gross, "dividends_net": p.div_net,
            "dividends_cash": p.div_cash, "withholding": p.div_tax, "taxes": p.div_tax,
            "fees": p.fees, "trade_tax": p.trade_tax, "profit": profit, "external_in": p.external_in,
            "proceeds": p.sell_proceeds,
            "simple_return": (profit / p.external_in) if p.external_in > 1 else None,
            "irr": irr, "bench_irr": b_irr,
            "alpha": (irr - b_irr) if irr is not None and b_irr is not None else None,
            "first": p.first_day.isoformat() if p.first_day else None,
            "last": p.last_day.isoformat() if p.last_day else None,
            "avg_buy_date": avg_day.isoformat() if avg_day else None,
            "holding_days": (as_of - avg_day).days if avg_day else None,
            "buys": p.buy_count, "sells": p.sell_count, "open": is_open,
            "yield_on_cost": (div_ttm.get(isin, 0.0) / p.cost) if is_open and p.cost > 0 else None,
            "contribution": raw_contrib.get(isin, 0.0) * contrib_scale,
            "domicile": isin[:2],
        }
        if is_open and mv < 0:
            warnings.append(f"{p.name}: negativer Bestand. Export unvollständig.")
        spark = []
        if p.first_day and f:
            seq = [x for x in f[max(0, (p.first_day - first_day).days):] if x]
            step = max(1, len(seq) // 28)
            spark = [round(x, 4) for x in seq[::step]][:28]
        row["spark"] = spark
        (holdings if is_open else closed).append(row)

    mv_total = sum(h["value"] for h in holdings)
    for h in holdings:
        h["weight"] = h["value"] / mv_total if mv_total else 0.0
    holdings.sort(key=lambda h: h["value"], reverse=True)
    closed.sort(key=lambda h: h["profit"], reverse=True)
    profit_total = sum(h["profit"] for h in holdings + closed)
    for row in holdings + closed:
        row["profit_share"] = (row["profit"] / profit_total) if profit_total > 0 else None

    external_total = sum(p.external_in for p in positions.values())
    proceeds_total = sum(p.sell_proceeds for p in positions.values())
    div_gross_total = sum(d["gross"] for d in sim["div_records"])
    div_net_total = sum(d["net"] for d in sim["div_records"])
    withholding_total = sum(d["tax"] for d in sim["div_records"])
    div_cash_total = sum(div_cash)
    net_invested = external_total - proceeds_total
    refunds_total = sum(a for _, a in sim["refunds"])
    fees_total = sum(sim["fees_by_year"].values())
    account_fees_total = sum(sim["account_fees_by_year"].values())
    other_taxes_total = sum(a for _, a in sim["other_taxes"])
    trade_tax_total = sum(sim["trade_tax_by_year"].values())
    # Guthabenzinsen gehören zum Konto, nicht zu den Wertpapieren: nicht in TWR/Index-Vergleich, aber im
    # Gesamtgewinn (wie "seit Kauf" in der Scalable-App, die auch Steuererstattungen mitzählt).
    interest_net = sum(x["net"] for x in sim["interest"])
    interest_tax = sum(x["tax"] for x in sim["interest"])
    interest_year: dict[int, float] = defaultdict(float)
    for x in sim["interest"]:
        interest_year[x["day"].year] += x["net"]
    profit_securities = profit_total
    profit_all = profit_total + interest_net + refunds_total - other_taxes_total

    # ---- 9. Portfolio-XIRR und Benchmark mit denselben Zahlungen
    def flows_of(include_div: bool) -> list[tuple[date, float]]:
        out = []
        for i in range(n):
            cf = buy_cf[i] - sell_cf[i] - (div_cash[i] if include_div else 0.0)
            if abs(cf) > 1e-6:
                out.append((calendar[i], -cf))
        return out

    port_flows = flows_of(True) + ([(as_of, values[last_i])] if values[last_i] > 1 else [])
    bench_flows = flows_of(False) + ([(as_of, b_vals[last_i])] if b_vals[last_i] > 1 else [])
    port_irr = xirr(port_flows)
    bench_irr = xirr(bench_flows) if has_bench else None

    # ---- 10. Kaufzeitpunkt: Lots, Timing-Qualität, Jahrgänge
    def window(isin: str, d0: date, d1: date) -> list[float]:
        ds = mk_dates.get(isin) or []
        return mk_vals[isin][bisect_left(ds, d0): bisect_right(ds, d1)] if ds else []

    def px_on(isin: str, d: date) -> float | None:
        ds = mk_dates.get(isin) or []
        k = bisect_right(ds, d) - 1
        return mk_vals[isin][k] if k >= 0 else None

    def timing_of(lot) -> dict | None:
        ds = mk_dates.get(lot.orig_isin) or []
        if len(ds) < 30 or lot.px <= 0:
            return None
        out: dict = {}
        w52 = window(lot.orig_isin, lot.day - timedelta(days=365), lot.day)
        if len(w52) >= 20 and max(w52) > min(w52):
            out["pct52w"] = min(1.0, max(0.0, (lot.px - min(w52)) / (max(w52) - min(w52))))
        w30 = window(lot.orig_isin, lot.day - timedelta(days=30), lot.day - timedelta(days=1))
        if len(w30) >= 5:
            out["vs_avg30_before"] = lot.px / (sum(w30) / len(w30)) - 1.0
        after = window(lot.orig_isin, lot.day, as_of)
        if len(after) >= 15:
            out["vs_avg_after"] = lot.px / (sum(after) / len(after)) - 1.0
        for h in (30, 90, 365):
            if lot.day + timedelta(days=h) <= as_of:
                p2 = px_on(lot.orig_isin, lot.day + timedelta(days=h))
                if p2:
                    out[f"fwd_{h}d"] = p2 / lot.px - 1.0
        return out or None

    b_now = fb[last_i] if has_bench else None
    open_lots, lot_rows_all = [], []
    for lot in sim["lots"]:
        f = filled.get(lot.isin)
        px_now = f[last_i] if f else None
        value_open = lot.shares * px_now if px_now else 0.0
        bp = bench_at(lot.day)
        bench_ret = (b_now / bp - 1.0) if (b_now and bp) else None
        tm = timing_of(lot) if lot.source == "buy" else None
        value_equiv = value_open + lot.sold_proceeds
        if lot.external:
            lot_rows_all.append((lot, value_equiv, tm, bench_ret, bp))
        if lot.shares > 1e-9 and px_now:
            ret = value_open / lot.cost - 1.0 if lot.cost > 0 else None
            days = (as_of - lot.day).days
            ann = annualize(ret, days, 90)
            b_ann = annualize(bench_ret, days, 90)
            open_lots.append(
                {
                    "isin": lot.isin, "name": names.get(lot.isin, lot.isin), "date": lot.day.isoformat(),
                    "source": lot.source, "shares": lot.shares, "buy_price": lot.cost / lot.shares,
                    "price": px_now, "cost": lot.cost, "value": value_open, "pnl": value_open - lot.cost,
                    "ret": ret, "days": days, "ret_ann": ann, "bench_ret": bench_ret,
                    "excess": (ret - bench_ret) if ret is not None and bench_ret is not None else None,
                    "excess_ann": (ann - b_ann) if ann is not None and b_ann is not None else None,
                    **(tm or {}),
                }
            )
    open_lots.sort(key=lambda x: x["date"])

    def vintage(key_fn) -> list[dict]:
        groups: dict[str, dict] = {}
        for lot, vq, tm, bret, bp in lot_rows_all:
            g = groups.setdefault(key_fn(lot.day), {"invested": 0.0, "value": 0.0, "bench": 0.0, "bench_ok": True, "n": 0, "age": 0.0})
            g["invested"] += lot.orig_cost
            g["value"] += vq
            g["n"] += 1
            g["age"] += (as_of - lot.day).days * lot.orig_cost
            if bret is None:
                g["bench_ok"] = False
            else:
                g["bench"] += lot.orig_cost * (1.0 + bret)
        rows = []
        for key in sorted(groups):
            g = groups[key]
            ret = g["value"] / g["invested"] - 1.0 if g["invested"] else None
            bret = (g["bench"] / g["invested"] - 1.0) if g["bench_ok"] and g["invested"] else None
            rows.append(
                {
                    "key": key, "buys": g["n"], "invested": g["invested"], "value": g["value"],
                    "profit": g["value"] - g["invested"], "ret": ret, "bench_ret": bret,
                    "excess": (ret - bret) if ret is not None and bret is not None else None,
                    "avg_age_days": g["age"] / g["invested"] if g["invested"] else None,
                    "ret_ann": annualize(ret, int(g["age"] / g["invested"]), 90) if g["invested"] else None,
                }
            )
        return rows

    vintages_year = vintage(lambda d: str(d.year))
    vintages_quarter = vintage(lambda d: f"{d.year}-Q{(d.month - 1) // 3 + 1}")

    tm_lots = [(lot, tm) for lot, _, tm, _, _ in lot_rows_all if tm and lot.source == "buy"]

    def tm_avg(key: str) -> float | None:
        return _wmean([(tm[key], lot.orig_cost) for lot, tm in tm_lots if key in tm])

    quality = None
    if tm_lots:
        with_after = [(lot, tm) for lot, tm in tm_lots if "vs_avg_after" in tm]
        with_30 = [(lot, tm) for lot, tm in tm_lots if "vs_avg30_before" in tm]
        quality = {
            "lots": len(tm_lots),
            "pct52w": tm_avg("pct52w"),
            "vs_avg30_before": tm_avg("vs_avg30_before"),
            "vs_avg_after": tm_avg("vs_avg_after"),
            "dip_share": (sum(lot.orig_cost for lot, tm in with_30 if tm["vs_avg30_before"] < 0)
                          / sum(lot.orig_cost for lot, _ in with_30)) if with_30 else None,
            "cheaper_than_after_share": (sum(lot.orig_cost for lot, tm in with_after if tm["vs_avg_after"] < 0)
                                         / sum(lot.orig_cost for lot, _ in with_after)) if with_after else None,
            "fwd_30d": tm_avg("fwd_30d"), "fwd_90d": tm_avg("fwd_90d"), "fwd_365d": tm_avg("fwd_365d"),
        }

        def brief(lot, tm):
            return {"date": lot.day.isoformat(), "name": names.get(lot.orig_isin, lot.orig_isin), "cost": lot.orig_cost,
                    "vs_avg_after": tm["vs_avg_after"], "pct52w": tm.get("pct52w")}

        ranked = sorted(with_after, key=lambda x: x[1]["vs_avg_after"])
        quality["best_buys"] = [brief(l, t) for l, t in ranked[:5]]
        quality["worst_buys"] = [brief(l, t) for l, t in ranked[::-1][:5]]

    ext_lots = [lot for lot, *_ in lot_rows_all]
    first_buy_i = min(((l.day - first_day).days for l in ext_lots), default=0)
    lump = None
    if has_bench and ext_lots and fb[first_buy_i]:
        invested_all = sum(l.orig_cost for l in ext_lots)
        lump_value = invested_all / fb[first_buy_i] * fb[last_i]
        lump = {
            "invested": invested_all, "lump_sum_value": lump_value, "staggered_value": bb_vals[last_i],
            "diff": bb_vals[last_i] - lump_value, "first_buy": calendar[first_buy_i].isoformat(),
        }
    avg_buy_day = _wmean([(l.day.toordinal(), l.orig_cost) for l in ext_lots])
    timing = {
        "twr": twr_return, "twr_ann": twr_ann, "irr": port_irr, "bench_irr": bench_irr,
        "timing_effect": (port_irr - twr_ann) if port_irr is not None and twr_ann is not None else None,
        "bench_same_flows_value": b_vals[last_i] if has_bench else None,
        "actual_wealth": wealth[last_i],
        "gap_eur": (wealth[last_i] - b_vals[last_i]) if has_bench else None,
        "lump_sum": lump,
        "avg_buy_date": date.fromordinal(round(avg_buy_day)).isoformat() if avg_buy_day else None,
        "avg_capital_age_days": (as_of.toordinal() - avg_buy_day) if avg_buy_day else None,
        "quality": quality,
    }

    # ---- 11. Verkäufe
    realized_rows, by_ref = [], defaultdict(list)
    for rr in sim["realized"]:
        d_buy, d_sell = rr["buy_day"], rr["sell_day"]
        b0, b1 = (bench_at(d_buy) if d_buy else None), bench_at(d_sell)
        f = filled.get(rr["isin"])
        px_now = f[last_i] if f and rr["isin"] not in sim["alias"] else None
        ret = rr["proceeds"] / rr["cost"] - 1.0 if rr["cost"] > 0 else None
        days = (d_sell - d_buy).days if d_buy else None
        bret = (b1 / b0 - 1.0) if (b0 and b1) else None
        out = {
            "isin": rr["isin"], "name": rr["name"], "buy_date": d_buy.isoformat() if d_buy else None,
            "sell_date": d_sell.isoformat(), "days": days, "shares": rr["shares"], "cost": rr["cost"],
            "proceeds": rr["proceeds"], "gain": rr["gain"], "ret": ret, "bench_ret": bret,
            "excess": (ret - bret) if ret is not None and bret is not None else None,
            "after_sale_ret": (px_now / rr["sell_price"] - 1.0) if px_now and rr["sell_price"] else None,
        }
        realized_rows.append(out)
        by_ref[rr["ref"] or f"{rr['isin']}{d_sell}"].append(out)
    realized_rows.sort(key=lambda x: x["sell_date"])
    sale_gains = [sum(x["gain"] for x in v) for v in by_ref.values()]
    sale_after = [x["after_sale_ret"] for v in by_ref.values() for x in v[:1] if x["after_sale_ret"] is not None]
    hold_days = [x["days"] for x in realized_rows if x["days"] is not None]
    selling = {
        "sales": len(by_ref), "winners": sum(1 for g in sale_gains if g > 0), "losers": sum(1 for g in sale_gains if g < 0),
        "win_rate": (sum(1 for g in sale_gains if g > 0) / len(sale_gains)) if sale_gains else None,
        "realized_total": sum(x["gain"] for x in realized_rows),
        "avg_holding_days": _mean(hold_days), "median_holding_days": median(hold_days) if hold_days else None,
        "avg_after_sale_ret": _mean(sale_after),
        "sold_then_rose": sum(1 for x in sale_after if x > 0), "sold_then_fell": sum(1 for x in sale_after if x < 0),
    }

    # ---- 12. Dividenden, Kosten, Cashflows
    div_year: dict[int, dict] = defaultdict(lambda: {"gross": 0.0, "net": 0.0, "tax": 0.0, "n": 0, "reinvested": 0.0})
    div_month: dict[str, float] = defaultdict(float)
    div_pos: dict[str, dict] = defaultdict(lambda: {"gross": 0.0, "net": 0.0, "tax": 0.0, "n": 0, "ttm": 0.0})
    for d in sim["div_records"]:
        y = div_year[d["day"].year]
        y["gross"] += d["gross"]; y["net"] += d["net"]; y["tax"] += d["tax"]; y["n"] += 1
        if d["reinvested"]:
            y["reinvested"] += d["net"]
        div_month[d["day"].strftime("%Y-%m")] += d["net"]
        key = d["isin"] or "—"
        q = div_pos[key]
        q["gross"] += d["gross"]; q["net"] += d["net"]; q["tax"] += d["tax"]; q["n"] += 1
        if d["day"] > cutoff:
            q["ttm"] += d["gross"]
    held = {h["isin"]: h for h in holdings}
    dividends = {
        "interest": {"net": round(interest_net, 2), "tax": round(interest_tax, 2),
                     "by_year": [{"year": y, "net": round(v, 2)} for y, v in sorted(interest_year.items())]},
        "gross": div_gross_total, "net": div_net_total, "withholding": withholding_total,
        "tax_rate": (withholding_total / div_gross_total) if div_gross_total > 0 else None,
        "cash": div_cash_total, "reinvested": div_net_total - div_cash_total,
        "ttm_gross": sum(q["ttm"] for q in div_pos.values()),
        "yield_on_cost_ttm": (sum(q["ttm"] for k, q in div_pos.items() if k in held) / sum(h["cost"] for h in holdings))
        if holdings and sum(h["cost"] for h in holdings) > 0 else None,
        "by_year": [{"year": y, **{k: round(v, 2) for k, v in div_year[y].items()}} for y in sorted(div_year)],
        "by_month": [{"month": m, "net": round(v, 2)} for m, v in sorted(div_month.items())],
        "by_position": sorted(
            [
                {"isin": k, "name": names.get(k, k) if k != "—" else "Zinsen", "open": k in held,
                 "gross": q["gross"], "net": q["net"], "tax": q["tax"], "payments": q["n"],
                 "tax_rate": (q["tax"] / q["gross"]) if q["gross"] > 0 else None, "ttm_gross": q["ttm"],
                 "yield_on_cost": (q["ttm"] / held[k]["cost"]) if k in held and held[k]["cost"] > 0 else None}
                for k, q in div_pos.items()
            ],
            key=lambda x: x["net"], reverse=True,
        ),
    }

    years = sorted(set(sim["fees_by_year"]) | set(sim["account_fees_by_year"]) | set(sim["trade_tax_by_year"])
                   | set(div_year) | {d.year for d, _ in sim["refunds"]})
    costs = {
        "fees": fees_total, "account_fees": account_fees_total, "trade_tax": trade_tax_total,
        "withholding": withholding_total, "refunds": refunds_total, "other_taxes": other_taxes_total,
        "fees_pct_invested": (fees_total / external_total) if external_total else None,
        "by_year": [
            {"year": y, "fees": sim["fees_by_year"].get(y, 0.0), "account_fees": sim["account_fees_by_year"].get(y, 0.0),
             "trade_tax": sim["trade_tax_by_year"].get(y, 0.0),
             "withholding": div_year[y]["tax"] if y in div_year else 0.0,
             "refunds": sum(a for d, a in sim["refunds"] if d.year == y)}
            for y in years
        ],
    }

    cash_m: dict[str, dict] = defaultdict(lambda: {"buys": 0.0, "sells": 0.0, "dividends": 0.0})
    for i in range(n):
        k = calendar[i].strftime("%Y-%m")
        cash_m[k]["buys"] += buy_cf[i]; cash_m[k]["sells"] += sell_cf[i]; cash_m[k]["dividends"] += div_cash[i]
    cum, cashflows = 0.0, []
    for k in sorted(cash_m):
        c = cash_m[k]
        cum += c["buys"] - c["sells"]
        cashflows.append({"month": k, **{a: round(b, 2) for a, b in c.items()},
                          "net": round(c["buys"] - c["sells"], 2), "cum_net": round(cum, 2)})

    buy_sizes = [l.orig_cost for l in ext_lots if l.source == "buy"]
    months_with_buys = sorted({l.day.strftime("%Y-%m") for l in ext_lots})
    span_months = max(1.0, (calendar[last_i] - first_day).days / 30.44)
    avg_value = _mean([v for v in values[start_i:] if v > 0]) or 0.0
    behavior = {
        "buys": len(buy_sizes), "sells": selling["sales"],
        "avg_buy": _mean(buy_sizes), "median_buy": median(buy_sizes) if buy_sizes else None,
        "max_buy": max(buy_sizes) if buy_sizes else None, "total_bought": external_total,
        "active_months": len(months_with_buys), "span_months": span_months,
        "avg_monthly_net": net_invested / span_months,
        "median_monthly_buy": median([cash_m[m]["buys"] for m in months_with_buys if cash_m[m]["buys"] > 0]) if months_with_buys else None,
        "turnover": (proceeds_total / avg_value) if avg_value else None,
        "positions_open": len(holdings), "positions_closed": len(closed),
        "by_weekday": [sum(1 for l in ext_lots if l.day.weekday() == w) for w in range(5)],
    }

    # ---- 13. Allokation
    hhi = sum(h["weight"] ** 2 for h in holdings)
    buckets = []
    for label in ("ETF", "Einzelaktie", "Rohstoffe", "Krypto"):
        group = [h for h in holdings if h["bucket"] == label]
        if group:
            buckets.append(
                {
                    "label": label, "value": sum(h["value"] for h in group), "weight": sum(h["weight"] for h in group),
                    "profit": sum(h["profit"] for h in group) + sum(c["profit"] for c in closed if c["bucket"] == label),
                    "contribution": sum(h["contribution"] for h in group)
                    + sum(c["contribution"] for c in closed if c["bucket"] == label),
                }
            )
    dom: dict[str, float] = defaultdict(float)
    for h in holdings:
        dom[h["domicile"]] += h["weight"]
    top = lambda k: sum(h["weight"] for h in holdings[:k])  # noqa: E731
    allocation = {
        "hhi": hhi, "effective_n": (1.0 / hhi) if hhi else None, "top1": top(1), "top3": top(3), "top5": top(5), "top10": top(10),
        "domicile": sorted(({"code": k, "weight": v} for k, v in dom.items()), key=lambda x: -x["weight"]),
    }
    bucket_of_isin = {isin: bucket_of(names.get(isin, isin), isin) for isin in val_c}
    alloc_hist = []
    for i in range(start_i, n):
        d = calendar[i]
        if i == last_i or calendar[i + 1].month != d.month:
            row = defaultdict(float)
            for isin, v in val_c.items():
                if v[i] > 0:
                    row[bucket_of_isin[isin]] += v[i]
            alloc_hist.append({"date": d.isoformat(), "total": values[i], **{k: round(v, 2) for k, v in row.items()}})

    insights = _insights(
        first=calendar[start_i], last=as_of, twr_return=twr_return, twr_ann=twr_ann, bench_return=bench_return,
        bench_ann=bench_ann, excess_ann=excess_ann, port_irr=port_irr, bench_irr=bench_irr, wealth=wealth[last_i],
        bench_mv=b_vals[last_i] if has_bench else 0.0, profit=profit_total, div_gross=div_gross_total,
        div_cash=div_cash_total, fees=fees_total, account_fees=account_fees_total, withholding=withholding_total, refunds=refunds_total,
        monthly=monthly, beat_months=beat_months, lag_months=lag_months, beat=beat, best_month=max((m for m in monthly if m["excess"] is not None), key=lambda m: m["excess"], default=None),
        worst_month=min((m for m in monthly if m["excess"] is not None), key=lambda m: m["excess"], default=None),
        episodes=episodes, current_dd=current_dd, holdings=holdings, closed=closed, buckets=buckets, top5=top(5),
        b_shortfall=b_short, timing=timing, risk=risk, selling=selling, vintages=vintages_year,
    )

    cut = [i for i in range(start_i, n)]
    rnd = lambda xs, nd=2: [round(xs[i], nd) if xs[i] is not None else None for i in cut]  # noqa: E731
    series = {
        "dates": [calendar[i].isoformat() for i in cut], "value": rnd(values), "wealth": rnd(wealth),
        "benchmark_value": rnd(b_vals) if has_bench else [None] * len(cut), "net_invested": rnd(cum_cap),
        "profit": [round(wealth[i] - cum_cap[i], 2) for i in cut], "twr": rnd(twr), "bench_twr": rnd(btwr),
        "drawdown": rnd(drawdown, 4), "extra": {k: rnd(v) for k, v in xtwr.items()},
    }

    return _clean(
        {
            "as_of": as_of.isoformat(), "first": calendar[start_i].isoformat(), "last_tx": last_tx.isoformat(),
            "transactions": len(txs), "prices_loaded": bool(raw) and has_bench,
            "benchmark": {"name": BENCHMARK_NAME, "symbol": BENCHMARK_SYMBOL, "isin": BENCHMARK_ISIN},
            "benchmarks_extra": extra_summary,
            "kpis": {
                "value": round(values[last_i], 2), "wealth": round(wealth[last_i], 2),
                "benchmark_value": round(b_vals[last_i], 2) if has_bench else None,
                "timing_gap": round(wealth[last_i] - b_vals[last_i], 2) if has_bench else None,
                # Gewinn gesamt: Wertpapiere (Kurs, realisiert, Dividenden) + Zinsen + Steuererstattungen
                "profit": round(profit_all, 2), "profit_securities": round(profit_securities, 2),
                "interest": round(interest_net, 2), "profit_after_tax": round(profit_all, 2),
                "profit_before_withholding": round(profit_total + withholding_total, 2),
                # nach Kontoentgelten und separat gebuchten Steuern/Erstattungen (Verlustverrechnung)
                "profit_net": round(profit_all - account_fees_total, 2),
                "account_fees": round(account_fees_total, 2), "other_taxes": round(other_taxes_total, 2),
                "net_invested": round(net_invested, 2), "external_in": round(external_total, 2),
                "proceeds": round(proceeds_total, 2), "twr": twr_return, "twr_ann": twr_ann,
                "bench_twr": bench_return, "bench_twr_ann": bench_ann, "excess_ann": excess_ann,
                "irr": port_irr, "bench_irr": bench_irr, "dividends": round(div_gross_total, 2),
                "dividends_net": round(div_net_total, 2), "dividends_cash": round(div_cash_total, 2),
                "fees": round(fees_total, 2), "taxes": round(withholding_total, 2), "trade_tax": round(trade_tax_total, 2),
                "tax_refunds": round(refunds_total, 2), "max_drawdown": max_dd, "current_drawdown": current_dd,
                "beat_months": beat_months, "lag_months": lag_months, "months": len(monthly),
                "hhi": hhi, "top5": top(5), "span_days": span_days,
                "sharpe": risk.get("sharpe"), "vol_ann": risk.get("vol_ann"), "beta": risk.get("beta"),
            },
            "periods": periods, "series": series, "monthly": monthly, "yearly": yearly, "heatmap": dict(heatmap),
            "rolling_1y": rolling, "streaks_ahead": beat, "streaks_behind": lag,
            "risk": risk, "drawdowns": episodes, "drawdowns_benchmark": bench_episodes,
            "holdings": holdings, "closed": closed, "buckets": buckets, "allocation": allocation,
            "allocation_history": alloc_hist, "lots": open_lots, "vintages": {"year": vintages_year, "quarter": vintages_quarter},
            "timing": timing, "realized": realized_rows, "selling": selling, "dividends": dividends, "costs": costs,
            "cashflows": cashflows, "behavior": behavior, "insights": insights, "warnings": list(dict.fromkeys(warnings)),
            "counts": {
                "buys": sim["counts"].get("buys", 0), "sells": sim["counts"].get("sells", 0),
                "dividends": sim["counts"].get("distributions", 0), "reinvested": len(sim["dist_reinvested"]),
            },
            "assumptions": {
                "rf": rf, "dividend_amount": "netto (Bruttobetrag = amount + tax)", "cost_basis": "FIFO",
                "drawdown": "auf zeitgewichtetem Index", "volatility": "Handelstage Mo–Fr, 252 Tage/Jahr",
            },
        }
    )


# ---------------------------------------------------------------- Texte

def _insights(**k) -> list[dict]:
    out: list[dict] = []

    def add(tone: str, title: str, text: str) -> None:
        out.append({"tone": tone, "title": title, "text": text})

    first, last = _de(k["first"]), _de(k["last"])
    twr, btwr = k["twr_return"], k["bench_return"]
    if twr is not None and btwr is not None:
        gap = twr - btwr
        if gap > 0.005:
            add("good", "Zeitgewichtet vor dem MSCI World",
                f"Seit dem {first} liegt die zeitgewichtete Rendite bei {_pct(twr)} ({_pct(k['twr_ann'])} p. a.). "
                f"Der MSCI World kam auf {_pct(btwr)} ({_pct(k['bench_ann'])} p. a.), Vorsprung {_pp(k['excess_ann'])} pro Jahr. "
                "Zeitgewichtet heißt: Ein- und Auszahlungen verfälschen den Vergleich nicht.")
        elif gap < -0.005:
            add("bad", "Zeitgewichtet hinter dem MSCI World",
                f"Seit dem {first} liegt die zeitgewichtete Rendite bei {_pct(twr)} ({_pct(k['twr_ann'])} p. a.), "
                f"der MSCI World bei {_pct(btwr)} ({_pct(k['bench_ann'])} p. a.). Rückstand: {_pp(k['excess_ann'])} pro Jahr.")
        else:
            add("neutral", "Zeitgewichtet nah am MSCI World",
                f"Seit dem {first} liegt das Depot mit {_pct(twr)} praktisch auf dem MSCI World ({_pct(btwr)}).")
    elif twr is not None:
        add("neutral", "Zeitgewichtete Rendite", f"Seit dem {first}: {_pct(twr)} ({_pct(k['twr_ann'])} p. a.).")

    t = k["timing"]
    if t.get("bench_same_flows_value") and k["bench_mv"] > 1:
        gap_eur = k["wealth"] - k["bench_mv"]
        tone, title = ("good", "Dieselben Käufe schlagen den MSCI World") if gap_eur > 50 else (
            ("bad", "Dieselben Käufe liegen hinter dem MSCI World") if gap_eur < -50 else
            ("neutral", "Dieselben Käufe liegen dicht am MSCI World"))
        add(tone, title,
            f"Jeder Kauf und Verkauf wurde gedanklich am selben Tag in den MSCI World gelegt. Das Alternativdepot wäre am {last} "
            f"{_eur(k['bench_mv'])} wert. Dein Depot inklusive ausgezahlter Dividenden steht bei {_eur(k['wealth'])}, "
            f"Differenz {_eur(gap_eur)}. Hier zählt, wann du wie viel gekauft hast.")

    if k["port_irr"] is not None:
        extra = ""
        if k["bench_irr"] is not None:
            extra = (f" Dieselben Zahlungen im MSCI World hätten {_pct(k['bench_irr'])} p. a. gebracht "
                     f"(Differenz {_pp(k['port_irr'] - k['bench_irr'])}).")
        add("neutral", "Kapitalgewichtet, also mit Kaufzeitpunkt",
            f"Die interne Rendite auf dein eingesetztes Geld beträgt {_pct(k['port_irr'])} pro Jahr; sie gewichtet, wann Kapital "
            "ins Depot kam. Zeit- und Kapitalgewichtung können auseinanderliegen, wenn Einzahlungen ungleich über die Zeit verteilt sind." + extra)
    te = t.get("timing_effect")
    if te is not None and abs(te) > 0.01:
        add("good" if te > 0 else "bad", "Timing-Effekt",
            f"Die kapitalgewichtete Rendite liegt {_pp(abs(te))} {'über' if te > 0 else 'unter'} der zeitgewichteten. "
            + ("Mehr Geld war in den starken Phasen investiert." if te > 0 else "Mehr Geld war in den schwächeren Phasen investiert."))
    ls = t.get("lump_sum")
    if ls:
        d = ls["diff"]
        add("neutral", "Gestaffelt kaufen vs. Einmalanlage",
            f"{_eur(ls['invested'])} Gesamtkäufe, gestaffelt wie bei dir, wären im MSCI World {_eur(ls['staggered_value'])} wert. "
            f"Alles am {_de(date.fromisoformat(ls['first_buy']))} auf einmal wären {_eur(ls['lump_sum_value'])}. "
            f"Das Staffeln {'brachte' if d >= 0 else 'kostete'} {_eur(abs(d))}.")
    q = t.get("quality")
    if q and q.get("vs_avg_after") is not None:
        v = q["vs_avg_after"]
        add("good" if v < -0.005 else "bad" if v > 0.005 else "neutral", "Kaufpreis gegenüber dem späteren Kursverlauf",
            f"Im Schnitt (gewichtet nach Betrag) hast du {_pct(abs(v))} {'unter' if v < 0 else 'über'} dem Durchschnittskurs "
            f"gekauft, der danach bis heute galt. "
            + (f"Ein Kauf lag im Mittel bei {_pct(q['pct52w'], 0)} der 52-Wochen-Spanne (0 % = Tief, 100 % = Hoch)." if q.get("pct52w") is not None else ""))

    months = len(k["monthly"])
    if months and (k["beat_months"] or k["lag_months"]):
        longest = max(k["beat"], key=lambda s: s["months"]) if k["beat"] else None
        add("good" if k["beat_months"] > k["lag_months"] else "bad" if k["beat_months"] < k["lag_months"] else "neutral",
            f"In {k['beat_months']} von {months} Monaten vor dem Index",
            f"Das Depot lag in {k['beat_months']} Monaten vor dem MSCI World und in {k['lag_months']} dahinter. "
            + (f"Längste Siegesserie: {longest['from']} bis {longest['to']} ({longest['months']} Monate, {_pp(longest['excess'])})."
               if longest else "Es gab keine mehrmonatige Phase mit Vorsprung."))
    bm, wm = k["best_month"], k["worst_month"]
    if bm and wm:
        add("neutral", "Stärkster und schwächster Monat gegen den Index",
            f"Größter Vorsprung: {bm['label']} mit {_pct(bm['port'])} gegen {_pct(bm['bench'])} ({_pp(bm['excess'])}). "
            f"Größter Rückstand: {wm['label']} mit {_pct(wm['port'])} gegen {_pct(wm['bench'])} ({_pp(wm['excess'])}).")

    risk = k["risk"]
    if risk.get("vol_ann") is not None:
        txt = f"Schwankung {_pct(risk['vol_ann'])} p. a."
        if risk.get("sharpe") is not None:
            txt += " Sharpe-Ratio " + f"{risk['sharpe']:.2f}".replace(".", ",") + "."
        if risk.get("beta") is not None:
            txt += " Beta zum MSCI World " + f"{risk['beta']:.2f}".replace(".", ",") + "."
        add("neutral", "Risiko", txt + f" Größter Tagesverlust {_pct(risk['worst_day']['ret'])} am {_de(date.fromisoformat(risk['worst_day']['date']))}.")
    eps = k["episodes"]
    if eps:
        e = eps[0]
        rec = f"erholt nach {e['days_to_recover']} Tagen" if e["days_to_recover"] is not None else "noch nicht erholt"
        add("bad" if e["depth"] < -0.2 else "neutral", f"Größter Rückgang {_pct(e['depth'])}",
            f"Vom Hoch am {_de(date.fromisoformat(e['peak']))} bis zum Tief am {_de(date.fromisoformat(e['trough']))} ({rec}). "
            f"Aktuell {_pct(k['current_dd'])} unter dem Hoch. Gemessen auf der zeitgewichteten Kurve, Einzahlungen zählen nicht als Gewinn.")

    by_profit = sorted(k["holdings"] + k["closed"], key=lambda h: h["profit"], reverse=True)
    if by_profit:
        add("neutral", "Wo der Gewinn herkommt",
            f"Größter Beitrag: {by_profit[0]['name']} mit {_eur(by_profit[0]['profit'])}. "
            f"Schwächster: {by_profit[-1]['name']} mit {_eur(by_profit[-1]['profit'])}. "
            f"Summe aller Positionen: {_eur(k['profit'])} (Kursgewinne, realisiert und unrealisiert, plus Netto-Dividenden).")
    ahead = [h for h in k["holdings"] if h["alpha"] is not None and h["alpha"] > 0.005]
    behind = [h for h in k["holdings"] if h["alpha"] is not None and h["alpha"] < -0.005]
    if ahead or behind:
        txt = f"{len(ahead)} offene Positionen liegen bei gleicher Einzahlung über dem MSCI World, {len(behind)} darunter. "
        if ahead:
            txt += "Vorne: " + ", ".join(h["name"] for h in sorted(ahead, key=lambda h: -h["alpha"])[:4]) + ". "
        if behind:
            txt += "Dahinter: " + ", ".join(h["name"] for h in sorted(behind, key=lambda h: h["alpha"])[:4]) + "."
        add("neutral", "Welche Werte den Index schlagen", txt.strip())
    if k["buckets"]:
        add("neutral", "Mischung", "Aktuelles Depot: " + "; ".join(
            f"{b['label']} {_pct(b['weight'], 0)} ({_eur(b['profit'])} Gewinn)" for b in k["buckets"]) + ".")
    if k["holdings"]:
        h0 = k["holdings"][0]
        add("neutral", "Konzentration" if k["top5"] > 0.75 else "Größte Position",
            f"Die fünf größten Positionen stellen {_pct(k['top5'], 0)} des Depotwerts. "
            f"Größte Position ist {h0['name']} mit {_pct(h0['weight'], 0)} ({_eur(h0['value'])}).")
    add("neutral", "Ausschüttungen, Gebühren, Steuern",
        f"Dividenden brutto {_eur(k['div_gross'])}, darauf einbehaltene Steuern (Quellen- und Kapitalertragsteuer) {_eur(k['withholding'])}, davon {_eur(k['div_cash'])} netto nicht wieder angelegt. "
        f"Ordergebühren {_eur(k['fees'])}, Kontoentgelte {_eur(k['account_fees'])}" + (f", Steuererstattungen {_eur(k['refunds'])}" if k["refunds"] else "") + ".")
    s = k["selling"]
    if s["sales"]:
        add("neutral", "Verkäufe",
            f"{s['sales']} Verkäufe, davon {s['winners']} mit Gewinn. Realisiert (FIFO) {_eur(s['realized_total'])}."
            + (f" Seit dem Verkauf haben sich {s['sold_then_rose']} der verkauften Werte weiter erholt, {s['sold_then_fell']} sind weiter gefallen."
               if (s["sold_then_rose"] or s["sold_then_fell"]) else ""))
    under = sorted([h for h in k["holdings"] if h["unrealized"] < -1], key=lambda h: h["unrealized"])
    if under:
        add("bad", f"{len(under)} Positionen unter dem Einstand",
            "Am tiefsten: " + ", ".join(f"{h['name']} ({_eur(h['unrealized'])})" for h in under[:4]) + ".")
    if k["b_shortfall"] > 100:
        add("neutral", "Hinweis zum Vergleichsdepot",
            "Bei einzelnen Verkäufen war das gedachte MSCI-Depot kleiner als der Verkaufserlös. Verkauft wurde dann nur, was dort vorhanden war.")
    return out
