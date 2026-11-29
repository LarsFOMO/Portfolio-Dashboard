"""Historische EUR-Kurse über Yahoo Finance, auf Platte gecacht."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

CACHE = Path(__file__).resolve().parent / "cache"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PortfolioAnalyse/1.0"

# Hauptbenchmark: investierbarer MSCI World in EUR (thesaurierend, Kurs ≈ Total Return).
BENCHMARK_SYMBOL = "EUNL.DE"
BENCHMARK_NAME = "iShares Core MSCI World (Acc, EUR)"
BENCHMARK_ISIN = "IE00B4L5Y983"

# Zusätzliche Vergleichsindizes (alle thesaurierend, Xetra in EUR). Fehlende Symbole
# erzeugen nur eine Warnung. Eigene Symbole lassen sich hier ergänzen.
EXTRA_BENCHMARKS = {
    "sp500": {"symbol": "SXR8.DE", "name": "iShares Core S&P 500 (Acc)"},
    "nasdaq100": {"symbol": "SXRV.DE", "name": "iShares Nasdaq 100 (Acc)"},
    "acwi": {"symbol": "IUSQ.DE", "name": "iShares MSCI ACWI (Acc)"},
    "em": {"symbol": "IS3N.DE", "name": "iShares Core MSCI EM IMI (Acc)"},
    "dax": {"symbol": "EXS1.DE", "name": "iShares Core DAX (Acc)"},
    "stoxx50": {"symbol": "SXRT.DE", "name": "iShares Core EURO STOXX 50 (Acc)"},
}

_LOCK = threading.Lock()
_FX: dict[str, tuple[str, str, dict[str, float]]] = {}  # ccy -> (start, end, series)


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    last: Exception | None = None
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=25) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code in (400, 401, 403, 404):  # Wiederholen bringt nichts
                break
            time.sleep(0.8 * (i + 1))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.4 * (i + 1))
    raise RuntimeError(str(last))


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _chart(symbol: str, start: date, end: date) -> tuple[str, dict[str, float]]:
    CACHE.mkdir(exist_ok=True)
    safe = symbol.replace("=", "").replace("^", "")
    path = CACHE / f"px_{safe}.json"
    cached = _read_json(path) if path.exists() else None
    need_start, need_end = start.isoformat(), end.isoformat()
    if cached and cached.get("start", "9999") <= need_start and cached.get("end", "0000") >= need_end:
        return cached.get("currency") or "USD", cached["series"]

    # Bei Teilabdeckung den gesamten benötigten Bereich neu holen und mit dem Cache vereinen.
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp()) - 86400 * 5
    p2 = int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()) + 86400 * 3
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{urllib.parse.quote(symbol)}?period1={p1}&period2={p2}&interval=1d"
    )
    data = _get(url)
    result = (data.get("chart") or {}).get("result") or []
    if not result:
        raise RuntimeError(f"kein Chart für {symbol}")
    meta = result[0].get("meta") or {}
    currency = meta.get("currency") or "USD"
    offset = int(meta.get("gmtoffset") or 0)  # lokaler Handelstag statt UTC-Datum
    stamps = result[0].get("timestamp") or []
    closes = ((result[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    series: dict[str, float] = {}
    if cached:
        series.update(cached.get("series") or {})
        if cached.get("currency"):
            currency = cached["currency"]
    for ts, close in zip(stamps, closes):
        if close is None:
            continue
        d = datetime.fromtimestamp(ts + offset, timezone.utc).date().isoformat()
        series[d] = float(close)
    payload = {
        "symbol": symbol,
        "currency": currency,
        "start": min([need_start, *series.keys()]),
        "end": max([need_end, *series.keys()]),
        "series": series,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return currency, series


def _fx_multiplier(currency: str, start: date, end: date) -> dict[str, float]:
    """EUR-Wert von 1 Einheit der Währung, je Datum."""
    currency = currency.upper()
    if currency in ("EUR", ""):
        return {}
    if currency == "GBX":
        return {d: v / 100.0 for d, v in _fx_multiplier("GBP", start, end).items()}
    with _LOCK:
        hit = _FX.get(currency)
        if hit and hit[0] <= start.isoformat() and hit[1] >= end.isoformat():
            return hit[2]
    try:
        _ccy, series = _chart(f"{currency}EUR=X", start, end)
    except Exception:
        if currency != "USD":
            raise
        _ccy, eurusd = _chart("EURUSD=X", start, end)
        series = {d: 1.0 / v for d, v in eurusd.items() if v}
    with _LOCK:
        _FX[currency] = (start.isoformat(), end.isoformat(), series)
    return series


def _to_eur(series: dict[str, float], currency: str, start: date, end: date) -> dict[str, float]:
    if not series:
        return {}
    if currency.upper() in ("EUR", ""):
        return series
    fx = _fx_multiplier(currency, start, end)
    out: dict[str, float] = {}
    last_fx = None
    for d in sorted(set(series) | set(fx)):
        if d in fx:
            last_fx = fx[d]
        if d in series and last_fx:
            out[d] = series[d] * last_fx
    return out


def _search(query: str) -> list[dict]:
    url = (
        "https://query2.finance.yahoo.com/v1/finance/search?q="
        + urllib.parse.quote(query)
        + "&quotesCount=8&newsCount=0"
    )
    return _get(url).get("quotes") or []


def _score(symbol: str, quote: dict) -> int:
    s = symbol.upper()
    score = 0
    if s.endswith(".DE"):
        score += 60
    elif s.endswith((".AS", ".PA", ".MI", ".VI")):
        score += 45
    elif s.endswith((".F", ".MU", ".BE", ".DU", ".HM")):
        score += 28
    elif s.endswith(".SG"):
        score += 8
    elif "." not in s:
        score += 18
    qtype = (quote.get("quoteType") or "").upper()
    if qtype == "MUTUALFUND":
        score -= 25
    elif qtype in ("ETF", "EQUITY", "CRYPTOCURRENCY"):
        score += 6
    return score


def _symbol_map() -> dict:
    path = CACHE / "symbols.json"
    return (_read_json(path) or {}) if path.exists() else {}


def resolve_symbol(isin: str, name: str) -> str:
    """ISIN -> Yahoo-Symbol. Treffer landen in cache/symbols.json und lassen sich dort von Hand korrigieren."""
    CACHE.mkdir(exist_ok=True)
    with _LOCK:
        mapping = _symbol_map()
        if isin in mapping:
            return mapping[isin]
    quotes = _search(isin)
    if not quotes and name:
        quotes = _search(name)
    ranked = sorted(
        ((q.get("symbol") or "", q) for q in quotes if q.get("symbol")),
        key=lambda item: _score(item[0], item[1]),
        reverse=True,
    )
    symbol = ranked[0][0] if ranked else ""
    if not symbol:
        raise RuntimeError(f"Kein Kurs gefunden für {name} ({isin})")
    with _LOCK:
        mapping = _symbol_map()
        mapping[isin] = symbol
        (CACHE / "symbols.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
    return symbol


def history_eur(symbol: str, start: date, end: date) -> dict[str, float]:
    currency, series = _chart(symbol, start, end)
    if currency.upper() == "GBX":
        series = {d: v / 100.0 for d, v in series.items()}
        currency = "GBP"
    return _to_eur(series, currency, start, end)


def benchmark_history(start: date, end: date, symbol: str | None = None) -> dict[str, float]:
    return history_eur(symbol or BENCHMARK_SYMBOL, start, end)


def histories_for(instruments: list[tuple[str, str]], start: date, end: date) -> dict[str, dict[str, float]]:
    """isin -> {datum: EUR-Kurs}. Lädt parallel."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    out: dict[str, dict[str, float]] = {}

    def one(isin: str, name: str) -> tuple[str, dict[str, float], str]:
        try:
            symbol = resolve_symbol(isin, name)
            return isin, history_eur(symbol, start, end), symbol
        except Exception as exc:  # noqa: BLE001
            print(f"  Kurs fehlt: {name} ({isin}): {exc}")
            return isin, {}, ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(one, isin, name) for isin, name in instruments]
        for fut in as_completed(futs):
            isin, series, symbol = fut.result()
            out[isin] = series
            if symbol:
                print(f"  {isin} -> {symbol} ({len(series)} Tage)")
    return out
