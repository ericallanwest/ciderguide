"""Decide whether two producer names mean the same business."""

import re
import unicodedata
from difflib import SequenceMatcher

# Words that say what a business is, not which one it is.
GENERIC = set("""
a and at by co company corp de des di du el et gmbh inc la las le les limited llc
ltd of on pty sa sarl the und y
bar bottle brewery brewing cellar cellars cider ciderhouse cideries ciders ciderworks
cidery cidre cidrerie craft cyder distillery estate farm farms hard house kelterei
llagar meadery mill obsthof orchard orchards perry pub restaurant room sagardotegia
shop sidra sidreria spirits tap taproom tasting vineyard vineyards weingut wine
winery wines works
""".split())


def words(name):
    text = unicodedata.normalize("NFKD", name.replace("&", " and ").casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.findall(r"\w+", re.sub(r"['\u2019`.]", "", text))


def distinct(name):
    """The words that identify the business, or all of them if none do."""
    every = words(name)
    return [w for w in every if w not in GENERIC] or every


def similarity(a, b):
    """0 to 1. Order and generic words do not matter."""
    x, y = distinct(a), distinct(b)
    if not x or not y:
        return 0.0
    if set(x) <= set(y) or set(y) <= set(x):
        return 1.0
    if "".join(x) in "".join(y) or "".join(y) in "".join(x):
        return 0.95
    ratio = SequenceMatcher(None, " ".join(sorted(x)), " ".join(sorted(y))).ratio()
    shared = len(set(x) & set(y)) / min(len(set(x)), len(set(y)))
    return max(ratio, shared)


def best_match(row, other):
    """Compare against the name and every alternate name."""
    known = [row["Name"], *re.split(r"[,;/]", row["Alternate_Name"])]
    return max(similarity(k, other) for k in known if k.strip())
