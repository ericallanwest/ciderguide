"""Compare producers with Google Places and list what may have changed.

    python -m pipeline.places_check                  # show the plan and cost
    python -m pipeline.places_check --run            # do it
    python -m pipeline.places_check --run --limit 20
    python -m pipeline.places_check --websites --run # Google's website links,
                                                     # dead or missing sites only

Google bills by the most expensive field requested, so the field lists below
are the cost control. Opening hours, ratings, reviews and phone numbers cost
more and are left out on purpose. Do not add fields without approval.
"""

import argparse
import json
import math
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pipeline import review
from pipeline.common import to_float
from pipeline.names import best_match
from pipeline.review import finding

API = "https://places.googleapis.com/v1/"
FIELDS = {
    # tier: (field mask, monthly cap). Google's free limits are 5,000 Pro and
    # 1,000 Enterprise calls a month, shared by everything on the billing
    # account. The caps sit just below.
    "search": ("places.id", None),  # IDs only: free, unlimited
    "pro": ("id,displayName,formattedAddress,location,businessStatus,"
            "movedPlace,movedPlaceId,googleMapsUri", 4900),
    "enterprise": ("id,websiteUri", 950),
}
PER_SECOND = 8
FAR_METRES = 250
SAME_NAME = 0.6
MATCH_KM = 25


class LimitReached(Exception):
    pass


class Usage:
    """Counts calls per billing month (Pacific time) and refuses to pass a cap."""

    def __init__(self, path=None):
        self.path = path or review.WORK / "usage.json"
        self.lock = threading.Lock()
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {}

    @staticmethod
    def month():
        return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m")

    def used(self, tier):
        return self.data.get(self.month(), {}).get(tier, 0)

    def left(self, tier):
        cap = FIELDS[tier][1]
        return math.inf if cap is None else max(0, cap - self.used(tier))

    def spend(self, tier):
        with self.lock:
            if self.left(tier) < 1:
                raise LimitReached(tier)
            month = self.data.setdefault(self.month(), {})
            month[tier] = month.get(tier, 0) + 1
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=1))


class Places:
    def __init__(self, key, usage, opener=urllib.request.urlopen):
        self.key, self.usage, self.opener = key, usage, opener
        self.lock, self.next_at = threading.Lock(), 0.0

    def _call(self, tier, url, body=None):
        """Parsed reply, or None when Google no longer knows the place."""
        for attempt in range(4):
            with self.lock:
                wait = self.next_at - time.monotonic()
                self.next_at = max(self.next_at, time.monotonic()) + 1 / PER_SECOND
            if wait > 0:
                time.sleep(wait)
            self.usage.spend(tier)
            req = urllib.request.Request(
                API + url, data=json.dumps(body).encode() if body else None,
                headers={"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": FIELDS[tier][0],
                         "Content-Type": "application/json"})
            try:
                with self.opener(req, timeout=30) as resp:
                    return json.load(resp)
            except urllib.error.HTTPError as err:
                detail = err.read().decode("utf-8", "replace")
                if err.code == 404 or (err.code == 400 and "Place ID" in detail):
                    return None
                if err.code not in (429, 500, 502, 503) or attempt == 3:
                    raise RuntimeError(f"Google replied {err.code}: {detail[:300]}") from None
            except OSError:
                if attempt == 3:
                    raise
            time.sleep(2 ** attempt)

    def details(self, place_id):
        return self._call("pro", f"places/{place_id}")

    def website(self, place_id):
        reply = self._call("enterprise", f"places/{place_id}")
        return (reply or {}).get("websiteUri")

    def search(self, row):
        where = ", ".join(p for p in (row["Name"], row["Town_City"], row["Region"], row["Country"]) if p)
        body = {"textQuery": where, "pageSize": 1}
        lat, lon = own_point(row)
        if lat is not None:
            body["locationBias"] = {"circle": {
                "center": {"latitude": lat, "longitude": lon}, "radius": 20000.0}}
        found = (self._call("search", "places:searchText", body) or {}).get("places")
        return found[0]["id"] if found else None


def own_point(row):
    return to_float(row["Latitude"]), to_float(row["Longitude"])


def metres(row, place):
    lat, lon = own_point(row)
    spot = place.get("location")
    if lat is None or not spot:
        return None
    a, b = math.radians(lat), math.radians(spot["latitude"])
    dlon = math.radians(spot["longitude"] - lon)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dlon / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1, math.sqrt(h)))


def distance_text(m):
    return f"{m / 1000:,.1f} km" if m >= 1000 else f"{m:,.0f} m"


