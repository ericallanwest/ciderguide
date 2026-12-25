"""Findings from the checks, written as rows for the Sheet's Review tab."""

import csv
import hashlib
import os
import time
from datetime import date
from pathlib import Path

from pipeline.cut import DATA, parse

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
KEEP_DAYS = 30  # Google Places text may not be kept longer than this

REVIEW_COLUMNS = [
    "ID", "Name", "Check", "Finding", "Field", "Current", "Proposed",
    "Note_To_Add", "Evidence", "Decision", "Fingerprint",
]


def finding(row, check, text, *, key="", field="", proposed="", note="", evidence=""):
    """One Review row. `key` is whatever makes this finding the same finding
    next time, so that a rejected one is not raised again."""
    mark = hashlib.sha256("|".join([row["ID"], check, field, key or proposed]).encode()).hexdigest()
    return {
        "ID": row["ID"], "Name": row["Name"], "Check": check, "Finding": text,
        "Field": field, "Current": row[field] if field else "", "Proposed": proposed,
        "Note_To_Add": note, "Evidence": evidence, "Decision": "", "Fingerprint": mark[:16],
    }


def write_review(name, findings):
    WORK.mkdir(exist_ok=True)
    path = WORK / f"review_{name}_{stamp()}.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(sorted(findings, key=lambda r: (r["Check"], int(r["ID"]))))
    return path


def stamp():
    return date.today().strftime("%Y%m%d")


def purge_old():
    """Delete working files past the 30 days Google allows."""
    for path in WORK.glob("*_2*.*"):
        if time.time() - path.stat().st_mtime > KEEP_DAYS * 86400:
            path.unlink()


def producers(path=None):
    return parse((path or DATA / "producers.csv").read_text(encoding="utf-8"))[1]


def env(name):
    """A setting from the environment or the gitignored .env file."""
    if os.environ.get(name):
        return os.environ[name].strip()
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip()
    raise SystemExit(f"{name} is not set. Add it to {path}.")
