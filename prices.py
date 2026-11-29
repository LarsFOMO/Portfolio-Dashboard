"""Historische EUR-Kurse über Yahoo Finance, auf Platte gecacht."""

from __future__ import annotations

import json
import math
import os
import re
from bisect import bisect_right
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# Kurs-Cache. Im Repo liegt nur die geprüfte Symbol-Zuordnung (cache/symbols.json) als Startwert.
# Auf Vercel ist das Projektverzeichnis schreibgeschützt: dort wird nach /tmp geschrieben
# (bleibt erhalten, solange die Server-Instanz warm ist). SC_CACHE_DIR überschreibt den Ort.
REPO_CACHE = Path(__file__).resolve().parent / "cache"
CACHE = Path(os.environ.get("SC_CACHE_DIR") or ("/tmp/sc_cache" if os.environ.get("VERCEL") else REPO_CACHE))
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
    CACHE.mkdir(parents=True, exist_ok=True)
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
    # Bei manchen ETFs fehlen in den Tageskursen die letzten Wochen, der aktuelle Kurs steht aber in den
    # Metadaten. Ist er neuer als der letzte Tageskurs, wird er ergänzt (sonst Bewertung mit veraltetem Kurs).
    rmp, rmt = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if rmp and rmt:
        d = datetime.fromtimestamp(int(rmt) + offset, timezone.utc).date().isoformat()
        if not series or d > max(series):
            series[d] = float(rmp)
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


# Heimatbörse je ISIN-Land: Aktien werden dort bis Handelsschluss gehandelt, Xetra-Kurse von US-Aktien
# frieren dagegen um 17:30 Uhr ein und liegen abends neben dem Wert in der Scalable-App.
_HOME = {"US": "", "CA": ".TO", "AU": ".AX", "GB": ".L", "FR": ".PA", "NL": ".AS", "CH": ".SW", "DE": ".DE",
         "IT": ".MI", "ES": ".MC", "DK": ".CO", "SE": ".ST", "NO": ".OL", "FI": ".HE", "JP": ".T", "HK": ".HK"}


def _score(symbol: str, quote: dict, isin: str = "") -> int:
    s = symbol.upper()
    score = 0
    qtype = (quote.get("quoteType") or "").upper()
    home = _HOME.get(isin[:2].upper()) if isin else None
    if home is not None and qtype == "EQUITY":
        if (home == "" and "." not in s and "-" not in s) or (home and s.endswith(home)):
            score += 80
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
    if qtype == "MUTUALFUND":
        score -= 25
    elif qtype in ("ETF", "EQUITY", "CRYPTOCURRENCY"):
        score += 6
    return score


def _symbol_map() -> dict:
    """Symbol-Zuordnung: Startwerte aus dem Repo, darüber die zur Laufzeit gefundenen Treffer."""
    out: dict = {}
    for path in dict.fromkeys([REPO_CACHE / "symbols.json", CACHE / "symbols.json"]):
        if path.exists():
            out.update(_read_json(path) or {})
    return out


def _name_queries(names: list[str]) -> list[str]:
    """Suchvarianten aus den CSV-Namen: Klammerzusätze, Aktiengattung, ADR usw. entfernen, dann kürzen."""
    out: list[str] = []
    junk = {"a", "b", "c", "adr", "inc", "inc.", "corp", "corp.", "plc", "ag", "se", "sa", "nv", "ltd", "co", "&",
            "ucits", "etf", "-", "acc", "dist", "manufact.", "registered", "shares"}
    for name in names:
        base = re.sub(r"\(.*?\)", " ", name or "")
        base = re.sub(r"\s+", " ", base).strip()
        words = [w for w in base.split(" ") if w]
        core = [w for w in words if w.lower().strip(",.") not in junk]
        variants = [base, " ".join(core), " ".join(core[:3]), " ".join(core[:2])]
        if core and len(core[0]) > 4:
            variants.append(core[0])
        for q in variants:
            q = q.strip()
            if len(q) >= 3 and q not in out:
                out.append(q)
    return out


