import unittest

from pipeline import shopciders_check as sc
from pipeline.common import COLUMNS


def row(**over):
    return {**dict.fromkeys(COLUMNS, ""), "Status": "Active", "Country": "United States", **over}


def shop(name, town="Kent", region="Ohio", site=""):
    return {"url": f"https://shopciders.com/{name.lower().replace(' ', '_')}", "name": name,
            "town": town, "region": region, "site": site}


class ShopCiders(unittest.TestCase):
    def test_listing(self):
        page = ('<a href="/b_s_cider">B&#39;s Cider</a></div>\n <div class="pull-right text-muted">Kent, OH</div>'
                '<a href="/producers?x=1">All</a>')
        self.assertEqual(sc.listing(page), {"b_s_cider": {
            "url": "https://shopciders.com/b_s_cider", "name": "B's Cider", "town": "Kent", "region": "Ohio"}})

    def test_own_site_skips_social_pages(self):
        self.assertEqual(sc.own_site("x https://www.facebook.com/a http://www.acme.com y"), "acme.com")
        self.assertEqual(sc.own_site("nothing"), "")

    def test_match(self):
        rows = [row(ID="1", Name="Avid Cider", Region="Oregon", Website="https://www.avidcider.com/"),
                row(ID="2", Name="Ridge Cider Co.", Region="Michigan", Town_City="Grant"),
                row(ID="3", Name="Acme Cider", Region="Ohio", Town_City="Akron")]
        ids = lambda s: ([r["ID"] for r in sc.match(s, rows)[0]], sc.match(s, rows)[1])
        self.assertEqual(ids(shop("Avid Cider Co", region="Michigan", site="avidcider.com")), (["1"], "same website"))
        self.assertEqual(ids(shop("Acme Cidery")), (["3"], "same name and place"))
        found, why = ids(shop("Lawton Ridge Winery", region="Michigan"))
        self.assertEqual(found, ["2"])
        self.assertIn("check", why)
        self.assertEqual(ids(shop("Nobody Here"))[0], [])

    def test_possible_match_in_another_state(self):
        rows = [row(ID="9", Name="Wyder's Cider", Region="California", Status="Inactive")]
        self.assertEqual(sc.possible(shop("Wyders Cider", region="Vermont"), rows),
                         "9 Wyder's Cider, California (Inactive)")
        self.assertEqual(sc.possible(shop("Someone"), rows), "")

    def test_judge(self):
        url = "https://shopciders.com/"
        rows = [row(ID="1", Name="Fine", ShopCiders=url + "fine"),
                row(ID="2", Name="Gone", ShopCiders=url + "gone"),
                row(ID="3", Name="Moved", ShopCiders=url + "moved_old"),
                row(ID="4", Name="Moved Taproom", ShopCiders=url + "moved_old"),
                row(ID="5", Name="Unlinked"),
                row(ID="6", Name="Zebra", ShopCiders=url + "other"),
                row(ID="7", Name="Slow", ShopCiders=url + "slow")]
        shops = {"moved": shop("Moved"), "unlinked": shop("Unlinked")}
        status = {"fine": 200, "gone": 404, "moved_old": 404, "other": 200, "slow": 0}
        names = {"fine": "Fine", "gone": "", "moved_old": "", "other": "Quite Different", "slow": ""}
        matches = {"moved": ([rows[2]], "same website"), "unlinked": ([rows[4]], "same website")}
        got = {f["ID"]: f for f in sc.judge(rows, status, names, shops, matches)}
        self.assertEqual(sorted(got), ["2", "3", "4", "5", "6"])
        self.assertEqual(got["2"]["Proposed"], "")
        self.assertEqual(got["3"]["Proposed"], got["4"]["Proposed"])
        self.assertEqual(got["5"]["Proposed"], url + "unlinked")
        self.assertIn("Quite Different", got["6"]["Finding"])

    def test_a_link_still_listed_is_not_dead(self):
        r = row(ID="1", Name="Acme", ShopCiders="https://shopciders.com/acme")
        self.assertEqual(sc.judge([r], {"acme": 404}, {"acme": ""}, {"acme": shop("Acme")}, {}), [])


if __name__ == "__main__":
    unittest.main()
