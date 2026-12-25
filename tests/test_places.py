import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from pipeline import places_check as pc
from pipeline.names import best_match, similarity
from tests.test_cut import row


def place(**kw):
    return {"id": "NEW", "displayName": {"text": "Test Cider"}, "formattedAddress": "1 Rue, France",
            "location": {"latitude": 48.5, "longitude": -1.25}, "businessStatus": "OPERATIONAL",
            "googleMapsUri": "https://maps.google.com/?cid=42&g_mp=abc", **kw}


def result(p=None, candidate=None, obsolete=False):
    return {"id": "1", "place": p, "candidate": candidate, "obsolete": obsolete}


class Names(unittest.TestCase):
    def test_same_business(self):
        for a, b in [("45 North Vineyard & Winery", "45 North Winery"), ("B. Nektar", "B. Nektar Meadery - Taproom"),
                     ("Sidra Menéndez", "Sidra Menendez"), ("Cidrerie du Vulcain", "Vulcain"),
                     ("Blake's Hard Cider Co.", "Blakes Cider"), ("The Cider House", "Cider House")]:
            self.assertGreaterEqual(similarity(a, b), pc.SAME_NAME, (a, b))

    def test_different_business(self):
        for a, b in [("After Harvest Cider Company", "Kelly Orchards"), ("Thor's Hard Cider", "Aamodt's Apple Farm")]:
            self.assertLess(similarity(a, b), pc.SAME_NAME, (a, b))

    def test_alternate_name_counts(self):
        r = row(Name="JK's Farmhouse Ciders", Alternate_Name="Almar Orchards, JK's Scrumpy")
        self.assertEqual(best_match(r, "Almar Orchards"), 1.0)


class Judging(unittest.TestCase):
    def checks(self, r, res, before=None):
        return {f["Check"]: f for f in pc.judge(r, res, before)}

    def test_no_change(self):
        self.assertEqual(self.checks(row(Google_Place_ID="A"), result(place())), {})

    def test_closed(self):
        f = self.checks(row(), result(place(businessStatus="CLOSED_PERMANENTLY")))["Closed"]
        self.assertEqual((f["Field"], f["Current"], f["Proposed"]), ("Status", "Active", "Inactive"))
        self.assertEqual(f["Evidence"], "https://maps.google.com/?cid=42")

    def test_temporarily_closed_changes_no_field(self):
        p = result(place(businessStatus="CLOSED_TEMPORARILY"))
        self.assertEqual(self.checks(row(), p)["Temporarily closed"]["Field"], "")
        again = self.checks(row(), p, {"Places_Status": "CLOSED_TEMPORARILY"})["Temporarily closed"]
        self.assertIn("as it did at the last check", again["Finding"])

    def test_reopened(self):
        self.assertEqual(self.checks(row(Status="Inactive"), result(place()))["Reopened"]["Proposed"], "Active")

    def test_inactive_only_checked_for_reopening(self):
        p = result(place(businessStatus="CLOSED_PERMANENTLY", location={"latitude": 40, "longitude": 1}))
        self.assertEqual(self.checks(row(Status="Inactive"), p), {})

    def test_moved(self):
        self.assertEqual(self.checks(row(), result(place(movedPlaceId="B")))["Moved"]["Proposed"], "B")

    def test_name(self):
        p = result(place(displayName={"text": "Kelly Orchards"}))
        self.assertIn("Name", self.checks(row(), p))
        self.assertNotIn("Name", self.checks(row(), p, {"Places_Name": "Kelly Orchards"}))
        self.assertEqual(self.checks(row(), result(place(displayName={"text": "もんのすけ農園"}))), {})

    def test_location(self):
        near, far = {"latitude": 48.5015, "longitude": -1.25}, {"latitude": 48.51, "longitude": -1.25}
        self.assertEqual(self.checks(row(), result(place(location=near))), {})
        f = self.checks(row(), result(place(location=far)), {"Places_Address": "Old Road"})["Location"]
        self.assertIn("1.1 km", f["Finding"])
        self.assertIn("was: Old Road", f["Finding"])
        self.assertEqual(self.checks(row(Coord_Source="google"), result(place(location=far))), {})

    def test_distance_across_date_line(self):
        m = pc.metres(row(Latitude="0", Longitude="179.99"), place(location={"latitude": 0, "longitude": -179.99}))
        self.assertLess(m, 2300)

    def test_replacement_id(self):
        r = row(Google_Place_ID="OLD")
        f = self.checks(r, result(candidate=place(), obsolete=True))["Place ID"]
        self.assertEqual((f["Current"], f["Proposed"]), ("OLD", "NEW"))
        wrong = place(displayName={"text": "Kelly Orchards"})
        self.assertEqual(self.checks(r, result(candidate=wrong, obsolete=True))["Place ID"]["Field"], "")
        self.assertEqual(self.checks(row(), result(candidate=wrong)), {})
        dupe = pc.judge(row(), result(candidate=place()), None, {"NEW": row(ID="9", Name="Twin")})[0]
        self.assertIn("Twin (ID 9) already has this place", dupe["Finding"])
        away = place(location={"latitude": 40, "longitude": -1.25})
        self.assertEqual(self.checks(row(), result(candidate=away)), {})

    def test_website(self):
        fields = lambda r, url: [(f["Field"], f["Proposed"]) for f in pc.judge_website(r, url)]
        self.assertEqual(fields(row(), "https://a.com/"), [("Website", "https://a.com/")])
        self.assertEqual(fields(row(Website="https://a.com"), "https://a.com/"), [])
        self.assertEqual(fields(row(), None), [])
        self.assertEqual(fields(row(), "https://www.facebook.com/x"), [("Facebook", "https://www.facebook.com/x")])
        self.assertEqual(fields(row(Facebook="https://facebook.com/x"), "https://facebook.com/y"), [])

    def test_fingerprint_is_stable_and_specific(self):
        a = self.checks(row(), result(place(movedPlaceId="B")))["Moved"]["Fingerprint"]
        self.assertEqual(a, self.checks(row(), result(place(movedPlaceId="B")))["Moved"]["Fingerprint"])
        self.assertNotEqual(a, self.checks(row(), result(place(movedPlaceId="C")))["Moved"]["Fingerprint"])