def _plausibility(series: dict[str, float], refs: list[tuple[str, float]]) -> float | None:
    """Wie gut passt eine EUR-Kursreihe zu den Handelspreisen der CSV? 0 = perfekt, None = passt nicht."""
    if len(series) < 20:
        return None
    if not refs:
        return 1.0  # nichts zu prüfen: akzeptieren, aber schlechter als ein geprüfter Treffer
    days = sorted(series)
    ratios = []
    for d, px in refs:
        i = bisect_right(days, d) - 1
        if i < 0 or px <= 0:
            continue
        gap = (date.fromisoformat(d) - date.fromisoformat(days[i])).days
        if gap > 7:
            continue
        ratios.append(px / series[days[i]])
    if not ratios:
        return None
    ratios.sort()
    med = ratios[len(ratios) // 2]
    inside = sum(1 for r in ratios if 0.85 <= r <= 1.18) / len(ratios)
    if not (0.85 <= med <= 1.18) or inside < 0.9:  # höchstens jeder zehnte Handelspreis darf ausreißen
        return None
    return abs(math.log(med)) + (1 - inside) * 0.1


_LEVER = re.compile(r"\b(\d(\.\d)?x|lev(erage[d]?)?|short|inverse|daily|ultra|bear|bull)\b", re.I)
_INDEX_WORDS = ("world", "usa", "s&p", "500", "nasdaq", "europe", "emerging", " em ", "acwi", "all-world", "india",
                "japan", "china", "dax", "stoxx", "dividend", "gold", "silver", "copper", "bitcoin", "semiconductor")


# Zusätze, die eine andere Index-Variante oder Anteilsklasse kennzeichnen. Steht so ein Zusatz im Treffer,
# muss er auch im Namen der eigenen Position stehen (z. B. "MSCI World SRI Climate" ≠ "MSCI World").
_QUALIFIERS = re.compile(
    r"\b(sri|esg|climate|clmt|paris|pab|ctb|screened|sustainab\w*|hedged|hdg|small\s*cap|smallcap|mid\s*cap|"
    r"value|growth|momentum|quality|min(imum)?\s*vol\w*|equal\s*weight\w*|high\s*div\w*|"
    r"financials?|energy|health\s*care|tech(nology)?|inf(ormation)?\s*tech\w*|utilities|materials|industrials|"
    r"real\s*estate|consumer|communication|islamic|ex\s+\w+)\b", re.I)


def _name_compatible(our_names: list[str], quote: dict) -> bool:
    """Grober Namensabgleich gegen Fehltreffer: kein Hebel-/Short-Produkt, bei Indexfonds derselbe Index und
    keine abweichende Variante (SRI/ESG/Hedged/Sektor …)."""
    theirs = f" {quote.get('shortname') or ''} {quote.get('longname') or ''} ".lower()
    ours = " " + " ".join(our_names).lower() + " "
    if theirs.strip() and _LEVER.search(theirs) and not _LEVER.search(ours):
        return False
    ours_idx = {w for w in _INDEX_WORDS if w in ours}
    their_idx = {w for w in _INDEX_WORDS if w in theirs}
    if ours_idx and their_idx and not ours_idx & their_idx:
        return False
    norm = lambda m: re.sub(r"\s+", " ", m.group(0).lower())  # noqa: E731
    ours_q = {norm(m) for m in _QUALIFIERS.finditer(ours)}
    their_q = {norm(m) for m in _QUALIFIERS.finditer(theirs)}
    if their_q - ours_q:
        return False
    return True


def resolve_symbol(isin: str, names: list[str] | str, start: date, end: date,
                   refs: list[tuple[str, float]] | None = None) -> tuple[str, dict[str, float]]:
    """ISIN -> (Yahoo-Symbol, EUR-Kurse).

    Kandidaten kommen aus der ISIN- und der Namenssuche. Genommen wird nur ein Symbol, dessen Kurse zu den
    Handelspreisen der CSV passen (``refs``: [(datum, EUR-Preis)]). Treffer landen in cache/symbols.json;
    ein dort von Hand eingetragenes Symbol mit führendem "!" wird ohne Prüfung übernommen.
    """
    CACHE.mkdir(parents=True, exist_ok=True)
    names = [names] if isinstance(names, str) else [n for n in names if n]
    refs = refs or []
    with _LOCK:
        cached = _symbol_map().get(isin)
    if cached and cached.startswith("!"):
        return cached[1:], history_eur(cached[1:], start, end)

    first_ref = min((d for d, _ in refs), default=None)

    def check(symbol: str) -> tuple[float, dict[str, float]] | None:
        """Passt das Symbol? Liefert (Güte, Kurse) oder None."""
        try:
            series = history_eur(symbol, start, end)
        except Exception:  # noqa: BLE001
            return None
        fit = _plausibility(series, refs)
        if fit is None:
            return None
        if max(series) < (end - timedelta(days=6)).isoformat():
            fit += 0.5  # Kurse veraltet: nur nehmen, wenn es nichts Besseres gibt
        if first_ref and min(series) > (date.fromisoformat(first_ref) - timedelta(days=10)).isoformat():
            return None  # Kurshistorie beginnt erst nach dem ersten Kauf
        return fit, series

    if cached:
        hit = check(cached)
        if hit and hit[0] < 0.5:
            return cached, hit[1]

    # Suchbegriffe vom genauesten (ISIN, voller Name) zum ungenauesten; sobald einer passende Treffer
    # liefert, wird nicht weiter gesucht. Unter den passenden Treffern entscheidet die Börse, dann die Güte.
    best: tuple[int, float, str, dict[str, float]] | None = None
    seen: set[str] = set()
    for q in [isin, *_name_queries(names)]:
        try:
            found = [x for x in _search(q) if x.get("symbol")]
        except Exception:  # noqa: BLE001
            found = []
        if q == isin and found and not refs:
            sym = max(found, key=lambda x: _score(x["symbol"], x, isin))["symbol"]
            return sym, history_eur(sym, start, end)  # nichts zu prüfen: ISIN-Treffer genügt
        fresh = [x for x in found if x["symbol"] not in seen]
        seen.update(x["symbol"] for x in fresh)
        for x in sorted(fresh, key=lambda x: _score(x["symbol"], x, isin), reverse=True)[:8]:
            if q != isin and not _name_compatible(names, x):
                continue
            hit = check(x["symbol"])
            if hit is None:
                continue
            key = (_score(x["symbol"], x, isin) - (40 if hit[0] >= 0.05 else 0) - (100 if hit[0] >= 0.5 else 0), -hit[0])
            if best is None or key > (best[0], -best[1]):
                best = (key[0], hit[0], x["symbol"], hit[1])
        if best is not None and best[1] < 0.05 and q != isin:
            break  # ISIN-Treffer allein reicht nicht: der volle Name findet oft die Heimatbörse
    if best is None:
        raise RuntimeError(f"Kein passender Kurs gefunden für {names[0] if names else isin} ({isin})")
    best = (best[1], best[2], best[3])
    with _LOCK:
        mapping = _symbol_map()
        mapping[isin] = best[1]
        (CACHE / "symbols.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
    return best[1], best[2]


def history_eur(symbol: str, start: date, end: date) -> dict[str, float]:
    currency, series = _chart(symbol, start, end)
    if currency.upper() == "GBX":
        series = {d: v / 100.0 for d, v in series.items()}
        currency = "GBP"
    return _to_eur(series, currency, start, end)


def benchmark_history(start: date, end: date, symbol: str | None = None) -> dict[str, float]:
    return history_eur(symbol or BENCHMARK_SYMBOL, start, end)


# Näherung für Fonds ohne eigene Kurshistorie (z. B. nach einer Fondsfusion eingestellt): ein ETF auf denselben
# Index, an jedem Handelstag auf den Handelspreis der CSV skaliert.
_PROXIES = [
    ("msci world", "EUNL.DE"), ("msci acwi", "IUSQ.DE"), ("all-world", "VWCE.DE"), ("s&p 500", "SXR8.DE"),
    ("nasdaq", "SXRV.DE"), ("msci em", "IS3N.DE"), ("emerging", "IS3N.DE"), ("dax", "EXS1.DE"),
    ("stoxx 50", "SXRT.DE"), ("stoxx europe 600", "EXSA.DE"),
]
PROXIED: dict[str, str] = {}  # isin -> Ersatzsymbol (für Hinweise in der Auswertung)


def _proxy_history(isin: str, names: list[str], start: date, end: date,
                   refs: list[tuple[str, float]]) -> tuple[str, dict[str, float]] | None:
    text = " ".join(names).lower()
    symbol = next((sym for key, sym in _PROXIES if key in text), None)
    if not symbol or not refs:
        return None
    base = history_eur(symbol, start, end)
    days = sorted(base)
    if len(days) < 20:
        return None
    # Skalierungsfaktor je Handelstag, dazwischen konstant (Tracking-Differenz wird so laufend korrigiert)
    anchors = []
    for d, px in sorted(refs):
        i = bisect_right(days, d) - 1
        if i >= 0 and base[days[i]] > 0:
            anchors.append((d, px / base[days[i]]))
    if not anchors:
        return None
    out, k = {}, 0
    for d in days:
        while k + 1 < len(anchors) and anchors[k + 1][0] <= d:
            k += 1
        out[d] = base[d] * anchors[k][1]
    PROXIED[isin] = symbol
    return symbol, out


def histories_for(instruments: list[tuple], start: date, end: date,
                  refs: dict[str, list[tuple[str, float]]] | None = None) -> dict[str, dict[str, float]]:
    """isin -> {datum: EUR-Kurs}. Lädt parallel. instruments: (isin, name oder [namen]).
    refs: Handelspreise je ISIN zur Prüfung des gefundenen Symbols."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    out: dict[str, dict[str, float]] = {}
    refs = refs or {}
    PROXIED.clear()

    def one(isin: str, names) -> tuple[str, dict[str, float], str]:
        names_l = [names] if isinstance(names, str) else list(names)
        try:
            symbol, series = resolve_symbol(isin, names_l, start, end, refs.get(isin))
            return isin, series, symbol
        except Exception as exc:  # noqa: BLE001
            try:
                proxy = _proxy_history(isin, names_l, start, end, refs.get(isin) or [])
            except Exception:  # noqa: BLE001
                proxy = None
            if proxy:
                print(f"  {isin}: kein eigener Kurs, Näherung über {proxy[0]}")
                return isin, proxy[1], proxy[0]
            print(f"  Kurs fehlt: {names_l[0] if names_l else isin} ({isin}): {exc}")
            return isin, {}, ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(one, isin, names) for isin, names in instruments]
        for fut in as_completed(futs):
            isin, series, symbol = fut.result()
            out[isin] = series
            if symbol:
                print(f"  {isin} -> {symbol} ({len(series)} Tage)")
    return out
