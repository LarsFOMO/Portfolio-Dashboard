"""Scalable-Capital-CSV einlesen und chronologisch nachbuchen (FIFO-Lots, Cashflows, Dividenden)."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta


def parse_num(raw: str | None) -> float:
    if raw is None:
        return 0.0
    s = str(raw).strip().strip('"').replace(" ", "")
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return float(s)


def parse_date(raw: str) -> date:
    return datetime.strptime(raw.strip(), "%Y-%m-%d").date()


@dataclass
class Tx:
    dt: datetime
    day: date
    status: str
    reference: str
    name: str
    asset_type: str
    kind: str
    isin: str
    shares: float
    price: float
    amount: float
    fee: float
    tax: float
    currency: str
    raw_type: str


@dataclass
class Lot:
    """Eine Kauf-Tranche (FIFO). ``shares``/``cost`` sind der Restbestand, ``orig_*`` der ursprüngliche Kauf."""

    isin: str
    orig_isin: str
    day: date
    shares: float
    cost: float
    orig_shares: float
    orig_cost: float
    px: float  # Ausführungskurs in Einheiten der ursprünglichen ISIN
    source: str  # buy | reinvest | transfer | corporate_action
    external: bool  # True = frisches Geld, False = reinvestierte Dividende
    mult: float = 1.0  # Aktien-Umrechnung durch Corporate Actions
    sold_shares: float = 0.0
    sold_proceeds: float = 0.0
    sold_cost: float = 0.0


@dataclass
class Pos:
    isin: str
    name: str
    lots: list = field(default_factory=list)
    external_in: float = 0.0
    sell_proceeds: float = 0.0
    realized: float = 0.0
    div_net: float = 0.0
    div_gross: float = 0.0
    div_tax: float = 0.0
    div_cash: float = 0.0  # netto, nicht reinvestiert
    fees: float = 0.0
    trade_tax: float = 0.0
    bought_shares: float = 0.0
    sold_shares: float = 0.0
    first_day: date | None = None
    last_day: date | None = None
    buy_count: int = 0
    sell_count: int = 0
    flows: list = field(default_factory=list)  # (datum, betrag, 'buy'|'sell'|'div')

    @property
    def shares(self) -> float:
        return sum(l.shares for l in self.lots)

    @property
    def cost(self) -> float:
        return sum(l.cost for l in self.lots)

    def _touch(self, day: date) -> None:
        self.first_day = day if self.first_day is None else min(self.first_day, day)
        self.last_day = day if self.last_day is None else max(self.last_day, day)

    def buy(self, day: date, shares: float, cost: float, price: float, external: bool, source: str) -> Lot | None:
        if shares <= 0:
            return None
        lot = Lot(self.isin, self.isin, day, shares, cost, shares, cost, price, source, external)
        self.lots.append(lot)
        self.bought_shares += shares
        self._touch(day)
        if external:
            self.external_in += cost
            self.buy_count += 1
            self.flows.append((day, -cost, "buy"))
        return lot

    def sell(self, day: date, shares: float, proceeds: float, ref: str = "") -> tuple[list[dict], float]:
        """FIFO-Verkauf. Liefert (Zeilen je verbrauchter Tranche, nicht gedeckte Stückzahl)."""
        self._touch(day)
        self.sell_count += 1
        self.sold_shares += shares
        self.sell_proceeds += proceeds
        self.flows.append((day, proceeds, "sell"))
        per_share = proceeds / shares if shares else 0.0
        rows: list[dict] = []
        remaining = shares
        self.lots.sort(key=lambda l: l.day)
        for lot in self.lots:
            if remaining <= 1e-9:
                break
            if lot.shares <= 1e-12:
                continue
            take = min(lot.shares, remaining)
            cost_out = lot.cost * (take / lot.shares)
            part = per_share * take
            lot.shares -= take
            lot.cost -= cost_out
            lot.sold_shares += take
            lot.sold_proceeds += part
            lot.sold_cost += cost_out
            self.realized += part - cost_out
            remaining -= take
            rows.append(
                {
                    "isin": self.isin, "name": self.name, "ref": ref, "buy_day": lot.day, "sell_day": day,
                    "shares": take, "cost": cost_out, "proceeds": part, "gain": part - cost_out,
                    "sell_price": per_share, "source": lot.source,
                }
            )
        self.lots = [l for l in self.lots if l.shares > 1e-9]
        uncovered = remaining if remaining > 1e-6 else 0.0
        if uncovered:
            part = per_share * uncovered
            self.realized += part
            rows.append(
                {
                    "isin": self.isin, "name": self.name, "ref": ref, "buy_day": None, "sell_day": day,
                    "shares": uncovered, "cost": 0.0, "proceeds": part, "gain": part,
                    "sell_price": per_share, "source": "uncovered",
                }
            )
        return rows, uncovered

    def add_div(self, day: date, net: float, tax: float, reinvested: bool) -> None:
        self._touch(day)
        self.div_net += net
        self.div_tax += tax
        self.div_gross += net + tax
        if not reinvested:
            self.div_cash += net
            self.flows.append((day, net, "div"))

    def absorb(self, other: "Pos") -> None:
        for attr in (
            "external_in", "sell_proceeds", "realized", "div_net", "div_gross", "div_tax", "div_cash",
            "fees", "trade_tax", "bought_shares", "sold_shares", "buy_count", "sell_count",
        ):
            setattr(self, attr, getattr(self, attr) + getattr(other, attr))
            setattr(other, attr, 0 if attr.endswith("count") else 0.0)
        self.flows.extend(other.flows)
        other.flows = []
        for d in (other.first_day, other.last_day):
            if d:
                self._touch(d)


def _kind(raw: str) -> str:
    t = (raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "saving_plan": "buy", "savings_plan": "buy", "savingsplan": "buy", "sparplan": "buy",
        "reinvestment": "reinvestment_distribution", "dividend": "distribution",
        "tax": "taxes", "interest_payment": "interest",
    }
    return aliases.get(t, t)


def load_transactions(csv_text: str) -> tuple[list[Tx], list[str]]:
    warnings: list[str] = []
    sample = csv_text.lstrip("﻿")
    lines = sample.splitlines()
    first = lines[0] if lines else ""
    delimiter = ";" if first.count(";") >= first.count(",") else ","
    reader = csv.DictReader(io.StringIO(sample), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("Die Datei hat keine Kopfzeile.")
    fields = {name.strip().lower(): name for name in reader.fieldnames if name}
    missing = [c for c in ("date", "type", "isin") if c not in fields]
    if missing:
        raise ValueError(
            "Das ist keine Scalable-Capital-Transaktions-CSV. Erwartet werden die Spalten date, type und isin."
        )

    def col(row: dict, key: str) -> str:
        name = fields.get(key)
        return (row.get(name) or "").strip().strip('"') if name else ""

    seen: set[str] = set()
    items: list[Tx] = []
    skipped = 0
    for row in reader:
        reference = col(row, "reference")
        if reference and reference in seen:
            continue
        if reference:
            seen.add(reference)
        status = col(row, "status") or "Executed"
        if status.lower() not in ("executed", "executed.", "abgeschlossen"):
            skipped += 1
            continue
        day_s = col(row, "date")
        if not day_s:
            continue
        day = parse_date(day_s)
        clock = col(row, "time") or "12:00:00"
        try:
            dt = datetime.strptime(f"{day_s} {clock}", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            dt = datetime.combine(day, datetime.min.time())
        items.append(
            Tx(
                dt=dt, day=day, status=status, reference=reference,
                name=col(row, "description") or col(row, "isin"),
                asset_type=col(row, "assettype"), kind=_kind(col(row, "type")), isin=col(row, "isin"),
                shares=parse_num(col(row, "shares")), price=parse_num(col(row, "price")),
                amount=parse_num(col(row, "amount")), fee=parse_num(col(row, "fee")),
                tax=parse_num(col(row, "tax")), currency=col(row, "currency") or "EUR",
                raw_type=col(row, "type"),
            )
        )
    if skipped:
        warnings.append(f"{skipped} Buchungen mit Status ungleich „Executed“ wurden ignoriert.")
    if not items:
        raise ValueError("Die Datei enthält keine ausgeführten Buchungen.")

    def sort_key(t: Tx):
        # Bei Fondstausch (Corporate Action) zuerst die Auslieferung, dann die Einbuchung.
        ca_rank = 0 if t.kind == "corporate_action" and t.shares < 0 else 1
        return (t.dt, ca_rank, t.kind, t.reference)

    items.sort(key=sort_key)
    return items, warnings


def _pair_transfers(txs: list[Tx]) -> set[int]:
    """Ein- und Auslieferungen derselben ISIN (Depotwechsel) heben sich auf und werden ignoriert."""
    indexes = [i for i, t in enumerate(txs) if t.kind == "security_transfer" and t.isin]
    used: set[int] = set()
    for a in indexes:
        if a in used:
            continue
        ta = txs[a]
        for b in indexes:
            if b <= a or b in used:
                continue
            tb = txs[b]
            if ta.isin != tb.isin or ta.shares * tb.shares >= 0:
                continue
            if abs((ta.day - tb.day).days) > 10:
                continue
            scale = max(abs(ta.shares), 1e-9)
            if abs(abs(ta.shares) - abs(tb.shares)) <= max(0.02, 0.015 * scale):
                used.update((a, b))
                break
    return used


def bucket_of(name: str, isin: str = "") -> str:
    n = name.lower()
    if any(k in n for k in ("bitcoin", "crypto", "ethereum")):
        return "Krypto"
    if any(k in n for k in ("gold", "silver", "silber", "copper", "miner", "uranium", "platin")):
        return "Rohstoffe"
    etf_words = (
        "msci", "ftse", "etf", "amundi", "ishares", "vanguard", "spdr", "xtrackers", "global x",
        "invesco", "wisdomtree", "vaneck", "lyxor", "nasdaq-100", "s&p 500", "franklin",
    )
    if any(k in n for k in etf_words) or isin[:2] in ("IE", "LU"):
        return "ETF"
    return "Einzelaktie"


def simulate(txs: list[Tx], end_day: date, warnings: list[str]) -> dict:
    """Spielt alle Buchungen chronologisch durch. Liefert Bestände je Tag, Cashflows, Lots und Dividenden."""
    ignored = _pair_transfers(txs)
    names: dict[str, str] = {}
    for t in txs:
        if t.isin and t.name:
            names[t.isin] = t.name

    # Ausschüttungen den Wiederanlagen zuordnen (gleiche ISIN, wenige Tage später).
    # Hinweis: "amount" einer Ausschüttung ist NETTO (nach Steuer); die Wiederanlage entspricht diesem Betrag.
    reinv_used: set[int] = set()
    dist_reinvested: set[int] = set()
    reinv_idx = [i for i, t in enumerate(txs) if t.kind == "reinvestment_distribution"]
    for i, t in enumerate(txs):
        if t.kind != "distribution" or not t.isin or t.amount <= 0:
            continue
        best = None
        for j in reinv_idx:
            r = txs[j]
            if j in reinv_used or r.isin != t.isin or not (-1 <= (r.day - t.day).days <= 12):
                continue
            diff = abs(abs(r.amount) - t.amount) / t.amount
            if diff <= 0.08 and (best is None or diff < best[0]):
                best = (diff, j)
        if best:
            reinv_used.add(best[1])
            dist_reinvested.add(i)

    # Fondstausch: genau eine Aus- und eine Einbuchung am selben Tag.
    ca_groups: dict[date, list[int]] = defaultdict(list)
    for i, t in enumerate(txs):
        if t.kind == "corporate_action":
            ca_groups[t.day].append(i)
    ca_pair: dict[int, int] = {}
    ca_skip: set[int] = set()
    for idxs in ca_groups.values():
        outs = [i for i in idxs if txs[i].shares < 0]
        ins = [i for i in idxs if txs[i].shares > 0]
        if len(outs) == 1 and len(ins) == 1:
            ca_pair[outs[0]] = ins[0]
            ca_skip.add(ins[0])

    first_day = min(t.day for t in txs)
    n = (end_day - first_day).days + 1
    calendar = [first_day + timedelta(days=i) for i in range(n)]

    positions: dict[str, Pos] = {}

    def pos(isin: str) -> Pos:
        p = positions.get(isin)
        if p is None:
            p = positions[isin] = Pos(isin=isin, name=names.get(isin, isin))
        return p

    buy_cf = [0.0] * n
    sell_cf = [0.0] * n
    div_cash = [0.0] * n
    cf_isin: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    changes: dict[str, list[tuple[int, float]]] = defaultdict(list)
    trade_px: dict[str, dict[date, float]] = defaultdict(dict)
    all_lots: list[Lot] = []
    realized: list[dict] = []
    div_records: list[dict] = []
    alias: dict[str, str] = {}
    fees_by_year: dict[int, float] = defaultdict(float)  # Ordergebühren
    account_fees_by_year: dict[int, float] = defaultdict(float)  # Kontoentgelte (z. B. PRIME+-Abo)
    trade_tax_by_year: dict[int, float] = defaultdict(float)
    refunds: list[tuple[date, float]] = []
    other_taxes: list[tuple[date, float]] = []
    interest: list[dict] = []  # Guthabenzinsen (Verrechnungskonto) – nicht Teil der Wertpapier-Rendite
    unknown: set[str] = set()
    counts = defaultdict(int)

    touched: set[str] = set()
    cur_day: date | None = None

    def flush() -> None:
        if cur_day is None:
            return
        i = (cur_day - first_day).days
        for isin in touched:
            changes[isin].append((i, positions[isin].shares))
        touched.clear()

    for idx, t in enumerate(txs):
        if t.day != cur_day:
            flush()
            cur_day = t.day
        if t.price > 0 and t.isin:
            trade_px[t.isin][t.day] = t.price
        if idx in ignored or idx in ca_skip:
            continue
        i = (t.day - first_day).days
        yr = t.day.year
        if t.kind in ("buy", "sell", "reinvestment_distribution"):
            fees_by_year[yr] += abs(t.fee)
            trade_tax_by_year[yr] += abs(t.tax)

        if idx in ca_pair:
            inn = txs[ca_pair[idx]]
            src, dst = pos(t.isin), pos(inn.isin)
            remove, add = abs(t.shares), abs(inn.shares)
            ratio = add / remove if remove else 1.0
            src.lots.sort(key=lambda l: l.day)
            rem = remove
            for lot in list(src.lots):
                if rem <= 1e-9:
                    break
                take = min(lot.shares, rem)
                rem -= take
                if take < lot.shares - 1e-9:
                    f = take / lot.shares
                    part = Lot(
                        inn.isin, lot.orig_isin, lot.day, take * ratio, lot.cost * f, lot.orig_shares * f * ratio,
                        lot.orig_cost * f, lot.px, lot.source, lot.external, lot.mult * ratio,
                        lot.sold_shares * f * ratio, lot.sold_proceeds * f, lot.sold_cost * f,
                    )
                    for attr in ("shares", "cost", "orig_shares", "orig_cost", "sold_shares", "sold_proceeds", "sold_cost"):
                        setattr(lot, attr, getattr(lot, attr) * (1 - f))
                    all_lots.append(part)
                    dst.lots.append(part)
                else:
                    src.lots.remove(lot)
                    lot.isin = inn.isin
                    for attr in ("shares", "orig_shares", "sold_shares"):
                        setattr(lot, attr, getattr(lot, attr) * ratio)
                    lot.mult *= ratio
                    dst.lots.append(lot)
            if rem > 1e-6:
                missing = rem / remove
                cost = abs(t.amount) * missing
                lot = dst.buy(t.day, add * missing, cost, cost / (add * missing) if add else 0.0, True, "corporate_action")
                if lot:
                    all_lots.append(lot)
                    buy_cf[i] += cost
                    cf_isin[inn.isin][i] += cost
                warnings.append(
                    f"{inn.name} entstand per Corporate Action ohne vollständigen Bestand im Export. "
                    "Der fehlende Teil zählt als Einzahlung zum Umbuchungskurs."
                )
            dst.name = inn.name or dst.name
            if src.shares <= 1e-6:
                dst.absorb(src)
                alias[src.isin] = dst.isin
            touched.update((src.isin, dst.isin))
            counts["corporate_actions"] += 1
            continue

        p = pos(t.isin) if t.isin else None
        if t.kind == "buy" and p:
            cost = abs(t.amount) + abs(t.fee) + abs(t.tax)
            lot = p.buy(t.day, abs(t.shares), cost, t.price, True, "buy")
            p.fees += abs(t.fee)
            p.trade_tax += abs(t.tax)
            if lot:
                all_lots.append(lot)
                buy_cf[i] += cost
                cf_isin[t.isin][i] += cost
                touched.add(t.isin)
                counts["buys"] += 1
        elif t.kind == "sell" and p:
            proceeds = abs(t.amount) - abs(t.fee) - abs(t.tax)
            p.fees += abs(t.fee)
            p.trade_tax += abs(t.tax)
            rows, uncovered = p.sell(t.day, abs(t.shares), proceeds, t.reference)
            realized.extend(rows)
            if uncovered:
                warnings.append(
                    f"Verkauf von {t.name} am {t.day.strftime('%d.%m.%Y')} übersteigt den Bestand im Export. "
                    "Der Export beginnt vermutlich nach dem Kauf."
                )
            sell_cf[i] += proceeds
            cf_isin[t.isin][i] -= proceeds
            touched.add(t.isin)
            counts["sells"] += 1
        elif t.kind == "reinvestment_distribution" and p:
            cost = abs(t.amount) + abs(t.fee) + abs(t.tax)
            lot = p.buy(t.day, abs(t.shares), cost, t.price, False, "reinvest")
            p.fees += abs(t.fee)
            if lot:
                all_lots.append(lot)
                touched.add(t.isin)
            if idx not in reinv_used:  # Wiederanlage ohne Ausschüttungszeile: als Ertrag werten
                p.add_div(t.day, cost, 0.0, True)
                div_records.append(
                    {"day": t.day, "isin": t.isin, "name": t.name, "net": cost, "tax": 0.0, "gross": cost, "reinvested": True}
                )
            counts["reinvestments"] += 1
        elif t.kind == "distribution":
            # Vorzeichen beachten: Stornobuchungen (CANCEL-…) haben negative Beträge.
            net, tax = t.amount, t.tax
            reinvested = idx in dist_reinvested
            if p:
                p.add_div(t.day, net, tax, reinvested)
            div_records.append(
                {"day": t.day, "isin": t.isin, "name": t.name, "net": net, "tax": tax, "gross": net + tax, "reinvested": reinvested}
            )
            if not reinvested:
                div_cash[i] += net
                if t.isin:
                    cf_isin[t.isin][i] -= net
            counts["distributions"] += 1
        elif t.kind == "security_transfer" and p:
            notion = abs(t.amount) if t.amount else abs(t.shares * t.price)
            if t.shares > 0:
                lot = p.buy(t.day, t.shares, notion, t.price, True, "transfer")
                if lot:
                    all_lots.append(lot)
                    buy_cf[i] += notion
                    cf_isin[t.isin][i] += notion
                warnings.append(
                    f"Einlieferung {t.name} am {t.day.strftime('%d.%m.%Y')} ohne passende Auslieferung. "
                    "Sie zählt als Einstand zum Umbuchungskurs."
                )
            elif t.shares < 0:
                rows, _ = p.sell(t.day, abs(t.shares), notion, t.reference)
                realized.extend(rows)
                sell_cf[i] += notion
                cf_isin[t.isin][i] -= notion
                warnings.append(
                    f"Auslieferung {t.name} am {t.day.strftime('%d.%m.%Y')} ohne Rückbuchung. Sie zählt als Entnahme."
                )
            touched.add(t.isin)
        elif t.kind == "taxes":
            # Positiver Betrag = Erstattung (z. B. Verlustverrechnung), negativer = Belastung.
            (refunds if t.amount > 0 else other_taxes).append((t.day, abs(t.amount)))
        elif t.kind == "interest":
            # Vorzeichen beibehalten: STORNO-Buchungen sind negativ. Steuer steht in der tax-Spalte.
            interest.append({"day": t.day, "net": t.amount, "tax": t.tax if t.amount >= 0 else -abs(t.tax)})
        elif t.kind == "fee":
            # Gebührenbuchung ohne Wertpapier = Kontoentgelt (Abo); mit ISIN = Gebühr zu einer Position
            (fees_by_year if t.isin else account_fees_by_year)[yr] += abs(t.amount) + abs(t.fee)
        elif t.kind in ("deposit", "withdrawal", "corporate_action"):
            pass
        elif t.raw_type:
            unknown.add(t.raw_type)
    flush()

    if unknown:
        warnings.append("Nicht erkannte Buchungsarten: " + ", ".join(sorted(unknown)) + ".")
    if ignored:
        warnings.append(f"{len(ignored)} Umbuchungen zwischen Depots heben sich auf und ändern die Rendite nicht.")

    hist: dict[str, list[float]] = {}
    for isin, ch in changes.items():
        arr = [0.0] * n
        cur, j = 0.0, 0
        for i in range(n):
            while j < len(ch) and ch[j][0] <= i:
                cur = ch[j][1]
                j += 1
            arr[i] = cur
        hist[isin] = arr

    def canon(isin: str) -> str:
        seen = 0
        while isin in alias and seen < 10:
            isin, seen = alias[isin], seen + 1
        return isin

    for r in realized:
        r["isin"] = canon(r["isin"])
    for d in div_records:
        d["isin"] = canon(d["isin"]) if d["isin"] else ""

    return {
        "calendar": calendar, "first_day": first_day, "positions": positions, "names": names, "hist": hist,
        "buy_cf": buy_cf, "sell_cf": sell_cf, "div_cash": div_cash, "cf_isin": cf_isin, "trade_px": trade_px,
        "lots": all_lots, "realized": realized, "div_records": div_records, "alias": alias, "canon": canon,
        "fees_by_year": dict(fees_by_year), "account_fees_by_year": dict(account_fees_by_year),
        "trade_tax_by_year": dict(trade_tax_by_year),
        "refunds": refunds, "other_taxes": other_taxes, "interest": interest, "counts": dict(counts),
        "ignored": ignored, "dist_reinvested": dist_reinvested,
    }