def maps_link(place):
    """Google's link without its tracking suffix."""
    found = re.match(r"https://maps\.google\.com/\?cid=\d+", place.get("googleMapsUri", ""))
    return found[0] if found else place.get("googleMapsUri", "")


def same_script(a, b):
    """False when only one of the names uses Latin letters: a translation, not
    a new name."""
    latin = [bool(re.search(r"[A-Za-z]{2}", n)) for n in (a, b)]
    return latin[0] == latin[1]


def look_up(api, row):
    """Everything needed to judge one row. Raises LimitReached at a cap."""
    out = {"id": row["ID"], "place": None, "candidate": None, "obsolete": False}
    if row["Google_Place_ID"]:
        out["place"] = api.details(row["Google_Place_ID"])
        out["obsolete"] = out["place"] is None
    if out["place"] is None:
        new_id = api.search(row)
        if new_id and new_id != row["Google_Place_ID"]:
            out["candidate"] = api.details(new_id)
    return out


def judge(row, result, before=None, owners=None):
    """Turn one lookup into findings. `before` is what Google said last time
    (Places_* columns), so that long-standing differences can be told apart.
    `owners` maps each saved place ID to the producer that has it."""
    before = before or {}
    today = review.stamp()
    place, found = result["place"], []

    if place is None:
        lost = "Google no longer recognises the saved place ID. " if result["obsolete"] else "No place ID saved. "
        new = result["candidate"]
        far = metres(row, new) if new else None
        name = new.get("displayName", {}).get("text", "") if new else ""
        if new and best_match(row, name) >= SAME_NAME and (far is None or far <= MATCH_KM * 1000):
            text = f"{lost}Likely match: {name}, {new.get('formattedAddress', '')}"
            if far is not None:
                text += f", {distance_text(far)} from our point"
            state = new.get("businessStatus", "")
            if state.startswith("CLOSED"):
                text += f". Google lists it as {state.replace('_', ' ').lower()}"
            owner = (owners or {}).get(new["id"])
            if owner and owner["ID"] != row["ID"]:
                text += f". Possible duplicate: {owner['Name']} (ID {owner['ID']}) already has this place"
            found.append(finding(row, "Place ID", text, field="Google_Place_ID",
                                 proposed=new["id"], evidence=maps_link(new)))
        elif result["obsolete"]:
            found.append(finding(row, "Place ID", lost + "No convincing replacement found.",
                                 key="obsolete:" + row["Google_Place_ID"], evidence=row["Google"]))
        return found

    link, state = maps_link(place), place.get("businessStatus", "")
    if state == "CLOSED_PERMANENTLY" and row["Status"] == "Active":
        found.append(finding(row, "Closed", "Google lists it as permanently closed", field="Status",
                             proposed="Inactive", note=f"Permanently closed per Google ({today}).", evidence=link))
    elif state == "CLOSED_TEMPORARILY" and row["Status"] == "Active":
        text = "Google lists it as temporarily closed"
        if before.get("Places_Status") == state:
            text += ", as it did at the last check. It may have closed for good"
        found.append(finding(row, "Temporarily closed", text,
                             key=state, note=f"Temporarily closed per Google ({today}).", evidence=link))
    elif state == "OPERATIONAL" and row["Status"] == "Inactive":
        found.append(finding(row, "Reopened", "Inactive here, but Google lists it as open",
                             key=state, field="Status", proposed="Active", evidence=link))

    if row["Status"] != "Active":
        return found
    if place.get("movedPlaceId"):
        found.append(finding(row, "Moved", "Google says the business moved to a new listing",
                             field="Google_Place_ID", proposed=place["movedPlaceId"],
                             evidence="https://www.google.com/maps/place/?q=place_id:" + place["movedPlaceId"]))

    name = place.get("displayName", {}).get("text", "")
    if (name and name != before.get("Places_Name") and same_script(row["Name"], name)
            and best_match(row, name) < SAME_NAME):
        found.append(finding(row, "Name", f"Google calls it: {name}", key=name, evidence=link))

    far = metres(row, place)
    # Rows marked google already use Google's point and await review.
    if far is not None and far > FAR_METRES and row["Coord_Source"] != "google":
        spot, address = place["location"], place.get("formattedAddress", "")
        text = f"Google's point is {distance_text(far)} from ours. Address: {address}"
        if before.get("Places_Address"):
            text += " (same address as the last check)" if before["Places_Address"] == address \
                else f" (was: {before['Places_Address']})"
        found.append(finding(
            row, "Location", text,
            key=f"{spot['latitude']:.3f},{spot['longitude']:.3f}", evidence=link))
    return found


