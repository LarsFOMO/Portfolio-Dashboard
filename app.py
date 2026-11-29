"""Web-App: Scalable-Capital-CSV hochladen -> interaktives Performance-Dashboard.

Start:  python app.py   (öffnet http://127.0.0.1:5000)
"""

from __future__ import annotations

import io
import os
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

import analyzer
from prices import BENCHMARK_NAME, BENCHMARK_SYMBOL, EXTRA_BENCHMARKS

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024


class _RestoreRewrittenPath:
    """Vercel leitet alle Pfade per Rewrite auf /api/index?__path=/<original> um (siehe vercel.json).
    Je nach Projektmodus sieht Flask danach den Ziel- statt des Originalpfads; hier wird der
    Originalpfad vor dem Routing wiederhergestellt. Lokal ändert das nichts."""

    def __init__(self, wsgi):
        self.wsgi = wsgi

    def __call__(self, environ, start_response):
        qs = environ.get("QUERY_STRING", "")
        if "__path=" in qs:
            params = urllib.parse.parse_qsl(qs, keep_blank_values=True)
            original = next((v for k, v in params if k == "__path"), "")
            environ["PATH_INFO"] = "/" + original.lstrip("/")
            environ["QUERY_STRING"] = urllib.parse.urlencode([(k, v) for k, v in params if k != "__path"])
        elif environ.get("PATH_INFO", "").rstrip("/") in ("/api/index", "/api/index.py"):
            environ["PATH_INFO"] = "/"
        return self.wsgi(environ, start_response)


app.wsgi_app = _RestoreRewrittenPath(app.wsgi_app)

SYNC_MODE = bool(os.environ.get("VERCEL"))  # auf Vercel ohne Hintergrund-Jobs rechnen
_JOBS: dict[str, dict] = {}
_RUN_LOCK = threading.Lock()  # Kursladen ist nicht für parallele Läufe gedacht


class _LogTee(io.TextIOBase):
    """Leitet print()-Ausgaben der Engine zusätzlich ins Log des laufenden Jobs."""

    def __init__(self, orig):
        self.orig = orig
        self.job: dict | None = None

    def write(self, s: str) -> int:
        try:
            self.orig.write(s)
        except Exception:  # noqa: BLE001  (z. B. Konsole ohne UTF-8)
            pass
        job = self.job
        if job is not None:
            for line in s.splitlines():
                line = line.strip()
                if line:
                    job["log"].append(line)
                    del job["log"][:-200]
        return len(s)

    def flush(self) -> None:
        try:
            self.orig.flush()
        except Exception:  # noqa: BLE001
            pass


_TEE = _LogTee(sys.stdout)
sys.stdout = _TEE


def merge_csvs(texts: list[str]) -> str:
    """Mehrere Exporte (z. B. zwei Depots oder überlappende Zeiträume) zu einer CSV vereinen."""
    header, rows, seen = None, [], set()
    for t in texts:
        lines = [ln for ln in t.replace("\r\n", "\n").split("\n") if ln.strip()]
        if not lines:
            continue
        if header is None:
            header = lines[0]
        elif lines[0].strip() != header.strip():
            raise ValueError("Die CSV-Dateien haben unterschiedliche Spalten. Bitte nur Scalable-Capital-Exporte verwenden.")
        for ln in lines[1:]:
            if ln not in seen:
                seen.add(ln)
                rows.append(ln)
    if header is None:
        raise ValueError("Die Datei ist leer.")
    return "\n".join([header, *rows]) + "\n"


def _run(job: dict, csv_text: str, with_prices: bool, rf: float) -> None:
    with _RUN_LOCK:
        job["status"] = "running"
        _TEE.job = job
        try:
            res = analyzer.analyze(csv_text, with_prices=with_prices, rf=rf, extra_benchmarks=True)
            res["benchmark_meta"] = {"name": BENCHMARK_NAME, "symbol": BENCHMARK_SYMBOL}
            job["result"] = res
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            job["error"] = str(exc) or exc.__class__.__name__
            job["status"] = "error"
        finally:
            _TEE.job = None
            job["finished"] = time.time()


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:name>")
def static_files(name: str):
    return send_from_directory(STATIC, name)


@app.get("/api/benchmarks")
def benchmarks():
    return jsonify({"main": {"name": BENCHMARK_NAME, "symbol": BENCHMARK_SYMBOL}, "extra": EXTRA_BENCHMARKS})


@app.post("/api/analyze")
def start_analysis():
    files = request.files.getlist("files")
    if not files:
        return jsonify({"error": "Keine Datei übermittelt."}), 400
    texts = []
    for f in files:
        raw = f.read()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texts.append(raw.decode(enc))
                break
            except UnicodeDecodeError:
                continue
    try:
        csv_text = merge_csvs(texts)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if "isin" not in csv_text.split("\n", 1)[0].lower():
        return jsonify({"error": "Das sieht nicht nach einem Scalable-Capital-Transaktionsexport aus (Spalte 'isin' fehlt)."}), 400
    try:
        rf = float(request.form.get("rf", "2").replace(",", ".")) / 100.0
    except ValueError:
        rf = analyzer.RF_DEFAULT
    with_prices = request.form.get("offline") not in ("1", "true", "on")

    # Serverless (Vercel): Hintergrund-Threads überleben die Antwort nicht, Folgeanfragen landen evtl. in einer
    # anderen Instanz. Dort deshalb direkt in dieser Anfrage rechnen und das Ergebnis sofort zurückgeben.
    if SYNC_MODE or request.args.get("sync") == "1":
        try:
            res = analyzer.analyze(csv_text, with_prices=with_prices, rf=rf, extra_benchmarks=True)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"error": str(exc) or exc.__class__.__name__}), 500
        res["benchmark_meta"] = {"name": BENCHMARK_NAME, "symbol": BENCHMARK_SYMBOL}
        return jsonify({"result": res})

    # alte Jobs aufräumen
    now = time.time()
    for k in [k for k, j in _JOBS.items() if j.get("finished") and now - j["finished"] > 1800]:
        _JOBS.pop(k, None)

    jid = uuid.uuid4().hex
    job = {"status": "queued", "log": [], "started": now, "files": [f.filename for f in files]}
    _JOBS[jid] = job
    threading.Thread(target=_run, args=(job, csv_text, with_prices, rf), daemon=True).start()
    return jsonify({"job": jid})


@app.get("/api/job/<jid>")
def job_status(jid: str):
    job = _JOBS.get(jid)
    if not job:
        return jsonify({"error": "Unbekannter Auftrag."}), 404
    out = {"status": job["status"], "log": job["log"][-12:], "elapsed": time.time() - job["started"]}
    if job["status"] == "done":
        out["result"] = job["result"]
    elif job["status"] == "error":
        out["error"] = job["error"]
    return jsonify(out)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    url = f"http://127.0.0.1:{port}"
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"Portfolio-Analyse läuft auf {url}")
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