class Calls(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "usage.json"
        self.usage = pc.Usage(self.path)
        self.requests = []

    def api(self, *replies):
        replies = list(replies)

        def opener(req, timeout):
            self.requests.append(req)
            reply = replies.pop(0)
            if isinstance(reply, int):
                raise urllib.error.HTTPError(req.full_url, reply, "", {}, io.BytesIO(b"{}"))
            return io.BytesIO(json.dumps(reply).encode())
        return pc.Places("k", self.usage, opener)

    def test_costly_fields_are_never_requested(self):
        for mask, _ in pc.FIELDS.values():
            for word in ("opening", "rating", "review", "phone", "price", "*"):
                self.assertNotIn(word, mask.lower())
        self.assertNotIn("website", pc.FIELDS["pro"][0])

    def test_cap_stops_before_the_call(self):
        month = pc.Usage.month()
        self.path.write_text(json.dumps({month: {"enterprise": pc.FIELDS["enterprise"][1] - 1}}))
        self.usage = pc.Usage(self.path)
        api = self.api({"websiteUri": "https://a.com"}, {"websiteUri": "https://b.com"})
        self.assertEqual(api.website("A"), "https://a.com")
        with self.assertRaises(pc.LimitReached):
            api.website("B")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(pc.Usage(self.path).left("enterprise"), 0)

    def test_obsolete_id_falls_back_to_search(self):
        api = self.api(404, {"places": [{"id": "NEW"}]}, place())
        out = pc.look_up(api, row(Google_Place_ID="OLD"))
        self.assertTrue(out["obsolete"])
        self.assertEqual(out["candidate"]["id"], "NEW")
        self.assertEqual([r.get_header("X-goog-fieldmask") for r in self.requests],
                         [pc.FIELDS["pro"][0], "places.id", pc.FIELDS["pro"][0]])

    def test_refused_key_is_an_error_not_a_finding(self):
        with self.assertRaises(RuntimeError):
            self.api(403).details("A")

    def test_run_stops_at_cap(self):
        def work(r):
            if int(r["ID"]) > 3:
                raise pc.LimitReached("pro")
            return r["ID"]
        done = pc.in_parallel([row(ID=str(i)) for i in range(1, 50)], work, "")
        self.assertEqual(sorted(v for _, v in done), ["1", "2", "3"])


if __name__ == "__main__":
    unittest.main()
