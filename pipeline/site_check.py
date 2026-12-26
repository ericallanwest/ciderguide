"""Check that each producer's website still exists.

    python -m pipeline.site_check             # every Active producer
    python -m pipeline.site_check --limit 50

A site is only reported as dead after failing twice, at least 20 hours apart,
so run it again the next day. A site that refuses automated visitors is
counted as "could not verify", never as dead.
"""

import argparse
import gzip
import html
import http.client
import json
import re
import socket
import ssl
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from pipeline import review
from pipeline.names import distinct, words
from pipeline.review import finding

AGENT = "Mozilla/5.0 (compatible; LinkCheck/1.0)"
TIMEOUT = 15
MAX_BYTES = 600_000
WORKERS = 40
RECHECK_HOURS = 20

OK, REDIRECT, DEAD, GONE, PARKED, CERT, SERVER, SILENT, UNVERIFIED, UNRELATED = (
    "working", "redirected", "dead", "page gone", "parked", "certificate problem",
    "server error", "no answer", "could not verify", "unrelated content")
# Sites that open in a browser have answered this checker with 502 and 520, and
# 503 only means busy, so none of these show that a site is gone.
MAYBE_REFUSED = {502, 503, 520}
FAILING = {DEAD, GONE, SERVER, SILENT}

PARKING_HOSTS = ("hugedomains.com", "sedo.com", "sedoparking.com", "dan.com", "afternic.com",
                 "parkingcrew.net", "bodis.com", "above.com", "domainmarket.com", "expireddomains.com")
PARKED_TEXT = re.compile(
    r"(this |the )?domain( name)?( [\w.-]+)? (is|may be|might be) (for sale|parked|available for purchase)"
    r"|buy this domain|domain (has )?expired|this domain (was|is) (recently )?registered"
    r"|parked free|domain parking|account (has been )?suspended|this site is no longer available"
    r"|inquire about this domain|cette? domaine est (à|a) vendre|diese domain steht zum verkauf"
    r"|este dominio est[aá] (a la|en) venta", re.I)
BOT_WALL = re.compile(
    r"just a moment\.\.\.|attention required! \| cloudflare|checking your browser|verify you are (a )?human"
    r"|enable javascript and cookies to continue|_incapsula_|px-captcha|sgcaptcha|ddos-guard", re.I)
# Matched against accent-free, lower-case text.
CIDER = re.compile(
    r"cider|cyder|cidre|\bsid(ra|ro|er|re|ras|reria)\b|sidreria|sagardo|apfelwein|apfelmost|appelwoi|\bmost|\bviez\b"
    r"|siider|jabolc|jablec|jabuk|\bcydr|\bperry\b|\bpoire|\bapples?\b|\bapfel|\bpommes?\b|\bmanzana|\bsagar"
    r"|\bomena|\bapple[nr]?\b|\baeble|\beple|\bmel[ae]\b|orchard|obst|verger|winery|brewery|meadery|distillery"
    r"|vineyard|weingut|brewing|シードル|サイダー|りんご|林檎|リンゴ|苹果|蘋果|사이다|시드르|사과|сидр|яблок|яблуч")
# What expired domains are most often taken over for.
TAKEN_OVER = re.compile(
    r"casino|\bslots?\b|\bslot ?gacor|\btogel|\btoto\b|\blotto|\bjudi\b|\bbet(ting)?\b|sportsbook|\bpoker\b"
    r"|baccarat|bong da|ca cuoc|nha cai|\bescorts?\b|viagra|\bporn", re.I)
SALE_URL = re.compile(r"domain(?!e)[-/\w]*(auction|sale|name)|/(forsale|for-sale|domain-?auctions?)\b|expireddomain", re.I)
SOCIAL = ("facebook.com", "instagram.com", "linktr.ee", "twitter.com", "x.com")
TWO_PART = {"co", "com", "org", "net", "ac", "gov", "or", "ne"}


def site(host):
    """The registrable domain, near enough: example.co.uk, example.com."""
    parts = host.lower().rstrip(".").split(".")
    keep = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in TWO_PART else 2
    return ".".join(parts[-keep:])


def visible(page):
    page = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", page))).strip()


def described(page):
    """The page's description, for sites whose visible text is thin."""
    tags = re.findall(r"(?is)<meta\b[^>]*(?:description|og:title|og:site_name|keywords)[^>]*>", page)
    return html.unescape(" ".join(" ".join(re.findall(r"""(?is)content=["'](.*?)["']""", t)) for t in tags))


def fold(text):
    """Lower case without accents, so that Cid\u00e9rka matches cider."""
    text = unicodedata.normalize("NFKD", text.replace("\u00e6", "ae").replace("\u00c6", "ae")).casefold()
    return unicodedata.normalize("NFC", "".join(c for c in text if not "\u0300" <= c <= "\u036f"))


