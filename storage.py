"""Serverseitiger Speicher für die zuletzt hochgeladene CSV und ihr Ergebnis.

- Auf Vercel: Upstash Redis über die REST-API (Vercel Marketplace). Erkannt an den Umgebungsvariablen
  KV_REST_API_URL/KV_REST_API_TOKEN oder UPSTASH_REDIS_REST_URL/UPSTASH_REDIS_REST_TOKEN.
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
    url = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
    token = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return RedisStore(url, token)
    if os.environ.get("VERCEL"):
        return None  # kein dauerhaftes Dateisystem
    return FileStore(Path(os.environ.get("SC_DATA_DIR") or DATA_DIR))
