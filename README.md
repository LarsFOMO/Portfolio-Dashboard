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
- **Dividenden & Kosten:** Dividenden je Jahr/Monat/Position, Steuern, Order- und Kontogebühren
- **Hinweise:** fehlende Kurse, Methodik, JSON-Export

### Gespeicherte Daten

Die zuletzt hochgeladene CSV bleibt gespeichert. Beim nächsten Öffnen erscheint sofort das Dashboard;
sind die Kurse älter als 3 Stunden, wird im Hintergrund mit aktuellen Kursen neu gerechnet.
Eine neue CSV ersetzt die gespeicherte. „Gespeicherte Daten löschen“ entfernt sie.

- **Lokal** liegt die CSV in `data/saved.json.gz` (nicht im Git).
- **Auf Vercel** braucht es einen Speicher und ein Passwort, siehe unten. Ohne beides bleibt die CSV nur im
  jeweiligen Browser.

## Deployment auf Vercel

Das Repository lässt sich direkt mit Vercel verbinden (`api/index.py` ist der Einstiegspunkt,
`vercel.json` regelt Laufzeit und Weiterleitung).

Damit die Daten auf allen Geräten (z. B. auch am Smartphone) ohne erneutes Hochladen erscheinen:

1. **MongoDB Atlas vorbereiten** (Free Tier reicht; gespeichert wird ein einzelnes Dokument von ~100 KB):
   - **Database Access:** einen Datenbank-Benutzer mit Passwort anlegen (Rolle „Read and write to any database“).
   - **Network Access:** `0.0.0.0/0` erlauben. Vercel-Funktionen haben keine festen IP-Adressen; der Zugang
     ist trotzdem durch Benutzer und Passwort geschützt.
   - **Connect → Drivers:** den Verbindungs-String kopieren, z. B.
     `mongodb+srv://<benutzer>:<passwort>@cluster0.xxxxx.mongodb.net/sc_analyse?retryWrites=true&w=majority`
     (`/sc_analyse` ist der Datenbankname; fehlt er, wird `sc_analyse` verwendet).
2. **Umgebungsvariablen in Vercel:** Projekt → **Settings → Environment Variables** (Environment: Production):
   - `MONGODB_URI` = der Verbindungs-String aus Schritt 1
   - `APP_PASSWORD` = ein eigenes Passwort für die Seite
3. **Neu deployen:** Deployments → beim neuesten Deployment **Redeploy** (Umgebungsvariablen gelten erst
   nach einem neuen Deployment).

Alternativ zu MongoDB funktioniert auch Upstash Redis aus dem Vercel Marketplace
(`KV_REST_API_URL`/`KV_REST_API_TOKEN` bzw. `UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`).
Ist `MONGODB_URI` gesetzt, wird MongoDB verwendet.

Danach fragt die Seite nach dem Passwort (das Gerät bleibt 180 Tage angemeldet). Ohne `APP_PASSWORD`
speichert der Server auf Vercel bewusst nichts, damit nicht jeder mit dem Link das Depot sehen kann.
Auf der Upload-Seite steht, ob der Server-Speicher aktiv ist.

## Statischer HTML-Report

```
python report.py mySCDATA.csv
```

Erzeugt `report.html`. Optionen: `--offline` (keine Kurse laden), `--no-extra` (nur MSCI World),
`--rf 0.02` (risikoloser Zins), `--out datei.html`, `--json ergebnis.json`.

## CSV exportieren

In der Scalable-App: **Profil → Transaktionen → Export (CSV)**.
