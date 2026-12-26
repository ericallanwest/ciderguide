import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import cut
from pipeline.common import COLUMNS, clean_str, clean_url


def row(**kw):
    base = dict.fromkeys(COLUMNS, "")
    base.update(ID="1", Name="Test Cider", Type="Cider", Status="Active",
                Country="France", Latitude="48.5", Longitude="-1.25")
    return {**base, **kw}


def many(n, **kw):
    return [row(ID=str(i), **kw) for i in range(1, n + 1)]


class Cleaning(unittest.TestCase):
    def test_strings(self):
        self.assertEqual(clean_str("  a "), "a")
        for empty in ("", "  ", None, "nan"):
            self.assertIsNone(clean_str(empty))

    def test_urls(self):
        self.assertEqual(clean_url(" https://a.com/ "), "https://a.com/")
        self.assertIsNone(clean_url("https://www.google.com/search?q=x"))
        self.assertIsNone(clean_url("https://a.com", "yelp.com"))
        self.assertIsNone(clean_url("javascript:alert(1)"))
        self.assertIsNone(clean_url("a.com"))


class Validation(unittest.TestCase):
    def errors(self, rows, previous=None, header=COLUMNS):
        return cut.validate(header, rows, previous)[0]

    def assertStops(self, text, rows, **kw):
        errors = self.errors(rows, **kw)
        self.assertTrue(any(text in e for e in errors), errors)

    def test_good_row_passes(self):
        self.assertEqual(cut.validate(COLUMNS, [row()]), ([], []))

    def test_missing_column(self):
        self.assertStops("Missing columns: Notes", [row()], header=[c for c in COLUMNS if c != "Notes"])

    def test_empty(self):
        self.assertStops("No rows", [])

    def test_duplicate_id(self):
        self.assertStops("appears 2 times", [row(), row()])

    def test_bad_id(self):
        self.assertStops("not a whole number", [row(ID="x")])

    def test_unknown_status(self):
        self.assertStops("unknown status", [row(Status="Actve")])

    def test_sheet_error(self):
        self.assertStops("Sheet error", [row(Website="#REF!")])

    def test_hashtag_is_not_a_sheet_error(self):
        self.assertEqual(self.errors([row(Notes="#cider")]), [])

    def test_api_key(self):
        self.assertStops("API key", [row(Notes="key=AIza" + "x" * 35)])

    def test_coordinates(self):
        self.assertStops("out of range", [row(Latitude="95")])
        self.assertStops("out of range", [row(Latitude="0", Longitude="0")])
        self.assertStops("unreadable", [row(Latitude="north")])
        self.assertStops("unreadable", [row(Longitude="")])

    def test_affiliation(self):
        self.assertStops("not a known ID", [row(Affiliation="99")])
        errors, warnings = cut.validate(COLUMNS, [row(Affiliation="1")])
        self.assertEqual(errors, [])
        self.assertIn("points to itself", warnings[0])

    def test_row_drop(self):
        self.assertStops("rows fell", many(94), previous=many(100))

    def test_ids_are_never_dropped(self):
        self.assertStops("is gone", many(99), previous=many(100))

    def test_ids_are_never_reused(self):
        old = [row(Name="Apple Hill", Town_City="Hereford")]
        self.assertStops("belonged to Apple Hill", [row(Name="Zebra Works", Town_City="Tokyo")], previous=old)
        for fine in (row(Name="Zebra Works", Town_City="Hereford"),
                     row(Name="Apple Hill Cider", Town_City="Tokyo"),
                     row(Name="Zebra Works", Town_City="Tokyo", Alternate_Name="Apple Hill")):
            self.assertEqual(self.errors([fine], old), [])

    def test_duplicates_name_the_record_kept(self):
        kept, copy = row(), row(ID="2", Status="Duplicate", Affiliation="1")
        self.assertEqual(cut.validate(COLUMNS, [kept, copy]), ([], []))
        self.assertIn("record kept", cut.validate(COLUMNS, [kept, {**copy, "Affiliation": ""}])[1][0])
        self.assertStops("itself a Duplicate", [kept, copy, row(ID="3", Status="Duplicate", Affiliation="2")])

    def test_active_drop(self):
        rows = many(90) + [row(ID=str(i), Status="Inactive") for i in range(91, 101)]
        self.assertStops("Active rows fell", rows, previous=many(100))

    def test_garbled_text_only_warns(self):
        errors, warnings = cut.validate(COLUMNS, [row(Notes="Men\u00c3\u00a9ndez")])
        self.assertEqual(errors, [])
        self.assertIn("garbled", warnings[0])
        self.assertTrue(cut.validate(COLUMNS, [row(Notes="Empord\u00c3 region")])[1])
        self.assertEqual(cut.validate(COLUMNS, [row(Notes="S\u00c3O JO\u00c3O, Empord\u00e0")])[1], [])


class Output(unittest.TestCase):
    def test_geojson(self):
        rows = [
            row(Website="https://a.com", Notes="n", Affiliation="2"),
            row(ID="2", Status="Inactive"),
            row(ID="3", Latitude="", Longitude=""),
            row(ID="4", Affiliation="4"),
        ]
        feats = cut.to_geojson(rows)["features"]
        self.assertEqual([f["properties"]["id"] for f in feats], [1, 4])
        first = feats[0]
        self.assertEqual(first["geometry"]["coordinates"], [-1.25, 48.5])
        self.assertEqual(first["properties"]["parent_id"], 2)
        self.assertNotIn("parent_id", feats[1]["properties"])
        for private in ("notes", "address", "google_place_id"):
            self.assertNotIn(private, first["properties"])

    def test_summary(self):
        old = [row(), row(ID="2", Name="Gone"), row(ID="3", Name="Shut")]
        new = [row(Town_City="Domfront"), row(ID="3", Name="Shut", Status="Inactive"),
               row(ID="4", Name="@New *Co*")]
        text = cut.summarise(new, old)
        for part in ("### Added (1)", "### Removed (1)", "Active to Inactive", "### Other edits (1)"):
            self.assertIn(part, text)
        self.assertNotIn("@New", text)
        self.assertIn(r"\*Co\*", text)

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            src, data = tmp / "in.csv", tmp / "data"
            data.mkdir()

            def run(rows):
                cut.write_csv(src, rows)
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = cut.main(["--source", str(src), "--data", str(data)])
                return code, out.getvalue()

            tricky = row(ID="2", Name='Caf\u00e9 "Cidre", Fils', Notes="line one\nline two")
            code, out = run([tricky, row()])
            self.assertEqual(code, 0)
            self.assertIn("changed: True", out)
            written = cut.parse((data / "producers.csv").read_text(encoding="utf-8"))[1]
            self.assertEqual(written, [row(), tricky])
            self.assertIn("changed: False", run([row(), tricky])[1])

            before = (data / "producers.geojson").read_bytes()
            self.assertEqual(run([row(Latitude="999"), tricky])[0], 1)
            self.assertEqual((data / "producers.geojson").read_bytes(), before)
            self.assertEqual(len(json.loads(before)["features"]), 2)


if __name__ == "__main__":
    unittest.main()
