"""Web-App: Scalable-Capital-CSV hochladen -> interaktives Performance-Dashboard.

Start:  python app.py   (öffnet http://127.0.0.1:5000)
"""

from __future__ import annotations

import hashlib
import hmac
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
from storage import get_store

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

# ---- Zugang und serverseitiger Speicher
# APP_PASSWORD schützt alle API-Aufrufe. Auf Vercel wird nur mit gesetztem Passwort gespeichert, sonst
# könnte jeder mit dem Link das Depot sehen. Lokal ist beides optional.
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
AUTH_COOKIE = "sc_auth"
STORE = get_store()
SAVE_ENABLED = STORE is not None and (bool(APP_PASSWORD) or not os.environ.get("VERCEL"))
REFRESH_AFTER_S = 3 * 3600


def _storage_hint() -> str:
    if STORE is None:
        return "Kein Speicher verbunden (auf Vercel: Umgebungsvariable MONGODB_URI mit dem Verbindungs-String von MongoDB Atlas setzen)."
    if not SAVE_ENABLED:
        return "Speicher erkannt, aber APP_PASSWORD fehlt. Ohne Passwort wird auf Vercel nichts gespeichert."
    return ""


def _auth_token() -> str:
    return hmac.new(APP_PASSWORD.encode("utf-8"), b"sc-analyse-auth-v1", hashlib.sha256).hexdigest()


def _authed() -> bool:
    return not APP_PASSWORD or hmac.compare_digest(request.cookies.get(AUTH_COOKIE, ""), _auth_token())


@app.before_request
def _guard():
    open_paths = ("/api/session", "/api/login", "/api/logout")
    if request.path.startswith("/api/") and request.path not in open_paths and not _authed():
        return jsonify({"error": "Bitte zuerst anmelden.", "auth": True}), 401
    return None


@app.errorhandler(Exception)
def _api_error(exc):
    """Unerwartete Fehler (z. B. Datenbank nicht erreichbar) als lesbare JSON-Meldung statt HTML-Fehlerseite."""
    from werkzeug.exceptions import HTTPException

    if isinstance(exc, HTTPException):
        return exc
    traceback.print_exc()
    if request.path.startswith("/api/"):
        name = exc.__class__.__name__
        hint = " – Speicher nicht erreichbar (bei MongoDB Atlas: Network Access prüfen)" if "Server" in name or "Configuration" in name else ""
        return jsonify({"error": f"{name}: {exc}{hint}"}), 500
    return "Interner Fehler", 500


def _save(csv_files: list[dict], opts: dict, result: dict, uploaded_at: float | None = None) -> str | None:
    """Speichert CSV und Ergebnis. Liefert eine Fehlermeldung oder None."""
    if not SAVE_ENABLED:
        return None
    now = time.time() * 1000
    meta = {"files": [f["name"] for f in csv_files], "uploadedAt": uploaded_at or now, "analyzedAt": now,
            "opts": opts, "as_of": result.get("as_of")}
    try:
        STORE.save({"csv": csv_files, "meta": meta, "result": result})
        return None
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return f"Speichern fehlgeschlagen: {exc}"


def _analyze_files(csv_files: list[dict], opts: dict) -> dict:
    csv_text = merge_csvs([f["text"] for f in csv_files])
    res = analyzer.analyze(csv_text, with_prices=not opts.get("offline"), rf=float(opts.get("rf", 2)) / 100.0,
                           extra_benchmarks=True)
    res["benchmark_meta"] = {"name": BENCHMARK_NAME, "symbol": BENCHMARK_SYMBOL}
    return res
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


def _run(job: dict, csv_files: list[dict], opts: dict) -> None:
    with _RUN_LOCK:
        job["status"] = "running"
        _TEE.job = job
        try:
            res = _analyze_files(csv_files, opts)
            job["save_error"] = _save(csv_files, opts, res)
            job["saved"] = SAVE_ENABLED and not job["save_error"]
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
    csv_files = []
    for f in files:
        raw = f.read()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                csv_files.append({"name": f.filename or "export.csv", "text": raw.decode(enc)})
                break
            except UnicodeDecodeError:
                continue
    try:
        csv_text = merge_csvs([f["text"] for f in csv_files])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if "isin" not in csv_text.split("\n", 1)[0].lower():
        return jsonify({"error": "Das sieht nicht nach einem Scalable-Capital-Transaktionsexport aus (Spalte 'isin' fehlt)."}), 400
    try:
        rf_pct = float(request.form.get("rf", "2").replace(",", "."))
    except ValueError:
        rf_pct = analyzer.RF_DEFAULT * 100
    opts = {"rf": rf_pct, "offline": request.form.get("offline") in ("1", "true", "on")}

    # Serverless (Vercel): Hintergrund-Threads überleben die Antwort nicht, Folgeanfragen landen evtl. in einer
    # anderen Instanz. Dort deshalb direkt in dieser Anfrage rechnen und das Ergebnis sofort zurückgeben.
    if SYNC_MODE or request.args.get("sync") == "1":
        try:
            res = _analyze_files(csv_files, opts)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({"error": str(exc) or exc.__class__.__name__}), 500
        err = _save(csv_files, opts, res)
        return jsonify({"result": res, "saved": SAVE_ENABLED and not err, "save_error": err})

    # alte Jobs aufräumen
    now = time.time()
    for k in [k for k, j in _JOBS.items() if j.get("finished") and now - j["finished"] > 1800]:
        _JOBS.pop(k, None)

    jid = uuid.uuid4().hex
    job = {"status": "queued", "log": [], "started": now, "files": [f.filename for f in files]}
    _JOBS[jid] = job
    threading.Thread(target=_run, args=(job, csv_files, opts), daemon=True).start()
    return jsonify({"job": jid})


