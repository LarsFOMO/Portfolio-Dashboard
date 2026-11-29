"""Kommandozeile + HTML-Report für die Portfolio-Auswertung.

    python report.py Transaktionen.csv                 # holt Kurse von Yahoo, schreibt report.html
    python report.py Transaktionen.csv --offline       # nur Handelspreise aus der CSV
    python report.py Transaktionen.csv --json out.json # zusätzlich das komplette Ergebnis als JSON
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from html import escape
from pathlib import Path

from analyzer import analyze

PORT, BENCH = "#2563eb", "#94a3b8"
EXTRA_COLORS = ["#f59e0b", "#10b981", "#a855f7"]


# ---------------------------------------------------------------- Formatierung

def eur(x, sign=False) -> str:
    if x is None:
        return "—"
    s = f"{abs(x):,.0f}".replace(",", ".") if abs(x) >= 100 else f"{abs(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'−' if x < 0 else '+' if sign and x > 0 else ''}{s} €"


def pct(x, d=1, sign=False) -> str:
    if x is None:
        return "—"
    return f"{'−' if x < 0 else '+' if sign and x > 0 else ''}{abs(x) * 100:.{d}f} %".replace(".", ",")


def num(x, d=2) -> str:
    return "—" if x is None else f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def dde(s) -> str:
    return date.fromisoformat(s).strftime("%d.%m.%Y") if s else "—"


def cls(x) -> str:
    return "" if x is None else ("pos" if x > 0 else "neg" if x < 0 else "")


def cell(text, x=None) -> str:
    c = cls(x)
    return f'<td class="n {c}">{text}</td>'


def table(headers: list[str], rows: list[list], first_text=True, small=False) -> str:
    th = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = []
    for row in rows:
        tds = []
        for j, v in enumerate(row):
            if isinstance(v, tuple):  # (Text, Wert für Farbe)
                tds.append(cell(v[0], v[1]))
            elif j == 0 and first_text:
                tds.append(f"<td>{v}</td>")
            else:
                tds.append(f'<td class="n">{v}</td>')
        body.append("<tr>" + "".join(tds) + "</tr>")
    return f'<div class="tw"><table class="{"sm" if small else ""}"><thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def kpi(label: str, value: str, sub: str = "", tone: str = "") -> str:
    return f'<div class="kpi"><div class="kl">{escape(label)}</div><div class="kv {tone}">{value}</div><div class="ks">{sub}</div></div>'


# ---------------------------------------------------------------- Diagramme (reines SVG)

def line_chart(dates: list[str], series: list[tuple[str, list, str]], fmt=lambda v: f"{v:,.0f}", height=260, zero=None) -> str:
    W, H, L, R, T, B = 900, height, 58, 12, 10, 24
    n = len(dates)
    step = max(1, n // 450)
    ix = list(range(0, n, step))
    if ix[-1] != n - 1:
        ix.append(n - 1)
    vals = [v for _, s, _ in series for v in (s[i] for i in ix) if v is not None]
    if not vals:
        return '<p class="muted">Keine Daten.</p>'
    lo, hi = min(vals), max(vals)
    if zero is not None:
        lo, hi = min(lo, zero), max(hi, zero)
    pad = (hi - lo) * 0.06 or 1
    lo, hi = lo - pad, hi + pad
    X = lambda k: L + (W - L - R) * k / max(1, n - 1)  # noqa: E731
    Y = lambda v: T + (H - T - B) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img">']
    for g in range(5):
        v = lo + (hi - lo) * g / 4
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end" class="ax">{escape(fmt(v))}</text>')
    if zero is not None:
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(zero):.1f}" y2="{Y(zero):.1f}" class="zero"/>')
    last_year = None
    for k, d in enumerate(dates):
        if d[:4] != last_year:
            last_year = d[:4]
            out.append(f'<text x="{X(k):.1f}" y="{H - 6}" class="ax">{last_year}</text>')
    for label, s, color in series:
        path, pen = [], False
        for i in ix:
            if s[i] is None:
                pen = False
                continue
            path.append(f'{"L" if pen else "M"}{X(i):.1f},{Y(s[i]):.1f}')
            pen = True
        out.append(f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="1.8"/>')
    out.append("</svg>")
    legend = "".join(f'<span class="lg"><i style="background:{c}"></i>{escape(l)}</span>' for l, _, c in series)
    return f'<div class="legend">{legend}</div>' + "".join(out)


def bars(labels: list[str], values: list[float], fmt=eur, color_by_sign=True, height=200) -> str:
    if not values:
        return ""
    W, H, T, B = 900, height, 10, 26
    lo, hi = min(0, min(values)), max(0, max(values))
    span = (hi - lo) or 1
    bw = (W - 20) / len(values)
    y0 = T + (H - T - B) * hi / span
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart">', f'<line x1="10" x2="{W - 10}" y1="{y0:.1f}" y2="{y0:.1f}" class="zero"/>']
    for k, v in enumerate(values):
        h = (H - T - B) * abs(v) / span
        y = y0 - h if v >= 0 else y0
        col = ("#16a34a" if v >= 0 else "#dc2626") if color_by_sign else PORT
        out.append(f'<rect x="{10 + k * bw + 1:.1f}" y="{y:.1f}" width="{max(1, bw - 2):.1f}" height="{h:.1f}" fill="{col}"><title>{escape(labels[k])}: {escape(fmt(v))}</title></rect>')
        if len(values) <= 24 or k % max(1, len(values) // 12) == 0:
            out.append(f'<text x="{10 + k * bw + bw / 2:.1f}" y="{H - 8}" text-anchor="middle" class="ax">{escape(labels[k][-5:] if len(labels[k]) > 7 else labels[k])}</text>')
    out.append("</svg>")
    return "".join(out)


def stacked(hist: list[dict], keys: list[str]) -> str:
    colors = {"ETF": PORT, "Einzelaktie": "#f59e0b", "Rohstoffe": "#10b981", "Krypto": "#a855f7"}
    W, H, T, B = 900, 220, 8, 22
    hist = hist[-36:]
    mx = max((h["total"] for h in hist), default=1) or 1
    bw = (W - 20) / max(1, len(hist))
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart">']
    for k, h in enumerate(hist):
        y = H - B
        for key in keys:
            v = h.get(key, 0) or 0
            hh = (H - T - B) * v / mx
            y -= hh
            out.append(f'<rect x="{10 + k * bw + 1:.1f}" y="{y:.1f}" width="{max(1, bw - 2):.1f}" height="{hh:.1f}" fill="{colors.get(key, BENCH)}"><title>{h["date"]} {escape(key)}: {eur(v)}</title></rect>')
        if k % 6 == 0:
            out.append(f'<text x="{10 + k * bw:.1f}" y="{H - 6}" class="ax">{h["date"][:7]}</text>')
    out.append("</svg>")
    legend = "".join(f'<span class="lg"><i style="background:{colors.get(k, BENCH)}"></i>{k}</span>' for k in keys)
    return f'<div class="legend">{legend}</div>' + "".join(out)


def heat(hm: dict) -> str:
    months = "Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez".split()
    rows = []
    for y in sorted(hm):
        tds = []
        for v in hm[y]:
            if v is None:
                tds.append("<td></td>")
                continue
            a = min(0.85, abs(v) / 0.08)
            bg = f"rgba(22,163,74,{a:.2f})" if v >= 0 else f"rgba(220,38,38,{a:.2f})"
            tds.append(f'<td class="n" style="background:{bg}">{pct(v, 1)}</td>')
        rows.append(f"<tr><th>{y}</th>{''.join(tds)}</tr>")
    return f'<div class="tw"><table class="sm heat"><thead><tr><th></th>{"".join(f"<th>{m}</th>" for m in months)}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def section(title: str, body: str, intro: str = "") -> str:
    return f'<section><h2>{escape(title)}</h2>{f"<p class=muted>{intro}</p>" if intro else ""}{body}</section>'


# ---------------------------------------------------------------- Report

def build_html(r: dict) -> str:
    k, s, t, rk = r["kpis"], r["series"], r["timing"], r["risk"]
    has_bench = k["bench_twr"] is not None
    bname = "MSCI World"
    parts: list[str] = []

    # --- Überblick
    cards = [
        kpi("Depotwert", eur(k["value"]), f"Stand {dde(r['as_of'])}"),
        kpi("Gewinn gesamt", eur(k["profit"], True), f"nach Steuererstattungen {eur(k['profit_after_tax'], True)}", cls(k["profit"])),
        kpi("Netto eingezahlt", eur(k["net_invested"]), f"Käufe {eur(k['external_in'])} · Verkäufe {eur(k['proceeds'])}"),
        kpi("Zeitgewichtet p. a.", pct(k["twr_ann"], 1), f"gesamt {pct(k['twr'], 1)}" + (f" · {bname} {pct(k['bench_twr_ann'], 1)} p. a." if has_bench else ""), cls(k["twr_ann"])),
        kpi("Kapitalgewichtet (XIRR)", pct(k["irr"], 1), (f"{bname} mit gleichen Zahlungen {pct(k['bench_irr'], 1)}" if k["bench_irr"] is not None else "Kaufzeitpunkt berücksichtigt"), cls(k["irr"])),
        kpi("Dividenden netto", eur(k["dividends_net"]), f"brutto {eur(k['dividends'])} · Steuer {eur(k['taxes'])}"),
        kpi("Max. Rückgang", pct(k["max_drawdown"], 1), f"aktuell {pct(k['current_drawdown'], 1)}", "neg"),
        kpi("Sharpe-Ratio", num(k["sharpe"]) if k["sharpe"] is not None else "—", f"Schwankung {pct(k['vol_ann'], 1)} p. a."),
    ]
    ins = "".join(f'<div class="ins {i["tone"]}"><b>{escape(i["title"])}</b><p>{escape(i["text"])}</p></div>' for i in r["insights"])
    parts.append(f'<div class="kpis">{"".join(cards)}</div><div class="insights">{ins}</div>')

    # --- Performance
    ser = [("Depot (zeitgewichtet)", s["twr"], PORT)]
    if has_bench:
        ser.append((bname, s["bench_twr"], BENCH))
        ser += [(v["name"], s["extra"][key], EXTRA_COLORS[j % 3]) for j, (key, v) in enumerate(r["benchmarks_extra"].items()) if s["extra"].get(key)]
    body = line_chart(s["dates"], ser, fmt=lambda v: f"{v:.0f}")
    xk = list(r["benchmarks_extra"])
    body += "<h3>Zeiträume</h3>" + table(
        ["Zeitraum", "seit", "Depot", bname if has_bench else "Index", "Differenz"] + [r["benchmarks_extra"][x]["name"] for x in xk],
        [[p["label"], dde(p["from"]), (pct(p["port"], 1, True), p["port"]), pct(p["bench"], 1, True),
          (pp(p["excess"]), p["excess"]), *[pct(p["extra"].get(x), 1, True) for x in xk]] for p in r["periods"]])
    body += "<h3>Jahre</h3>" + table(
        ["Jahr", "Tage", "Depot", bname, "Differenz", "Gewinn (€)", "Gekauft", "Dividenden"],
        [[y["key"], str(y["days"]), (pct(y["port"], 1, True), y["port"]), pct(y["bench"], 1, True), (pp(y["excess"]), y["excess"]),
          (eur(y["euro"], True), y["euro"]), eur(y["buys"]), eur(y["dividends"])] for y in r["yearly"]])
    body += "<h3>Monatsrenditen Depot</h3>" + heat(r["heatmap"])
    if r["rolling_1y"]:
        body += "<h3>Gleitende 12-Monats-Rendite</h3>" + line_chart(
            [x["date"] for x in r["rolling_1y"]],
            [("Depot", [x["port"] for x in r["rolling_1y"]], PORT), (bname, [x["bench"] for x in r["rolling_1y"]], BENCH)],
            fmt=lambda v: f"{v * 100:.0f} %", zero=0)
    body += "<h3>Monate gegen den Index</h3>" + bars([m["label"] for m in r["monthly"]], [m["excess"] or 0 for m in r["monthly"]], fmt=lambda v: pp(v))
    parts.append(section("Performance", body, "Zeitgewichtet: Ein- und Auszahlungen verfälschen die Rendite nicht (Vergleich mit Fonds/Index)."))

    # --- Kaufzeitpunkt
    q = t.get("quality") or {}
    ls = t.get("lump_sum")
    cards = [
        kpi("Kapitalgewichtet (XIRR)", pct(t["irr"], 1), "mit Kaufzeitpunkten", cls(t["irr"])),
        kpi("Zeitgewichtet p. a.", pct(t["twr_ann"], 1), "ohne Kaufzeitpunkte"),
        kpi("Timing-Effekt", pp(t["timing_effect"]), "XIRR minus TWR p. a.", cls(t["timing_effect"])),
        kpi("Ø Kaufdatum", dde(t["avg_buy_date"]), f"Kapital im Schnitt {int(t['avg_capital_age_days'] or 0)} Tage im Depot"),
    ]
    if t.get("gap_eur") is not None:
        cards.append(kpi(f"Gleiche Zahlungen in {bname}", eur(t["bench_same_flows_value"]), f"Dein Depot {eur(t['actual_wealth'])} · Differenz {eur(t['gap_eur'], True)}", cls(t["gap_eur"])))
    if ls:
        cards.append(kpi("Staffeln vs. Einmalanlage", eur(ls["diff"], True), f"Einmalanlage {dde(ls['first_buy'])}: {eur(ls['lump_sum_value'])} vs. gestaffelt {eur(ls['staggered_value'])}", cls(ls["diff"])))
    if q:
        cards += [
            kpi("Kaufpreis vs. Ø-Kurs danach", pct(q.get("vs_avg_after"), 1, True), "negativ = günstiger gekauft als der Durchschnitt seither", "pos" if (q.get("vs_avg_after") or 0) < 0 else "neg"),
            kpi("Lage in der 52-Wochen-Spanne", pct(q.get("pct52w"), 0), "0 % = Jahrestief, 100 % = Jahreshoch"),
            kpi("Käufe unter dem 30-Tage-Schnitt", pct(q.get("dip_share"), 0), "Anteil am Kaufvolumen („Dip-Käufe“)"),
            kpi("Kurs 90 Tage nach Kauf", pct(q.get("fwd_90d"), 1, True), f"nach 30 Tagen {pct(q.get('fwd_30d'), 1, True)} · nach 1 Jahr {pct(q.get('fwd_365d'), 1, True)}"),
        ]
    body = f'<div class="kpis">{"".join(cards)}</div>'
    body += "<h3>Einzahlungen, Depotwert und Vergleichsdepot</h3>" + line_chart(
        s["dates"], [("Depotwert", s["value"], PORT), ("Netto eingezahlt", s["net_invested"], "#16a34a")] + ([(f"{bname} mit gleichen Zahlungen", s["benchmark_value"], BENCH)] if has_bench else []))
    body += "<h3>Gewinn über die Zeit (inkl. Dividenden)</h3>" + line_chart(s["dates"], [("Gewinn €", s["profit"], PORT)], zero=0)
    vh = ["Kaufjahr", "Käufe", "Investiert", "Wert heute*", "Gewinn", "Rendite", "p. a.", bname, "Differenz"]
    vr = lambda rows: [[v["key"], str(v["buys"]), eur(v["invested"]), eur(v["value"]), (eur(v["profit"], True), v["profit"]),  # noqa: E731
                        (pct(v["ret"], 1, True), v["ret"]), pct(v["ret_ann"], 1), pct(v["bench_ret"], 1, True), (pp(v["excess"]), v["excess"])] for v in rows]
    body += "<h3>Jahrgänge: wie haben sich die Käufe je Zeitraum entwickelt?</h3>" + table(vh, vr(r["vintages"]["year"]))
    body += table(["Quartal"] + vh[1:], vr(r["vintages"]["quarter"]), small=True)
    body += '<p class="muted">* Restbestand zum aktuellen Kurs plus Verkaufserlöse der Tranche. Ohne reinvestierte Dividenden. „Index“ = dieselben Beträge am Kauftag in den MSCI World.</p>'
    if q.get("best_buys"):
        fmtb = lambda rows: [[dde(b["date"]) + " · " + escape(b["name"]), eur(b["cost"]), (pct(b["vs_avg_after"], 1, True), -b["vs_avg_after"]), pct(b["pct52w"], 0)] for b in rows]  # noqa: E731
        body += "<h3>Beste Käufe (günstiger als der Kursschnitt danach)</h3>" + table(["Kauf", "Betrag", "vs. Ø danach", "52W-Lage"], fmtb(q["best_buys"]), small=True)
        body += "<h3>Schwächste Käufe</h3>" + table(["Kauf", "Betrag", "vs. Ø danach", "52W-Lage"], fmtb(q["worst_buys"]), small=True)
    body += "<h3>Alle offenen Tranchen (FIFO)</h3>" + table(
        ["Kaufdatum", "Wert", "Stück", "Kaufkurs", "Kurs", "Rendite", "p. a.", bname, "Differenz", "vs. Ø danach", "52W"],
        [[f'{dde(l["date"])} · {escape(l["name"])}' + (" <small>(Dividende)</small>" if l["source"] == "reinvest" else ""), eur(l["value"]), num(l["shares"], 3),
          num(l["buy_price"]), num(l["price"]), (pct(l["ret"], 1, True), l["ret"]), pct(l["ret_ann"], 1), pct(l["bench_ret"], 1, True),
          (pp(l["excess"]), l["excess"]), pct(l.get("vs_avg_after"), 1, True), pct(l.get("pct52w"), 0)] for l in r["lots"]], small=True)
    parts.append(section("Kaufzeitpunkt", body, "Wie gut waren Zeitpunkt und Höhe deiner Käufe? Kapitalgewichtete Rendite, Vergleich mit dem Index bei gleichen Zahlungen, Qualität der einzelnen Käufe."))

    # --- Positionen
    hr = [[escape(h["name"]) + f' <small>{h["bucket"]}</small>', eur(h["value"]), pct(h["weight"], 1), eur(h["cost"]),
           (eur(h["unrealized"], True), h["unrealized"]), (eur(h["profit"], True), h["profit"]), dde(h["avg_buy_date"]),
           (pct(h["irr"], 1), h["irr"]), pct(h["bench_irr"], 1), (pp(h["alpha"]), h["alpha"]), (pct(h["contribution"], 2, True), h["contribution"])] for h in r["holdings"]]
    body = table(["Position", "Wert", "Gewicht", "Einstand", "Unrealisiert", "Gesamtgewinn", "Ø Kauf", "XIRR", f"{bname} (gleiche Käufe)", "Alpha", "Beitrag zur Rendite"], hr, small=True)
    body += '<p class="muted">Gesamtgewinn = unrealisiert + realisiert + Netto-Dividenden. Beitrag zur Rendite: Anteil an der zeitgewichteten Gesamtrendite in Prozentpunkten.</p>'
    if r["closed"]:
        body += "<h3>Geschlossene Positionen</h3>" + table(
            ["Position", "Eingesetzt", "Erlös", "Realisiert", "Dividenden netto", "Gesamtgewinn", "Rendite", "XIRR"],
            [[escape(c["name"]), eur(c["external_in"]), eur(c["proceeds"]), (eur(c["realized"], True), c["realized"]), eur(c["dividends_net"]),
              (eur(c["profit"], True), c["profit"]), (pct(c["simple_return"], 1, True), c["simple_return"]), pct(c["irr"], 1)] for c in r["closed"]], small=True)
    parts.append(section("Positionen", body))

    # --- Risiko
    rows = [["Schwankung (Volatilität) p. a.", pct(rk.get("vol_ann"), 1), pct(rk.get("bench_vol_ann"), 1)],
            ["Sharpe-Ratio", num(rk.get("sharpe")), ""], ["Sortino-Ratio", num(rk.get("sortino")), ""],
            ["Max. Rückgang", pct(rk.get("max_drawdown"), 1), pct((r["drawdowns_benchmark"] or [{}])[0].get("depth"), 1)],
            ["Calmar-Ratio", num(rk.get("calmar")), ""], ["Beta zum Index", num(rk.get("beta")), ""],
            ["Korrelation zum Index", num(rk.get("correlation")), ""], ["Alpha p. a. (Jensen)", pct(rk.get("alpha_ann"), 1, True), ""],
            ["Tracking Error", pct(rk.get("tracking_error"), 1), ""], ["Information Ratio", num(rk.get("information_ratio")), ""],
            ["Up-/Down-Capture", f"{pct(rk.get('up_capture'), 0)} / {pct(rk.get('down_capture'), 0)}", ""],
            ["Tages-VaR 95 % / CVaR", f"{pct(rk.get('var95_1d'), 2)} / {pct(rk.get('cvar95_1d'), 2)}", ""],
            ["Bester / schlechtester Tag", (f"{pct(rk['best_day']['ret'], 1, True)} / {pct(rk['worst_day']['ret'], 1)}" if rk.get("best_day") else "—"), ""],
            ["Anteil positiver Tage", pct(rk.get("positive_days"), 0), ""]]
    body = table(["Kennzahl", "Depot", bname], rows)
    body += "<h3>Rückgang vom jeweiligen Hoch</h3>" + line_chart(s["dates"], [("Depot", s["drawdown"], "#dc2626")], fmt=lambda v: f"{v * 100:.0f} %", zero=0)
    if r["drawdowns"]:
        body += table(["Hoch", "Tief", "Erholt", "Tiefe", "Tage bis Tief", "Tage bis Erholung"],
                      [[dde(e["peak"]), dde(e["trough"]), dde(e["recovery"]) if e["recovery"] else "offen", (pct(e["depth"], 1), e["depth"]), str(e["days_down"]),
                        str(e["days_to_recover"]) if e["days_to_recover"] is not None else "—"] for e in r["drawdowns"]], first_text=True)
    parts.append(section("Risiko", body, f"Tägliche Renditen an Handelstagen, risikoloser Zins {pct(r['assumptions']['rf'], 1)} p. a. Rückgänge werden auf der zeitgewichteten Kurve gemessen."))

    # --- Dividenden
    d = r["dividends"]
    cards = [kpi("Brutto", eur(d["gross"])), kpi("Netto", eur(d["net"]), f"Steuer {eur(d['withholding'])} ({pct(d['tax_rate'], 0)})"),
             kpi("Davon wieder angelegt", eur(d["reinvested"])), kpi("Als Cash ausgezahlt", eur(d["cash"])),
             kpi("Letzte 12 Monate brutto", eur(d["ttm_gross"]), f"Rendite auf Einstand {pct(d['yield_on_cost_ttm'], 2)}")]
    body = f'<div class="kpis">{"".join(cards)}</div>'
    body += "<h3>Netto je Monat</h3>" + bars([m["month"] for m in d["by_month"]], [m["net"] for m in d["by_month"]], color_by_sign=False)
    body += "<h3>Je Jahr</h3>" + table(["Jahr", "Zahlungen", "Brutto", "Steuer", "Netto", "davon wieder angelegt"],
                                       [[str(y["year"]), str(int(y["n"])), eur(y["gross"]), eur(y["tax"]), eur(y["net"]), eur(y["reinvested"])] for y in d["by_year"]])
    body += "<h3>Je Position</h3>" + table(["Position", "Zahlungen", "Brutto", "Steuer", "Steuersatz", "Netto", "Letzte 12 M brutto", "Rendite auf Einstand"],
                                            [[escape(p["name"]) + ("" if p["open"] else " <small>(verkauft)</small>"), str(p["payments"]), eur(p["gross"]), eur(p["tax"]), pct(p["tax_rate"], 0),
                                              eur(p["net"]), eur(p["ttm_gross"]), pct(p["yield_on_cost"], 2)] for p in d["by_position"]], small=True)
    parts.append(section("Dividenden", body, "Der Betrag in der CSV ist netto nach Steuern (Quellen- und Kapitalertragsteuer); brutto = Betrag + Steuer."))

    # --- Kosten
    c = r["costs"]
    body = f'<div class="kpis">{kpi("Ordergebühren", eur(c["fees"]), f"{pct(c["fees_pct_invested"], 2)} des Kaufvolumens")}{kpi("Transaktionssteuer", eur(c["trade_tax"]))}{kpi("Steuern auf Ausschüttungen", eur(c["withholding"]))}{kpi("Erstattungen", eur(c["refunds"]))}</div>'
    body += table(["Jahr", "Gebühren", "Transaktionssteuer", "Steuern Ausschüttungen", "Erstattungen"],
                  [[str(y["year"]), eur(y["fees"]), eur(y["trade_tax"]), eur(y["withholding"]), eur(y["refunds"])] for y in c["by_year"]])
    parts.append(section("Kosten und Steuern", body))

    # --- Allokation
    a = r["allocation"]
    body = f'<div class="kpis">{kpi("Größte Position", pct(a["top1"], 0))}{kpi("Top 5", pct(a["top5"], 0))}{kpi("Top 10", pct(a["top10"], 0))}{kpi("Effektive Positionen", num(a["effective_n"], 1), "1 / HHI")}</div>'
    body += table(["Anlageklasse", "Wert", "Gewicht", "Gewinn", "Beitrag zur Rendite"],
                  [[b["label"], eur(b["value"]), pct(b["weight"], 1), (eur(b["profit"], True), b["profit"]), (pct(b["contribution"], 2, True), b["contribution"])] for b in r["buckets"]])
    body += "<h3>Entwicklung der Anlageklassen (Depotwert)</h3>" + stacked(r["allocation_history"], [b["label"] for b in r["buckets"]])
    body += "<h3>Domizil laut ISIN</h3>" + table(["Land", "Gewicht"], [[x["code"], pct(x["weight"], 1)] for x in a["domicile"]], small=True)
    parts.append(section("Allokation", body))

    # --- Handelsverhalten
    b, sl = r["behavior"], r["selling"]
    cards = [kpi("Käufe", str(b["buys"]), f"Ø {eur(b['avg_buy'])} · Median {eur(b['median_buy'])}"), kpi("Aktive Monate", f"{b['active_months']} von {b['span_months']:.0f}", f"Netto Ø {eur(b['avg_monthly_net'])} pro Monat"),
             kpi("Umschlag", pct(b["turnover"], 0), "Verkaufserlöse / Ø Depotwert"), kpi("Verkäufe", str(sl["sales"]), f"Trefferquote {pct(sl['win_rate'], 0)} · realisiert {eur(sl['realized_total'], True)}"),
             kpi("Ø Haltedauer verkaufter Tranchen", f"{sl['avg_holding_days'] or 0:.0f} Tage", f"Median {sl['median_holding_days'] or 0:.0f}"),
             kpi("Nach dem Verkauf", f"{sl['sold_then_rose']}× gestiegen", f"{sl['sold_then_fell']}× gefallen")]
    body = f'<div class="kpis">{"".join(cards)}</div>'
    body += "<h3>Netto-Einzahlung je Monat</h3>" + bars([x["month"] for x in r["cashflows"]], [x["net"] for x in r["cashflows"]], color_by_sign=False)
    if r["realized"]:
        body += "<h3>Verkäufe (FIFO-Tranchen)</h3>" + table(
            ["Position", "Kauf", "Verkauf", "Tage", "Einstand", "Erlös", "Gewinn", "Rendite", f"{bname} im Zeitraum", "Kurs seither"],
            [[escape(x["name"]), dde(x["buy_date"]), dde(x["sell_date"]), str(x["days"] or "—"), eur(x["cost"]), eur(x["proceeds"]), (eur(x["gain"], True), x["gain"]),
              (pct(x["ret"], 1, True), x["ret"]), pct(x["bench_ret"], 1, True), (pct(x["after_sale_ret"], 1, True), x["after_sale_ret"])] for x in r["realized"]], small=True)
    parts.append(section("Handelsverhalten", body))

    # --- Hinweise
    notes = "".join(f"<li>{escape(w)}</li>" for w in r["warnings"])
    asm = r["assumptions"]
    notes += f"<li>Annahmen: Kostenbasis {asm['cost_basis']}; Dividenden {asm['dividend_amount']}; Volatilität {asm['volatility']}; Drawdown {asm['drawdown']}.</li>"
    notes += f"<li>Vergleichsindex: {escape(r['benchmark']['name'])} ({r['benchmark']['symbol']}). Kein Steuerabzug auf Kursgewinne berücksichtigt; keine Anlageberatung.</li>"
    parts.append(section("Hinweise", f"<ul>{notes}</ul>"))

    nav = "".join(f'<a href="#s{i}">{escape(x)}</a>' for i, x in enumerate(["Überblick", "Performance", "Kaufzeitpunkt", "Positionen", "Risiko", "Dividenden", "Kosten", "Allokation", "Handel", "Hinweise"]))
    sections = [f'<section id="s0"><h2>Überblick</h2>{parts[0]}</section>'] + [p.replace("<section>", f'<section id="s{i + 1}">', 1) for i, p in enumerate(parts[1:])]
    return f"""<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Portfolio-Auswertung</title><style>{CSS}</style></head><body><header><h1>Portfolio-Auswertung</h1>
