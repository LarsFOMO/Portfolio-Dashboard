"""Reine Rechenfunktionen: XIRR, Annualisierung, Risikokennzahlen, Drawdown-Phasen."""

from __future__ import annotations

from datetime import date
from math import isfinite, sqrt

TRADING_DAYS = 252


def xirr(flows: list[tuple[date, float]], min_days: int = 0) -> float | None:
    """Interner Zinsfuß (annualisiert) für datierte Zahlungen. Einzahlung negativ, Rückfluss positiv.

    Gibt None zurück, wenn kein Vorzeichenwechsel existiert, der Zeitraum kürzer als
    ``min_days`` ist oder das Verfahren nicht konvergiert.
    """
    flows = [(d, a) for d, a in flows if abs(a) > 1e-9]
    if len(flows) < 2:
        return None
    if not (any(a > 0 for _, a in flows) and any(a < 0 for _, a in flows)):
        return None
    t0 = min(d for d, _ in flows)
    if (max(d for d, _ in flows) - t0).days < max(1, min_days):
        return None
    ts = [(d - t0).days / 365.25 for d, _ in flows]
    am = [a for _, a in flows]

    def npv(rate: float) -> float:
        return sum(a / (1.0 + rate) ** t for a, t in zip(am, ts))

    try:
        lo, hi = -0.999, 1.0
        f_lo, f_hi = npv(lo), npv(hi)
        grow = 0
        while f_lo * f_hi > 0 and grow < 12:
            hi *= 3.0
            f_hi = npv(hi)
            grow += 1
        if f_lo * f_hi > 0:
            return None
        for _ in range(200):
            mid = (lo + hi) / 2.0
            f_mid = npv(mid)
            if f_lo * f_mid <= 0:
                hi, f_hi = mid, f_mid
            else:
                lo, f_lo = mid, f_mid
        rate = (lo + hi) / 2.0
    except (OverflowError, ZeroDivisionError):
        return None
    return rate if isfinite(rate) and abs(rate) < 100 else None


def annualize(total: float | None, days: int, min_days: int = 30) -> float | None:
    if total is None or days < min_days:
        return None
    base = 1.0 + total
    if base <= 0:
        return None
    return base ** (365.25 / days) - 1.0


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def risk_stats(
    dates: list[date],
    port: list[float],
    bench: list[float] | None = None,
    rf: float = 0.02,
) -> dict:
    """Kennzahlen aus täglichen Renditen (nur Handelstage Mo-Fr, damit Wochenenden die Volatilität nicht drücken)."""
    out: dict = {"days": len(port)}
    if len(port) < 20:
        return out
    rf_d = (1.0 + rf) ** (1.0 / TRADING_DAYS) - 1.0
    vol = _std(port) * sqrt(TRADING_DAYS)
    mean_d = _mean(port)
    downside = [min(0.0, r - rf_d) for r in port]
    dd_dev = sqrt(sum(x * x for x in downside) / len(downside)) * sqrt(TRADING_DAYS)
    ann_mean = (1.0 + mean_d) ** TRADING_DAYS - 1.0
    ordered = sorted(port)
    k = max(1, int(len(ordered) * 0.05))
    var95 = ordered[k - 1]
    cvar95 = _mean(ordered[:k])
    best_i = max(range(len(port)), key=lambda i: port[i])
    worst_i = min(range(len(port)), key=lambda i: port[i])
    out.update(
        {
            "vol_ann": vol,
            "sharpe": ((ann_mean - rf) / vol) if vol > 0 else None,
            "sortino": ((ann_mean - rf) / dd_dev) if dd_dev > 0 else None,
            "var95_1d": var95,
            "cvar95_1d": cvar95,
            "best_day": {"date": dates[best_i].isoformat(), "ret": port[best_i]},
            "worst_day": {"date": dates[worst_i].isoformat(), "ret": port[worst_i]},
            "positive_days": sum(1 for r in port if r > 0) / len(port),
            "rf": rf,
        }
    )
    if bench and len(bench) == len(port):
        bvol = _std(bench) * sqrt(TRADING_DAYS)
        mb, mp = _mean(bench), mean_d
        cov = sum((p - mp) * (b - mb) for p, b in zip(port, bench)) / (len(port) - 1)
        var_b = _std(bench) ** 2
        beta = cov / var_b if var_b > 0 else None
        corr = cov / (_std(port) * _std(bench)) if _std(port) > 0 and _std(bench) > 0 else None
        active = [p - b for p, b in zip(port, bench)]
        te = _std(active) * sqrt(TRADING_DAYS)
        alpha = None
        if beta is not None:
            alpha = ((mp - rf_d) - beta * (mb - rf_d)) * TRADING_DAYS
        up = [(p, b) for p, b in zip(port, bench) if b > 0]
        dn = [(p, b) for p, b in zip(port, bench) if b < 0]
        up_cap = (_mean([p for p, _ in up]) / _mean([b for _, b in up])) if up and _mean([b for _, b in up]) else None
        dn_cap = (_mean([p for p, _ in dn]) / _mean([b for _, b in dn])) if dn and _mean([b for _, b in dn]) else None
        out.update(
            {
                "bench_vol_ann": bvol,
                "beta": beta,
                "correlation": corr,
                "alpha_ann": alpha,
                "tracking_error": te,
                "information_ratio": (_mean(active) * TRADING_DAYS / te) if te > 0 else None,
                "up_capture": up_cap,
                "down_capture": dn_cap,
            }
        )
    return out


def drawdown_episodes(dates: list[date], idx: list[float | None], top: int = 5) -> list[dict]:
    """Größte Verlustphasen eines Index (Hoch -> Tief -> Erholung)."""
    pts = [(d, v) for d, v in zip(dates, idx) if v is not None]
    if len(pts) < 2:
        return []
    peak_d, peak_v = pts[0]
    cur: dict | None = None
    eps: list[dict] = []
    for d, v in pts:
        if v >= peak_v:
            if cur is not None:
                cur["recovery"] = d
                eps.append(cur)
                cur = None
            peak_d, peak_v = d, v
            continue
        dd = v / peak_v - 1.0
        if cur is None:
            cur = {"peak": peak_d, "trough": d, "depth": dd, "recovery": None}
        elif dd < cur["depth"]:
            cur["depth"], cur["trough"] = dd, d
    if cur is not None:
        eps.append(cur)
    last = pts[-1][0]
    rows = []
    for e in sorted(eps, key=lambda e: e["depth"])[:top]:
        if e["depth"] > -0.02:
            continue
        rec = e["recovery"]
        rows.append(
            {
                "peak": e["peak"].isoformat(),
                "trough": e["trough"].isoformat(),
                "recovery": rec.isoformat() if rec else None,
                "depth": e["depth"],
                "days_down": (e["trough"] - e["peak"]).days,
                "days_to_recover": ((rec - e["trough"]).days if rec else None),
                "days_total": ((rec or last) - e["peak"]).days,
            }
        )
    return rows