@app.get("/api/job/<jid>")
def job_status(jid: str):
    job = _JOBS.get(jid)
    if not job:
        return jsonify({"error": "Unbekannter Auftrag."}), 404
    out = {"status": job["status"], "log": job["log"][-12:], "elapsed": time.time() - job["started"]}
    if job["status"] == "done":
        out["result"] = job["result"]
        out["saved"], out["save_error"] = job.get("saved"), job.get("save_error")
    elif job["status"] == "error":
        out["error"] = job["error"]
    return jsonify(out)


@app.get("/api/session")
def session_info():
    authed = _authed()
    base = {"auth_required": bool(APP_PASSWORD), "authenticated": authed}
    saved = None
    if authed and SAVE_ENABLED:
        try:
            rec = STORE.load()
            saved = rec.get("meta") if rec else None
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return jsonify({**base, "storage": None, "storage_hint": f"Speicher nicht erreichbar: {exc} (MongoDB Atlas: unter Network Access 0.0.0.0/0 erlauben und Benutzer/Passwort im MONGODB_URI prüfen)", "saved": None})
    return jsonify({**base, "storage": STORE.kind if SAVE_ENABLED else None, "storage_hint": _storage_hint(),
                    "saved": saved})


@app.post("/api/login")
def login():
    if not APP_PASSWORD:
        return jsonify({"ok": True})
    pw = str((request.get_json(silent=True) or {}).get("password", ""))
    if not hmac.compare_digest(pw.encode("utf-8"), APP_PASSWORD.encode("utf-8")):
        time.sleep(1.0)  # Durchprobieren bremsen
        return jsonify({"error": "Falsches Passwort."}), 401
    resp = jsonify({"ok": True})
    resp.set_cookie(AUTH_COOKIE, _auth_token(), max_age=180 * 86400, httponly=True, samesite="Lax",
                    secure=request.is_secure or bool(os.environ.get("VERCEL")))
    return resp


@app.post("/api/logout")
def logout():
    resp = jsonify({"ok": True})
    resp.delete_cookie(AUTH_COOKIE)
    return resp


@app.get("/api/saved")
def saved_get():
    if not SAVE_ENABLED:
        return jsonify({"error": _storage_hint()}), 404
    rec = STORE.load()
    if not rec:
        return jsonify({"error": "Noch keine CSV gespeichert."}), 404
    meta = rec.get("meta") or {}
    stale = time.time() * 1000 - (meta.get("analyzedAt") or 0) > REFRESH_AFTER_S * 1000
    return jsonify({"meta": meta, "result": rec.get("result"), "stale": stale})


@app.post("/api/saved/refresh")
def saved_refresh():
    """Gespeicherte CSV mit aktuellen Kursen neu auswerten und das Ergebnis für alle Geräte speichern."""
    if not SAVE_ENABLED:
        return jsonify({"error": _storage_hint()}), 404
    rec = STORE.load()
    if not rec or not rec.get("csv"):
        return jsonify({"error": "Noch keine CSV gespeichert."}), 404
    meta = rec.get("meta") or {}
    opts = meta.get("opts") or {}
    try:
        res = _analyze_files(rec["csv"], opts)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"error": str(exc) or exc.__class__.__name__}), 500
    err = _save(rec["csv"], opts, res, uploaded_at=meta.get("uploadedAt"))
    new_meta = {**meta, "analyzedAt": time.time() * 1000, "as_of": res.get("as_of")}
    return jsonify({"result": res, "meta": new_meta, "save_error": err})


@app.delete("/api/saved")
def saved_delete():
    if SAVE_ENABLED:
        STORE.clear()
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    url = f"http://127.0.0.1:{port}"
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"Portfolio-Analyse läuft auf {url}")
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
