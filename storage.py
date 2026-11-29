"""Serverseitiger Speicher für die zuletzt hochgeladene CSV und ihr Ergebnis.

- MongoDB (z. B. MongoDB Atlas Free Tier): Umgebungsvariable MONGODB_URI (Verbindungs-String),
  optional MONGODB_DB (Datenbankname, sonst der aus dem URI bzw. "sc_analyse"). Wird bevorzugt.
- Upstash Redis über die REST-API (Vercel Marketplace): KV_REST_API_URL/KV_REST_API_TOKEN oder
  UPSTASH_REDIS_REST_URL/UPSTASH_REDIS_REST_TOKEN.
- Lokal (ohne Redis): Datei data/saved.json.gz im Projektordner (nicht im Git).
- Auf Vercel ohne Redis: kein Speicher (Dateisystem ist dort nicht dauerhaft).

Gespeichert wird ein Datensatz {csv: [{name, text}], meta: {...}, result: {...}}, gzip-komprimiert.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import urllib.request
from pathlib import Path

KEY = "sc-analyse:saved:v1"
DATA_DIR = Path(__file__).resolve().parent / "data"


def _pack(obj) -> bytes:
    return gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)


def _unpack(raw: bytes):
    return json.loads(gzip.decompress(raw).decode("utf-8"))


class RedisStore:
    kind = "redis"

    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.token = token

    def _cmd(self, *args):
        req = urllib.request.Request(
            self.url, data=json.dumps(list(args)).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as res:
            body = json.loads(res.read().decode("utf-8"))
        if "error" in body:
            raise RuntimeError(f"Redis: {body['error']}")
        return body.get("result")

    def load(self):
        val = self._cmd("GET", KEY)
        return _unpack(base64.b64decode(val)) if val else None

    def save(self, record: dict) -> None:
        self._cmd("SET", KEY, base64.b64encode(_pack(record)).decode("ascii"))

    def clear(self) -> None:
        self._cmd("DEL", KEY)


class MongoStore:
    """MongoDB (z. B. Atlas Free Tier): ein Dokument mit der gzip-komprimierten Speicherung."""

    kind = "mongodb"

    def __init__(self, uri: str, db_name: str = "sc_analyse"):
        self.uri, self.db_name = uri, db_name
        self._col = None

    @property
    def col(self):
        """Verbindung erst beim ersten Zugriff aufbauen (mongodb+srv:// löst schon dabei DNS auf; ein Fehler
        darf nicht den App-Start verhindern). In warmen Instanzen wird der Client wiederverwendet."""
        if self._col is None:
            from pymongo import MongoClient  # nur nötig, wenn MongoDB genutzt wird

            client = MongoClient(self.uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000, appname="sc-analyse")
            self._col = client.get_default_database(default=self.db_name)["saved"]
        return self._col

    def load(self):
        doc = self.col.find_one({"_id": KEY})
        return _unpack(bytes(doc["data"])) if doc else None

    def save(self, record: dict) -> None:
        from bson.binary import Binary
        from datetime import datetime, timezone

        self.col.replace_one(
            {"_id": KEY},
            {"_id": KEY, "data": Binary(_pack(record)), "updatedAt": datetime.now(timezone.utc)},
            upsert=True,
        )

    def clear(self) -> None:
        self.col.delete_one({"_id": KEY})


class FileStore:
    kind = "file"

    def __init__(self, folder: Path):
        self.path = folder / "saved.json.gz"

    def load(self):
        try:
            return _unpack(self.path.read_bytes())
        except (OSError, ValueError):
            return None

    def save(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(_pack(record))
        tmp.replace(self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def get_store():
    mongo_uri = os.environ.get("MONGODB_URI") or os.environ.get("MONGODB_URL") or os.environ.get("MONGO_URL")
    if mongo_uri:
        return MongoStore(mongo_uri, os.environ.get("MONGODB_DB") or "sc_analyse")
    url = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
    token = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return RedisStore(url, token)
    if os.environ.get("VERCEL"):
        return None  # kein dauerhaftes Dateisystem
    return FileStore(Path(os.environ.get("SC_DATA_DIR") or DATA_DIR))
