import gzip
import http.client
import socket
import ssl
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from pipeline import site_check as sc
from tests.test_cut import row

LONG = "Lorem ipsum dolor sit amet. " * 30
PAGES = {
    "/ok": (200, f"<p>We press cider. {LONG}</p>"),
    "/named": (200, f"<p>Welcome to Test. {LONG}</p>"),
    "/unrelated": (200, f"<p>Best online casino. {LONG}</p>"),
    "/thin": (200, "<div id=app></div><script>render()</script>"),
    "/parked": (200, "<h1>The domain example.com is for sale</h1>"),
    "/wall": (200, "<title>Just a moment...</title>"),
    "/404": (404, "nope"), "/410": (410, "nope"), "/403": (403, "no"), "/429": (429, "slow"), "/500": (500, "oops"),
    "/502": (502, "x"), "/503": (503, "x"), "/520": (520, "x"), "/522": (522, "x"),
    "/gzip": (200, f"cidre {LONG}"),
    "/icon": (200, f'<link rel="apple-touch-icon" href="cider.png"><p>phenomenal women {LONG}</p>'),
    "/accent": (200, f"<p>Cid\u00e9rka {LONG}</p>"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/drop":
            self.connection.close()
            return
        if self.path == "/slow":
            threading.Event().wait(1.5)
        status, body = PAGES.get(self.path, (200, "cider"))
        body = body.encode()
        self.send_response(status)
        if self.path == "/gzip":
            body = gzip.compress(body)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class Classify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def kind(self, path, **kw):
        return sc.classify(row(Name="Test", Website=self.base + path), **kw)[0]

    def test_replies(self):
        for path, want in {
            "/ok": sc.OK, "/named": sc.OK, "/thin": sc.OK, "/gzip": sc.OK, "/unrelated": sc.UNRELATED,
            "/parked": sc.PARKED, "/wall": sc.UNVERIFIED, "/403": sc.UNVERIFIED, "/429": sc.UNVERIFIED,
            "/404": sc.GONE, "/410": sc.GONE, "/500": sc.SERVER, "/522": sc.SERVER,
            "/502": sc.UNVERIFIED, "/503": sc.UNVERIFIED, "/520": sc.UNVERIFIED, "/drop": sc.UNVERIFIED,
            "/icon": sc.UNRELATED, "/accent": sc.OK,
        }.items():
            with self.subTest(path):
                self.assertEqual(self.kind(path), want)

    def test_timeout(self):
        with mock.patch.object(sc, "TIMEOUT", 0.3):
            self.assertEqual(self.kind("/slow"), sc.SILENT)

    def failing(self, err):
        def get(url):
            raise err
        return sc.classify(row(Website="https://a.com"), get)[0]

    def test_network_errors(self):
        self.assertEqual(self.failing(sc.urllib.error.URLError(socket.gaierror(11001, "x"))), sc.DEAD)
        cert = ssl.SSLCertVerificationError(1, "bad")
        cert.verify_message, cert.verify_code = "certificate has expired", 10
        self.assertEqual(self.failing(sc.urllib.error.URLError(cert)), sc.CERT)
        cert.verify_code = 20
        self.assertEqual(self.failing(sc.urllib.error.URLError(cert)), sc.UNVERIFIED)
        self.assertEqual(self.failing(ConnectionRefusedError()), sc.SILENT)
        self.assertEqual(self.failing(ConnectionResetError()), sc.UNVERIFIED)
        self.assertEqual(self.failing(http.client.IncompleteRead(b"")), sc.UNVERIFIED)

    def test_redirects(self):
        def to(final, page="cider " + LONG):
            return sc.classify(row(Website="http://www.old.co.uk/"), lambda u: (200, final, page))[0]
        self.assertEqual(to("https://shop.old.co.uk/home"), sc.OK)
        self.assertEqual(to("https://new.co.uk/"), sc.REDIRECT)
        self.assertEqual(to("https://www.hugedomains.com/x"), sc.PARKED)
        self.assertEqual(to("https://a.example/", LONG), sc.UNRELATED)
        self.assertEqual(to("https://pola4dlotto.com/", "cider slot " + LONG), sc.UNRELATED)
        self.assertEqual(to("https://whc.ca/domain-names/auctions/old.co.uk"), sc.PARKED)

    def test_new_address_only_offered_when_recognised(self):
        r = row(Website="http://old.com/")
        good = sc.classify(r, lambda u: (200, "https://new.com/?utm=1", "cider " + LONG))
        self.assertEqual(sc.judge(r, good, {})[0]["Proposed"], "https://new.com/")
        lost = sc.classify(r, lambda u: (200, "https://pola4dlotto.com/", LONG))
        f = sc.judge(r, lost, {})[0]
        self.assertEqual((f["Check"], f["Field"], f["Proposed"]), ("Website taken over", "Website", ""))
        blank = sc.classify(r, lambda u: (200, "https://new.com/", "<div></div>"))
        self.assertEqual(sc.judge(r, blank, {})[0]["Proposed"], "")

    def test_shared_url_fetched_once(self):
        calls = []

        def get(url):
            calls.append(url)
            return 200, url, "cider"
        rows = [row(ID=str(i), Website="https://a.com") for i in range(1, 4)]
        self.assertEqual(len(sc.check_all(rows, get)), 3)
        self.assertEqual(len(calls), 1)


class Memory(unittest.TestCase):
    HOUR = 3600

    def test_dead_needs_two_failures_a_day_apart(self):
        r = row(Website="https://a.com/")
        dead = {"1": (sc.DEAD, "gone", r["Website"])}
        h = sc.remember({}, [r], dead, now=0)
        self.assertEqual(sc.judge(r, dead["1"], h), [])
        h = sc.remember(h, [r], dead, now=2 * self.HOUR)
        self.assertEqual(sc.judge(r, dead["1"], h), [])
        h = sc.remember(h, [r], dead, now=24 * self.HOUR)
        found = sc.judge(r, dead["1"], h)
        self.assertEqual(found[0]["Check"], "Website down")
        self.assertEqual(found[0]["Proposed"], "")

    def test_recovery_and_new_url_reset_the_clock(self):
        r = row(Website="https://a.com/")
        dead, ok = {"1": (sc.DEAD, "", "")}, {"1": (sc.OK, "", "")}
        h = sc.remember({}, [r], dead, now=0)
        self.assertEqual(sc.remember(dict(h), [r], ok, now=5), {})
        moved = row(Website="https://b.com/")
        self.assertEqual(sc.remember(dict(h), [moved], dead, now=99)["1"]["since"], 99)

    def test_block_is_never_reported(self):
        r = row(Website="https://a.com/")
        self.assertEqual(sc.judge(r, (sc.UNVERIFIED, "refused", ""), {}), [])

    def test_missing_page_proposes_home_page(self):
        r = row(Website="https://a.com/cider/page")
        h = {"1": {"url": r["Website"], "since": 0, "last": 24 * self.HOUR}}
        self.assertEqual(sc.judge(r, (sc.GONE, "x", ""), h)[0]["Proposed"], "https://a.com/")


if __name__ == "__main__":
    unittest.main()
