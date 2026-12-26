"""Check ShopCiders links, and list its producers the map does not have.

    python -m pipeline.shopciders_check

ShopCiders lists every producer it sells on one page. A link is reported as
dead only when its own page is missing and it has left that list. Findings go
to work/review_shopciders_*.csv for the Review tab. Producers with no match go
to work/shopciders_new_*.csv, to look through and add to the Sheet by hand.
"""

import argparse
import csv
import html
import re
import sys
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from pipeline import review
from pipeline.names import best_match, distinct
from pipeline.review import finding
from pipeline.site_check import SOCIAL, fetch, site, visible

HOME = "https://shopciders.com/"
CHECK = "ShopCiders"
WORKERS = 5  # one host, so go gently
MIN_LISTED = 100  # fewer means the page changed, and every link would look dead
STATES = dict(p.split(":") for p in (
    "AL:Alabama,AK:Alaska,AZ:Arizona,AR:Arkansas,CA:California,CO:Colorado,CT:Connecticut,DE:Delaware,"
    "DC:District of Columbia,FL:Florida,GA:Georgia,HI:Hawaii,ID:Idaho,IL:Illinois,IN:Indiana,IA:Iowa,"
    "KS:Kansas,KY:Kentucky,LA:Louisiana,ME:Maine,MD:Maryland,MA:Massachusetts,MI:Michigan,MN:Minnesota,"
    "MS:Mississippi,MO:Missouri,MT:Montana,NE:Nebraska,NV:Nevada,NH:New Hampshire,NJ:New Jersey,"
    "NM:New Mexico,NY:New York,NC:North Carolina,ND:North Dakota,OH:Ohio,OK:Oklahoma,OR:Oregon,"
    "PA:Pennsylvania,RI:Rhode Island,SC:South Carolina,SD:South Dakota,TN:Tennessee,TX:Texas,UT:Utah,"
    "VT:Vermont,VA:Virginia,WA:Washington,WV:West Virginia,WI:Wisconsin,WY:Wyoming").split(","))
LISTED = re.compile(r'<a href="/([^"/?#]+)">([^<]+)</a></div>\s*<div class="[^"]*text-muted">([^<]*)</div>')
UNSURE = "similar name, same state: check it is the same business"
CIDER = re.compile(r"cider|cyder|\bperry\b", re.I)


def slug(url):
    return urllib.parse.urlsplit(url).path.strip("/").casefold()


def listing(page):
    """{slug: producer} from the ShopCiders home page."""
    out = {}
    for path, name, place in LISTED.findall(page):
        town, _, state = html.unescape(place).strip().rpartition(", ")
        out[path.casefold()] = {"url": HOME + path, "name": html.unescape(name).strip(),
                                "town": town, "region": STATES.get(state, state)}
    return out


def get(url, tries=3):
    """(status, page). 0 when it could not be reached."""
    for attempt in range(tries):
        try:
            status, _, page = fetch(url)
        except Exception:  # noqa: BLE001 - any network failure gets another go
            status, page = 0, ""
        time.sleep(0.4)
        if status in (200, 404, 410):
            break
        time.sleep(3 * (attempt + 1))
    return status, page


def shop_name(page):
    found = re.search(r"<title>\s*([^<|]*)", page)
    return html.unescape(found[1]).strip() if found else ""


def own_site(text):
    """The producer's own website, as printed on its ShopCiders page."""
    links = re.findall(r"https?://[^\s\"'<>]+", text)
    hosts = [site(urllib.parse.urlsplit(u).hostname or "") for u in links]
    return next((h for h in hosts if h not in SOCIAL and h != "shopciders.com"), "")


def match(shop, rows):
    """(rows for this producer, how sure). The website decides, then name and place."""
    if shop["site"]:
        same = [r for r in rows if r["Website"] and shop["site"] ==
                site(urllib.parse.urlsplit(r["Website"]).hostname or "")]
        if same:
            top = max(best_match(r, shop["name"]) for r in same)
            return [r for r in same if best_match(r, shop["name"]) == top], "same website"
    near = [r for r in rows if r["Region"] == shop["region"] and best_match(r, shop["name"]) >= 0.9]
    exact = [r for r in near if r["Town_City"].casefold() == shop["town"].casefold()
             or set(distinct(r["Name"])) == set(distinct(shop["name"]))]
    if exact:
        return exact[:1], "same name and place"
    return near[:1], UNSURE


def possible(shop, rows):
    """A record worth ruling out before adding this producer as new."""
    name = set(distinct(shop["name"]))
    hit = next((r for r in rows if set(distinct(r["Name"])) == name), None)
    return f"{hit['ID']} {hit['Name']}, {hit['Region']} ({hit['Status']})" if hit else ""


