# Portfolio-Dashboard für Scalable Capital

Wertet den Transaktionsexport (CSV) von Scalable Capital aus und vergleicht die Performance mit
MSCI World, S&P 500, Nasdaq-100, MSCI ACWI, MSCI EM, DAX und Euro Stoxx 50.

## Voraussetzungen

Python 3.12 und Flask:

```
pip install flask
```

Kurse werden von Yahoo Finance geladen und im Ordner `cache/` gespeichert.

## Web-App (empfohlen)

```
python app.py
```

Unter Windows geht auch ein Doppelklick auf `start_webapp.bat`. Der Browser öffnet sich auf
http://127.0.0.1:5000. Dort die CSV hineinziehen; mehrere Exporte (z. B. zwei Depots) werden
zusammengeführt. Das erste Laden der Kurse dauert etwa eine Minute, danach kommen sie aus dem Cache.

Mit `python app.py --no-browser` startet der Server, ohne den Browser zu öffnen.

Das Dashboard hat diese Tabs:

- **Übersicht:** Depotwert, Gewinn, Rendite (zeitgewichtet und XIRR), Rangliste gegen alle Indizes
- **Index-Vergleich:** Indizes ein-/ausblenden, Zeitraum wählen, Kennzahlen je Index
  (Sharpe, Sortino, Beta, Alpha, Tracking Error, Capture-Ratios), Simulation derselben Käufe im Index
- **Rendite & Verlauf:** Monats-Heatmap, Gewinnverlauf, Drawdowns
- **Risiko:** Volatilität, Value at Risk, Verteilung der Tagesrenditen, Rendite vs. Risiko
- **Positionen:** offene und geschlossene Positionen, Gewinnbeitrag, Aufteilung
- **Timing & Handel:** Timing-Effekt, Einmalanlage-Vergleich, Kaufjahrgänge, Verkäufe
- **Dividenden & Kosten:** Dividenden je Jahr/Monat/Position, Quellensteuer, Gebühren
- **Hinweise:** fehlende Kurse, Methodik, JSON-Export

## Statischer HTML-Report

```
python report.py mySCDATA.csv
```

Erzeugt `report.html`. Optionen: `--offline` (keine Kurse laden), `--no-extra` (nur MSCI World),
`--rf 0.02` (risikoloser Zins), `--out datei.html`, `--json ergebnis.json`.

## CSV exportieren

In der Scalable-App: **Profil → Transaktionen → Export (CSV)**.
