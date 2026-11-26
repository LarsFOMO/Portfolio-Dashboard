"""Offline-Test mit synthetischen Kursen (Yahoo ist in dieser Umgebung nicht erreichbar).

Die Kurse laufen linear zwischen den Handelspreisen der CSV plus etwas Rauschen. Geprüft wird nur, dass
alle Preis-Pfade (Benchmark, Timing, Risiko, Fondstausch) ohne Fehler und mit plausiblen Zahlen durchlaufen.
"""
import json, random, sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyzer
import engine

csv_text = Path(sys.argv[1] if len(sys.argv) > 1 else "tx.csv").read_text(encoding="utf-8")
txs, _ = engine.load_transactions(csv_text)
pts = {}
for t in txs:
    if t.isin and t.price > 0:
        pts.setdefault(t.isin, {})[t.day] = t.price
today = date(2026, 11, 26)
first = txs[0].day - timedelta(days=400)

def weekdays():
    d = first
    while d <= today - timedelta(days=1):
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)

def synth(isin):
    rnd = random.Random(isin)
    p = sorted(pts[isin].items())
    out = {}
    for d in weekdays():
        if d <= p[0][0]:
            base = p[0][1]
        elif d >= p[-1][0]:
            base = p[-1][1]
        else:
            for (d0, v0), (d1, v1) in zip(p, p[1:]):
                if d0 <= d <= d1:
                    base = v0 + (v1 - v0) * (d - d0).days / max(1, (d1 - d0).days)
                    break
        out[d.isoformat()] = base * (1 + rnd.gauss(0, 0.008))
    return out

def fake_histories(instruments, start, end):
    return {isin: synth(isin) for isin, _ in instruments if isin in pts}

def fake_bench(start, end, symbol=None):
    rnd = random.Random(symbol or "bench")
    px, out = 60.0, {}
    for d in weekdays():
        px *= 1 + rnd.gauss(0.0004, 0.009)
        out[d.isoformat()] = px
    return out

analyzer.histories_for = fake_histories
analyzer.benchmark_history = fake_bench
res = analyzer.analyze(csv_text, with_prices=True)
json.dumps(res)
Path("/tmp/result_synth.json").write_text(json.dumps(res), encoding="utf-8")
k = res["kpis"]
print({x: (round(k[x], 4) if isinstance(k[x], float) else k[x]) for x in
       ("value", "wealth", "benchmark_value", "profit", "twr", "twr_ann", "bench_twr", "irr", "bench_irr", "max_drawdown", "sharpe", "vol_ann", "beta")})
print("risk:", {a: (round(b, 3) if isinstance(b, float) else b) for a, b in res["risk"].items() if not isinstance(b, dict)})
print("periods:", [(p["label"], round(p["port"] or 0, 3)) for p in res["periods"]])
print("timing.quality:", {a: (round(b, 3) if isinstance(b, float) else "…") for a, b in (res["timing"]["quality"] or {}).items()})
print("lump:", res["timing"]["lump_sum"])
print("n lots", len(res["lots"]), "| vintages", [(v["key"], round(v["ret"], 3), round(v["bench_ret"], 3)) for v in res["vintages"]["year"]])
print("episodes", res["drawdowns"][:2])
print("contrib sum", round(sum(h["contribution"] for h in res["holdings"] + res["closed"]), 4), "vs twr", round(k["twr"], 4))
print("warnings", [w[:90] for w in res["warnings"]])
print("insights", len(res["insights"]))