def judge_website(row, url):
    """Google often gives a social page as the website. That belongs in its own
    column, and only when the column is empty."""
    if not url or url.rstrip("/") == row["Website"].rstrip("/"):
        return []
    for field, host in (("Facebook", "facebook.com"), ("Instagram", "instagram.com")):
        if host in url.lower():
            if row[field]:
                return []
            return [finding(row, "Website", f"Google lists this {field} page as the website",
                            field=field, proposed=url.split("?")[0] if field == "Instagram" else url, evidence=url)]
    text = "Our link is dead. Google lists this one" if row["Website"] else "No website saved. Google lists this one"
    return [finding(row, "Website", text, field="Website", proposed=url, evidence=url)]


def in_parallel(rows, work, label):
    """Run work(row) over rows. Stops cleanly when a monthly cap is reached."""
    done, stop = [], threading.Event()

    def one(row):
        if stop.is_set():
            return None
        try:
            return row, work(row)
        except LimitReached as limit:
            if not stop.is_set():
                print(f"Monthly {limit} cap reached, stopping.", file=sys.stderr)
            stop.set()
        except Exception:
            stop.set()
            raise

    with ThreadPoolExecutor(8) as pool:
        for n, result in enumerate(pool.map(one, rows), 1):
            if result:
                done.append(result)
            if n % 500 == 0:
                print(f"  {n:,} of {len(rows):,} {label}", flush=True)
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", action="store_true", help="make the calls; without it only the plan is shown")
    ap.add_argument("--websites", action="store_true", help="look up Google's website link for dead or missing sites")
    ap.add_argument("--include-inactive", action="store_true", help="also look for reopened producers")
    ap.add_argument("--baseline", type=Path, help="CSV export of Staging, to compare with Google's last answers")
    ap.add_argument("--limit", type=int, help="first N producers only")
    ap.add_argument("--ids", help="comma-separated producer IDs")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    review.purge_old()

    rows = [r for r in review.producers()
            if r["Status"] == "Active" or (args.include_inactive and r["Status"] == "Inactive")]
    if args.ids:
        wanted = set(args.ids.split(","))
        rows = [r for r in rows if r["ID"] in wanted]
    usage = Usage()

    if args.websites:
        from pipeline.site_check import confirmed_dead
        dead = confirmed_dead()
        rows = [r for r in rows if r["Google_Place_ID"] and (not r["Website"] or r["ID"] in dead)][:args.limit]
        print(f"{len(rows):,} website lookups. {usage.left('enterprise'):,} left this month before the cap.")
        if not args.run:
            return print("Nothing sent. Add --run to go ahead.")
        api = Places(review.env("GOOGLE_PLACES_API_KEY"), usage)
        found = []
        for row, url in in_parallel(rows, lambda r: api.website(r["Google_Place_ID"]), "looked up"):
            found += judge_website(row, url)
        print(f"{len(found):,} findings: {review.write_review('websites', found)}")
        return

    rows = rows[:args.limit]
    without = sum(not r["Google_Place_ID"] for r in rows)
    print(f"{len(rows):,} producers, {without:,} without a place ID.")
    print(f"Up to {len(rows):,} Pro calls plus one for each obsolete ID. "
          f"{usage.left('pro'):,} left this month before the cap. Cost within the cap: $0.")
    if not args.run:
        return print("Nothing sent. Add --run to go ahead.")

    # Results are kept as they arrive, so an interrupted run picks up where it stopped.
    cache = review.WORK / f"places_{review.stamp()}.jsonl"
    review.WORK.mkdir(exist_ok=True)
    results = {}
    if cache.exists():
        for line in cache.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            results[item["id"]] = item
    api = Places(review.env("GOOGLE_PLACES_API_KEY"), usage)
    lock = threading.Lock()

    def work(row):
        result = look_up(api, row)
        with lock, open(cache, "a", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False) + "\n")
        return result

    for row, result in in_parallel([r for r in rows if r["ID"] not in results], work, "checked"):
        results[row["ID"]] = result

    before = {r["ID"]: r for r in review.producers(args.baseline)} if args.baseline else {}
    owners = {r["Google_Place_ID"]: r for r in review.producers() if r["Google_Place_ID"]}
    found = [f for r in rows if r["ID"] in results
             for f in judge(r, results[r["ID"]], before.get(r["ID"]), owners)]
    print(f"Checked {sum(r['ID'] in results for r in rows):,} of {len(rows):,}. "
          f"Calls this month: {usage.used('pro'):,} Pro, {usage.used('search'):,} search.")
    for check, n in Counter(f["Check"] for f in found).most_common():
        print(f"  {check}: {n:,}")
    print(f"{len(found):,} findings: {review.write_review('places', found)}")


if __name__ == "__main__":
    main()