def judge(rows, status, names, shops, matches):
    """Findings for the links on file, and for producers listed but not linked."""
    better, how = {}, {}
    for key, (found, why) in matches.items():
        for r in found:
            better.setdefault(r["ID"], key)
            how.setdefault(r["ID"], why)
    # Records that shared a dead link share its replacement.
    moved = {slug(r["ShopCiders"]): better[r["ID"]] for r in rows if r["ShopCiders"] and r["ID"] in better}
    out = []
    for r in rows:
        link, new = r["ShopCiders"], better.get(r["ID"])
        old = slug(link) if link else ""
        gone = bool(link) and status[old] in (404, 410) and old not in shops
        if gone and not new:
            new = moved.get(old)
        target = shops[new] if new else None
        about = f"{target['name']}, {target['town']}" if target else ""
        why = how.get(r["ID"], "same link as another record")
        if gone and target:
            out.append(finding(r, CHECK, f"Link is dead. Now listed as {about} ({why})",
                               field="ShopCiders", proposed=target["url"], evidence=target["url"]))
        elif gone:
            out.append(finding(r, CHECK, "Link is dead and ShopCiders no longer lists this producer",
                               key=link, field="ShopCiders", evidence=link))
        elif link and status[old] == 200 and best_match(r, names[old]) < 0.7:
            text = f"Link opens the page of {names[old]}"
            if target:
                text += f". This producer is listed as {about} ({why})"
            out.append(finding(r, CHECK, text, key=names[old], field="ShopCiders",
                               proposed=target["url"] if target else "", evidence=link))
        elif not link and target:
            out.append(finding(r, CHECK, f"No link on file. Listed as {about} ({why})",
                               field="ShopCiders", proposed=target["url"], evidence=target["url"]))
    return out


def main(argv=None):
    argparse.ArgumentParser(description=__doc__.split("\n")[0]).parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    rows = [r for r in review.producers() if r["Status"] != "Duplicate"]
    code, page = get(HOME)
    shops = listing(page)
    if code != 200 or len(shops) < MIN_LISTED:
        raise SystemExit(f"ShopCiders' list could not be read ({len(shops)} producers found). Stopping.")

    linked = {slug(r["ShopCiders"]): r["ShopCiders"] for r in rows if r["ShopCiders"]}
    unlinked = [k for k in shops if k not in linked]
    print(f"{len(shops)} producers on ShopCiders. Checking {len(linked)} links and {len(unlinked)} others.")
    with ThreadPoolExecutor(WORKERS) as pool:
        pages = dict(zip([*linked, *unlinked],
                         pool.map(get, [*linked.values(), *(shops[k]["url"] for k in unlinked)])))
    status = {k: v[0] for k, v in pages.items()}
    print("Links on file:", dict(Counter(status[k] or "no answer" for k in linked)))

    for k in unlinked:
        text = visible(pages[k][1])
        # The page repeats a site menu, then gives the producer's own text.
        text = text.rpartition("All Brands")[2].partition("Powered By")[0]
        shops[k] |= {"site": own_site(text), "cider": bool(CIDER.search(f"{shops[k]['name']} {text}"))}
    american = [r for r in rows if r["Country"] == "United States"]
    matches = {k: match(shops[k], american) for k in unlinked}
    found = judge(rows, status, {k: shop_name(pages[k][1]) for k in linked}, shops, matches)
    print(f"{len(found):,} findings: {review.write_review('shopciders', found)}")

    path = review.WORK / f"shopciders_new_{review.stamp()}.csv"
    new = []
    for k in unlinked:
        near, why = matches[k]
        if not near or why == UNSURE:
            maybe = f"{near[0]['ID']} {near[0]['Name']}, {near[0]['Region']}" if near else possible(shops[k], american)
            new.append({**shops[k], "maybe": maybe})
    with open(path, "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["Name", "Town_City", "Region", "Country", "Website", "ShopCiders",
                      "Mentions_Cider", "Possible_Match"])
        for s in sorted(new, key=lambda s: (not s["cider"], s["name"].casefold())):
            out.writerow([s["name"], s["town"], s["region"], "United States",
                          f"https://{s['site']}/" if s["site"] else "", s["url"], "yes" if s["cider"] else "no", s["maybe"]])
    print(f"{len(new)} with no sure match in the map, {sum(s['cider'] for s in new)} of them mentioning cider: {path}")


if __name__ == "__main__":
    main()