def fetch(url, context=None):
    """(status, final URL, page text). Raises on network failure."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname.encode("idna").decode() if parts.hostname else ""
    netloc = host + (f":{parts.port}" if parts.port else "")
    safe = urllib.parse.urlunsplit((
        parts.scheme, netloc, urllib.parse.quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._"),
        urllib.parse.quote(parts.query, safe="=&%/:?@!$'()*+,;~-._"), ""))
    req = urllib.request.Request(safe, headers={
        "User-Agent": AGENT, "Accept": "text/html,*/*;q=0.8", "Accept-Language": "en,*;q=0.5",
        "Accept-Encoding": "gzip, deflate"})
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context or ssl.create_default_context()),
        urllib.request.HTTPCookieProcessor())
    try:
        resp = opener.open(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as err:
        resp = err
    with resp:
        body = resp.read(MAX_BYTES)
        coding = (resp.headers.get("Content-Encoding") or "").lower()
        try:
            if coding == "gzip":
                body = zlib.decompressobj(31).decompress(body)
            elif coding == "deflate":
                body = zlib.decompressobj().decompress(body)
        except (zlib.error, gzip.BadGzipFile):
            pass
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            page = body.decode(charset, "replace")
        except LookupError:
            page = body.decode("utf-8", "replace")
        return resp.status, resp.geturl(), page


def reason(err):
    """Unwrap urllib's error to what actually went wrong."""
    return err.reason if isinstance(err, urllib.error.URLError) and isinstance(err.reason, Exception) else err


def classify(row, get=fetch):
    """(result, detail, final URL)"""
    url = row["Website"]
    try:
        status, final, page = get(url)
    except Exception as err:
        cause = reason(err)
        if isinstance(cause, ssl.SSLCertVerificationError):
            # Browsers fetch a missing intermediate certificate themselves.
            if cause.verify_code in (20, 21):
                return UNVERIFIED, "certificate chain incomplete", url
            return CERT, cause.verify_message or "certificate not valid", url
        # Large, live sites hang up on automated visitors at this stage, so a
        # dropped connection says nothing about whether the site exists.
        if isinstance(cause, (ssl.SSLError, ConnectionResetError, http.client.RemoteDisconnected,
                              http.client.IncompleteRead)):
            return UNVERIFIED, f"dropped the connection ({type(cause).__name__})", url
        if isinstance(cause, socket.gaierror):
            return DEAD, "the domain does not exist or has no address", url
        if isinstance(cause, (TimeoutError, socket.timeout)):
            return SILENT, f"no reply within {TIMEOUT} seconds", url
        if isinstance(cause, (OSError, http.client.HTTPException)):
            return SILENT, f"connection failed ({type(cause).__name__})", url
        return UNVERIFIED, f"{type(cause).__name__}: {str(cause)[:80]}", url

    old, new = site(urllib.parse.urlsplit(url).hostname or ""), site(urllib.parse.urlsplit(final).hostname or "")
    text = visible(page)
    if new in PARKING_HOSTS or (old != new and SALE_URL.search(final)) or (len(text) < 5000 and PARKED_TEXT.search(text)):
        return PARKED, "the domain is parked, expired or for sale", final
    if BOT_WALL.search(page[:20000]) or status in (401, 403, 405, 406, 429, 999):
        return UNVERIFIED, f"refused an automated visit ({status})", final
    if status in (404, 410):
        return GONE, f"page not found ({status})", final
    if status in MAYBE_REFUSED:
        return UNVERIFIED, f"server error ({status}), possibly refusing automated visits", final
    if status >= 500:
        return SERVER, f"server error ({status})", final
    if status >= 400:
        return UNVERIFIED, f"unexpected reply ({status})", final
    # A nearly empty page is usually drawn by scripts, so it proves nothing.
    words_seen = fold(text + " " + described(page))
    if old != new and TAKEN_OVER.search(words_seen + " " + fold(new)):
        return UNRELATED, f"taken over: now leads to {new}", final
    related = CIDER.search(words_seen) or names_it(row, words_seen)
    if len(text) > 300 and not related:
        lead = f"now leads to {new}, which" if old != new else "the page"
        return UNRELATED, f"{lead} mentions neither the producer nor cider", final
    if old != new:
        return REDIRECT, f"now leads to {new}" + ("" if related else " (could not read the page)"), final
    return OK, "", final


def names_it(row, text):
    squashed = "".join(words(text))
    return any(all(w in squashed for w in distinct(n))
               for n in [row["Name"], *row["Alternate_Name"].split(",")] if n.strip())


