"""Cut a release of the World Cider Map from the Google Sheet.

Reads the published Release tab, refuses to continue if the data looks wrong,
then writes data/producers.csv (every status) and data/producers.geojson
(Active only, for the map). Standard library only.

    python -m pipeline.cut                 # fetch, validate, write
    python -m pipeline.cut --check         # fetch and validate only
    python -m pipeline.cut --source x.csv  # use a local file
"""

import argparse
import csv
import io
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

from pipeline.common import (
    COLUMNS, LINK_FIELDS, RELEASE_URL, STATUSES, clean_str, clean_url, to_float,
)
from pipeline.names import best_match

DATA = Path(__file__).resolve().parent.parent / "data"
MAX_DROP = 0.05
SHEET_ERROR = re.compile(r"^#(REF!|N/A|VALUE!|NAME\?|ERROR!|DIV/0!|NUM!|NULL!)")
API_KEY = re.compile(r"AIza[0-9A-Za-z_-]{30,}")
# The lone \u00c3 is an "\u00e0" whose second byte was turned into a space.
GARBLED = re.compile("\u00c3[\u0080-\u00bf]|\u00c3(?= )|\u00e2\u20ac")
LICENSE = (
    "Data licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), "
    "except coordinates marked `google` in `Coord_Source`."
)


def fetch(source):
    if not re.match(r"https?://", source):
        return Path(source).read_text(encoding="utf-8-sig")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(source, timeout=60) as resp:
                return resp.read().decode("utf-8-sig")
        except OSError:
            if attempt == 3:
                raise
            time.sleep(5 * 2**attempt)


def parse(text):
    reader = csv.DictReader(io.StringIO(text, newline=""))
    rows = [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]
    return reader.fieldnames or [], rows


def validate(header, rows, previous=None):
    """Return (errors, warnings). Any error stops the release."""
    errors, warnings = [], []
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        return [f"Missing columns: {', '.join(missing)}"], []
    if not rows:
        return ["No rows"], []

    ids = Counter(r["ID"] for r in rows)
    for i, n in ids.items():
        if not i.isdigit():
            errors.append(f"ID {i!r} is not a whole number")
        elif n > 1:
            errors.append(f"ID {i} appears {n} times")

    was = {r["ID"]: r for r in previous or []}
    status = {r["ID"]: r["Status"] for r in rows}
    for i in was:
        if i not in ids:
            errors.append(f"ID {i} {was[i]['Name']} is gone. IDs are permanent: "
                          "keep the row and set Status to Inactive or Duplicate")

    for r in rows:
        who = f"{r['ID']} {r['Name']}"
        if not r["Name"]:
            errors.append(f"{who}: no name")
        if r["Status"] not in STATUSES:
            errors.append(f"{who}: unknown status {r['Status']!r}")
        for col in COLUMNS:
            value = r[col]
            if SHEET_ERROR.match(value):
                errors.append(f"{who}: {col} holds a Sheet error, {value}")
            if API_KEY.search(value):
                errors.append(f"{who}: {col} contains an API key")
            if GARBLED.search(value):
                warnings.append(f"{who}: garbled accents in {col}")

        # IDs are permanent addresses: cider-competitions has a page for each one.
        old = was.get(r["ID"])
        if old and _is_someone_else(old, r):
            errors.append(f"{who}: this ID belonged to {old['Name']}. Give a new producer a new ID. "
                          f"If it was renamed and moved, put the old name in Alternate_Name")

        parent = r["Affiliation"]
        if r["Status"] == "Duplicate" and not parent:
            warnings.append(f"{who}: Duplicate without the ID of the record kept, in Affiliation")
        elif r["Status"] == "Duplicate" and status.get(parent) == "Duplicate":
            errors.append(f"{who}: duplicates {parent}, which is itself a Duplicate")
        if parent and parent not in ids:
            errors.append(f"{who}: Affiliation {parent} is not a known ID")
        elif parent and parent == r["ID"]:
            warnings.append(f"{who}: Affiliation points to itself")

        lat, lon = to_float(r["Latitude"]), to_float(r["Longitude"])
        if (r["Latitude"] or r["Longitude"]) and (lat is None or lon is None):
            errors.append(f"{who}: unreadable coordinates")
        elif lat is None:
            if r["Status"] == "Active":
                warnings.append(f"{who}: Active but has no coordinates, not mapped")
        elif not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            errors.append(f"{who}: coordinates out of range ({lat}, {lon})")

    if previous:
        for label, now, before in (
            ("rows", len(rows), len(previous)),
            ("Active rows", _active(rows), _active(previous)),
        ):
            if now < before * (1 - MAX_DROP):
                errors.append(f"{label} fell from {before:,} to {now:,}, over {MAX_DROP:.0%}")
    return errors, warnings


