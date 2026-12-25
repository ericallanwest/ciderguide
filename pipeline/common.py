"""Field definitions and cleaning rules shared by the release cut, the checks
and the notebook."""

import re

# The published "Release" tab of the World Cider Map Sheet. It holds only the
# public columns, so no credentials are needed to read it.
RELEASE_URL = (
    "https://docs.google.com/spreadsheets/d/e/"
    "2PACX-1vRnObTxdu00drnGivr1lJDI62tDQODtnDtPU3qMZaPq6DNNkRO7uHEMVNu3_2UB-znEUl6eOakLc0Lu"
    "/pub?gid=20261225&single=true&output=csv"
)

COLUMNS = [
    "ID", "Name", "Type", "Status", "Town_City", "Region", "Country",
    "Latitude", "Longitude", "Google", "Website", "Facebook", "Instagram",
    "Yelp", "TripAdvisor", "Untappd", "GLINTCAP", "ShopCiders",
    "Alternate_Name", "TTB", "Notes", "Notes_Updated", "Affiliation",
    "Google_Place_ID", "Coord_Source",
]

STATUSES = {"Active", "Inactive", "Legacy", "Duplicate"}

# (GeoJSON key, Sheet column, text the URL must contain)
LINK_FIELDS = [
    ("website", "Website", None),
    ("google", "Google", "maps.google.com"),
    ("facebook", "Facebook", "facebook.com"),
    ("instagram", "Instagram", "instagram.com"),
    ("untappd", "Untappd", "untappd.com"),
    ("yelp", "Yelp", "yelp.com"),
    ("tripadvisor", "TripAdvisor", "tripadvisor"),
    ("glintcap", "GLINTCAP", "ciderguide.com"),
    ("shopciders", "ShopCiders", "shopciders.com"),
]


def clean_str(value):
    """Trimmed text, or None when empty."""
    text = "" if value is None else str(value).strip()
    return text if text and text != "nan" else None


def clean_url(value, domain=None):
    """A usable http(s) link, or None. Google search links are placeholders the
    Sheet shows until a real link is found, so they never count."""
    url = clean_str(value)
    if not url or not re.match(r"https?://", url, re.I):
        return None
    if "google.com/search" in url:
        return None
    if domain and domain not in url:
        return None
    return url


def to_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None