<p class="muted">{r['transactions']} Buchungen · {dde(r['first'])} bis {dde(r['as_of'])} · Vergleich: {bname}{'' if r['prices_loaded'] else ' <b class="neg">(ohne Börsenkurse, eingeschränkt)</b>'}</p><nav>{nav}</nav></header><main>{''.join(sections)}</main></body></html>"""


def pp(x) -> str:
    if x is None:
        return "—"
    return f"{'+' if x > 0 else '−' if x < 0 else ''}{abs(x) * 100:.1f} Pkt".replace(".", ",")


CSS = """
:root{--bg:#f8fafc;--fg:#0f172a;--mut:#64748b;--line:#e2e8f0;--card:#fff;--pos:#15803d;--neg:#b91c1c}
@media(prefers-color-scheme:dark){:root{--bg:#0b1220;--fg:#e5e7eb;--mut:#94a3b8;--line:#1e293b;--card:#111a2e;--pos:#4ade80;--neg:#f87171}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,Segoe UI,sans-serif}
header,main{max-width:1100px;margin:0 auto;padding:16px}h1{margin:8px 0 0;font-size:24px}h2{margin:0 0 6px;font-size:20px}h3{margin:22px 0 8px;font-size:15px}
nav{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:10px}nav a{color:var(--mut);text-decoration:none}nav a:hover{color:var(--fg)}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;margin:14px 0}.muted{color:var(--mut)}small{color:var(--mut)}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:10px;margin:10px 0}.kpi{border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.kl{color:var(--mut);font-size:12px}.kv{font-size:21px;font-weight:600;margin:2px 0}.ks{color:var(--mut);font-size:12px}
.pos{color:var(--pos)}.neg{color:var(--neg)}.insights{display:grid;gap:8px;margin-top:10px}.ins{border-left:4px solid var(--line);padding:6px 12px}.ins p{margin:2px 0 0;color:var(--mut)}
.ins.good{border-color:var(--pos)}.ins.bad{border-color:var(--neg)}
.tw{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:6px 0}th,td{padding:5px 8px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
th{font-weight:600;color:var(--mut);font-size:12px}td.n,th:not(:first-child){text-align:right}table.sm{font-size:12px}.heat td{min-width:52px}
.chart{width:100%;height:auto}.grid{stroke:var(--line)}.zero{stroke:var(--mut);stroke-dasharray:3 3}.ax{fill:var(--mut);font-size:11px}
.legend{display:flex;flex-wrap:wrap;gap:4px 14px;margin:6px 0;font-size:12px;color:var(--mut)}.lg i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Scalable-Capital-Depot auswerten")
    ap.add_argument("csv", help="Transaktions-CSV von Scalable Capital")
    ap.add_argument("--offline", action="store_true", help="keine Kurse laden (nur Handelspreise der CSV)")
    ap.add_argument("--no-extra", action="store_true", help="keine zusätzlichen Vergleichsindizes (S&P 500, Nasdaq-100, ACWI)")
    ap.add_argument("--rf", type=float, default=0.02, help="risikoloser Zins p. a. (Standard 0,02)")
    ap.add_argument("--out", default="report.html")
    ap.add_argument("--json", help="Ergebnis zusätzlich als JSON speichern")
    args = ap.parse_args()
    text = Path(args.csv).read_text(encoding="utf-8-sig")
    res = analyze(text, with_prices=not args.offline, rf=args.rf, extra_benchmarks=not args.no_extra)
    Path(args.out).write_text(build_html(res), encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    k = res["kpis"]
    print(f"Depotwert {eur(k['value'])} · Gewinn {eur(k['profit'], True)} · TWR p. a. {pct(k['twr_ann'])} · XIRR {pct(k['irr'])}")
    print(f"Report: {args.out}")


if __name__ == "__main__":
    main()
