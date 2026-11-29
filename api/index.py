"""Vercel-Einstiegspunkt: lädt die Flask-App aus app.py im Projektverzeichnis.

vercel.json leitet alle Anfragen hierher; Flask sieht dabei den ursprünglichen Pfad.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import app  # noqa: E402,F401