def _is_someone_else(old, new):
    """Whether an ID now describes a different business: other name, other place."""
    return (old["Town_City"] != new["Town_City"]
            and best_match(new, old["Name"]) < 0.5 and best_match(old, new["Name"]) < 0.5)


def _active(rows):
    return sum(r["Status"] == "Active" for r in rows)


def to_geojson(rows):
    features = []
    for r in rows:
        lat, lon = to_float(r["Latitude"]), to_float(r["Longitude"])
        if r["Status"] != "Active" or lat is None or lon is None:
            continue
        props = {
            "id": int(r["ID"]),
            "name": clean_str(r["Name"]),
            "type": clean_str(r["Type"]),
            "town_city": clean_str(r["Town_City"]),
            "region": clean_str(r["Region"]),
            "country": clean_str(r["Country"]),
            "alternate_name": clean_str(r["Alternate_Name"]),
        }
        if r["Affiliation"] and r["Affiliation"] != r["ID"]:
            props["parent_id"] = int(r["Affiliation"])
        for key, col, domain in LINK_FIELDS:
            props[key] = clean_url(r[col], domain)
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {k: v for k, v in props.items() if v is not None},
        })
    return {"type": "FeatureCollection", "features": features}


def summarise(rows, previous):
    """Markdown release notes."""
    active = _active(rows)
    countries = len({r["Country"] for r in rows if r["Status"] == "Active" and r["Country"]})
    out = [f"**{active:,} active producers in {countries} countries** ({len(rows):,} records in all)."]
    if not previous:
        return "\n".join(out + ["", "First release cut by the pipeline.", "", LICENSE]) + "\n"

    new, old = {r["ID"]: r for r in rows}, {r["ID"]: r for r in previous}
    added = [new[i] for i in new if i not in old]
    removed = [old[i] for i in old if i not in new]
    both = [(old[i], new[i]) for i in new if i in old]
    status = [(o, n) for o, n in both if o["Status"] != n["Status"]]
    edited = [
        n for o, n in both
        if o["Status"] == n["Status"] and any(o.get(c, "") != n[c] for c in COLUMNS)
    ]
    sections = [
        ("Added", [_label(r) for r in added]),
        ("Removed", [_label(r) for r in removed]),
        ("Status changed", [f"{_label(n)}: {o['Status']} to {n['Status']}" for o, n in status]),
        ("Other edits", [_label(r) for r in edited]),
    ]
    for title, items in sections:
        if items:
            out += ["", f"### {title} ({len(items):,})", ""]
            out += [f"- {i}" for i in items[:100]]
            if len(items) > 100:
                out.append(f"- and {len(items) - 100:,} more")
    return "\n".join(out + ["", LICENSE]) + "\n"


def _label(row):
    place = ", ".join(p for p in (row["Town_City"], row["Region"], row["Country"]) if p)
    text = f"{row['Name']} ({place})" if place else row["Name"]
    # Stop names being read as Markdown or as GitHub @mentions.
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", text).replace("@", "@\u200b")


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", default=RELEASE_URL, help="URL or CSV file")
    ap.add_argument("--data", type=Path, default=DATA, help="output folder")
    ap.add_argument("--check", action="store_true", help="validate only, write nothing")
    ap.add_argument("--summary", type=Path, help="write release notes here")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    header, rows = parse(fetch(args.source))
    csv_path, geo_path = args.data / "producers.csv", args.data / "producers.geojson"
    previous = parse(csv_path.read_text(encoding="utf-8"))[1] if csv_path.exists() else None

    errors, warnings = validate(header, rows, previous)
    for w in warnings:
        print(f"warning: {w}")
    if errors:
        for e in errors[:50]:
            print(f"error: {e}", file=sys.stderr)
        print(f"{len(errors)} error(s). Nothing was written.", file=sys.stderr)
        return 1

    rows = [{c: r[c] for c in COLUMNS} for r in sorted(rows, key=lambda r: int(r["ID"]))]
    changed = rows != previous
    geojson = to_geojson(rows)
    print(f"{len(rows):,} records, {len(geojson['features']):,} mapped, "
          f"{len(warnings)} warning(s), changed: {changed}")

    if args.summary:
        args.summary.write_text(summarise(rows, previous), encoding="utf-8")
    if not args.check:
        args.data.mkdir(exist_ok=True)
        write_csv(csv_path, rows)
        geo_path.write_text(
            json.dumps(geojson, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8", newline="\n",
        )
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"changed={str(changed).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