def check_all(rows, get=fetch, workers=WORKERS):
    """Check each distinct URL once, one request at a time per site."""
    by_url, locks, guard = {}, {}, threading.Lock()
    for row in rows:
        by_url.setdefault(row["Website"], []).append(row)

    def one(item):
        url, group = item
        host = site(urllib.parse.urlsplit(url).hostname or "")
        with guard:
            lock = locks.setdefault(host, threading.Lock())
        with lock:
            result = classify(group[0], get)
            if result[0] in (SILENT, SERVER) or "server error" in result[1]:  # one quick retry for a blip
                time.sleep(2)
                result = classify(group[0], get)
        return {row["ID"]: result for row in group}

    out = {}
    with ThreadPoolExecutor(workers) as pool:
        for n, part in enumerate(pool.map(one, by_url.items()), 1):
            out.update(part)
            if n % 500 == 0:
                print(f"  {n:,} of {len(by_url):,} sites", flush=True)
    return out


# ── Memory between runs ──

def history_path():
    return review.WORK / "site_history.json"


def load_history():
    path = history_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def remember(history, rows, results, now=None):
    """Track how long each URL has been failing."""
    now = time.time() if now is None else now
    for row in rows:
        result = results[row["ID"]][0]
        past = history.get(row["ID"], {})
        if result in FAILING:
            same = past.get("url") == row["Website"] and "since" in past
            history[row["ID"]] = {"url": row["Website"], "since": past["since"] if same else now, "last": now}
        elif result != UNVERIFIED:
            history.pop(row["ID"], None)
    return history


def is_confirmed(entry):
    return entry["last"] - entry["since"] >= RECHECK_HOURS * 3600


def confirmed_dead():
    return {i for i, entry in load_history().items() if is_confirmed(entry)}


def judge(row, result, history):
    kind, detail, final = result
    url, today = row["Website"], review.stamp()
    if kind in FAILING:
        if not (row["ID"] in history and is_confirmed(history[row["ID"]])):
            return []
        root = urllib.parse.urljoin(url, "/")
        if kind == GONE and root.rstrip("/") != url.rstrip("/"):
            return [finding(row, "Website page gone", f"{detail}, but the site may still be up. Check the home page",
                            field="Website", proposed=root, evidence=url)]
        return [finding(row, "Website down", f"Failed twice, a day or more apart: {detail}", field="Website",
                        key="down:" + url, note=f"Website down ({today}).", evidence=url)]
    if kind == PARKED:
        return [finding(row, "Website parked", detail, field="Website", key="parked:" + url,
                        note=f"Domain parked or for sale ({today}).", evidence=url)]
    if kind == REDIRECT:
        # Only offer the new address when its page is recognisably theirs.
        if "could not read" in detail or site(urllib.parse.urlsplit(final).hostname or "") in SOCIAL:
            return [finding(row, "Website redirects", detail, key=final, evidence=final)]
        return [finding(row, "Website redirects", detail, field="Website",
                        proposed=final.split("?")[0].replace(":443/", "/"), evidence=final)]
    if kind == UNRELATED and "leads to" in detail:
        return [finding(row, "Website taken over", detail, field="Website", key="taken:" + url,
                        note=f"Website domain now used by someone else ({today}).", evidence=url)]
    if kind == UNRELATED:
        return [finding(row, "Website unrelated", detail, key="unrelated:" + url, evidence=url)]
    if kind == CERT:
        return [finding(row, "Website certificate", f"Browsers will warn visitors: {detail}",
                        key="cert:" + url, evidence=url)]
    return []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="first N websites only")
    ap.add_argument("--ids", help="comma-separated producer IDs")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    review.purge_old()
    try:
        socket.getaddrinfo("example.com", 443)
    except OSError:
        raise SystemExit("No internet connection, so every site would look dead. Stopping.")

    rows = [r for r in review.producers() if r["Status"] == "Active" and re.match(r"https?://", r["Website"])]
    if args.ids:
        wanted = set(args.ids.split(","))
        rows = [r for r in rows if r["ID"] in wanted]
    rows = rows[:args.limit]
    print(f"Checking {len(rows):,} websites.")
    results = check_all(rows)

    history = remember(load_history(), rows, results)
    review.WORK.mkdir(exist_ok=True)
    history_path().write_text(json.dumps(history, indent=1), encoding="utf-8")
    (review.WORK / f"sites_{review.stamp()}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    for kind, n in Counter(r[0] for r in results.values()).most_common():
        print(f"  {kind}: {n:,}")
    waiting = sum(results[r["ID"]][0] in FAILING and not is_confirmed(history[r["ID"]]) for r in rows)
    if waiting:
        print(f"{waiting:,} failing sites need a second check, {RECHECK_HOURS} hours or more from now.")
    found = [f for r in rows for f in judge(r, results[r["ID"]], history)]
    print(f"{len(found):,} findings: {review.write_review('sites', found)}")


if __name__ == "__main__":
    main()
