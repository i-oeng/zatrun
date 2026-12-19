import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import market
import provider


class MarketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        provider.run_model = lambda model, prompt: (f"{model}: {prompt[::-1]}", {})
        provider.FAKE_PAY = True
        provider.PAY_TO = "utest1" + "q" * 60
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), provider.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        reg = [{"name": "dead", "url": "http://127.0.0.1:1"},
               {"name": "live", "url": f"http://127.0.0.1:{cls.srv.server_port}/"}]
        fd, market.REGISTRY = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as f:
            json.dump(reg, f)
        market.LEDGER = market.REGISTRY + ".ledger"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        os.remove(market.REGISTRY)
        if os.path.exists(market.LEDGER):
            os.remove(market.LEDGER)

    def setUp(self):
        market.info_cache.clear()

    def test_list_skips_dead_and_filters_model(self):
        found = market.list_providers()
        self.assertEqual([p["name"] for p in found], ["live"])
        self.assertEqual(found[0]["price_zec"], market.zec(provider.PRICE_ZATS))
        self.assertEqual(found[0]["payTo"], provider.PAY_TO)
        self.assertEqual(market.list_providers("qwen3:8b")[0]["name"], "live")
        self.assertEqual(market.list_providers("gpt-9"), [])
        with mock.patch.object(market, "call", side_effect=OSError):  # answers are reused for INFO_TTL seconds
            self.assertEqual(market.list_providers("qwen3:8b")[0]["name"], "live")

    def test_job_flow(self):
        job = market.request_job("qwen3:8b", "abc", "live")
        self.assertEqual((job["memo"], job["payTo"]), (job["job_id"], provider.PAY_TO))
        self.assertTrue(job["pay_link"].startswith(f"zcash:{provider.PAY_TO}?amount=0.0001&memo="))
        self.assertEqual(job["amount_zats"], provider.PRICE_ZATS)
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            market.fetch_result("live", job["job_id"], "nope", wait_seconds=0)
        self.assertEqual(market.fetch_result("live", job["job_id"], "fake1"), "qwen3:8b: cba")
        with self.assertRaisesRegex(ValueError, "409"):
            market.fetch_result("live", job["job_id"], "fake1")

    def test_errors(self):
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            market.request_job("qwen3:8b", "x", "nobody")
        with self.assertRaisesRegex(ValueError, "400"):
            market.request_job("gpt-9", "x", "live")

    def test_pay(self):
        calls = []

        def wallet(*args):
            calls.append(args)
            return "Sending transaction...\n" + "ab" * 32 + "\n" if args[0] == "send" else ""

        with mock.patch.object(market, "devtool", wallet):
            paid = market.pay("live", "job-pay1", 10000)
            self.assertEqual(paid["txid"], "ab" * 32)
            self.assertEqual(calls[-1], ("send", "-i", market.IDENTITY, "--address", provider.PAY_TO,
                                         "--value", "10000", "--memo", "job-pay1"))
            self.assertEqual(market.pay("live", "job-pay1", 10000), paid)  # retry returns the first payment
            self.assertEqual(len(calls), 2)  # sync + send, nothing more
            with self.assertRaisesRegex(ValueError, "cap"):
                market.pay("live", "job-pay2", market.MAX_PAY + 1)
            with self.assertRaisesRegex(ValueError, "job_id"):
                market.pay("live", "job; rm -rf ~", 10000)
            with self.assertRaisesRegex(ValueError, "unknown provider"):
                market.pay("nobody", "job-pay3", 10000)
            self.assertEqual(len(calls), 2)

    def test_deposit_then_instant_jobs(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(market, "ACCOUNTS", os.path.join(d, "a.json")), \
                mock.patch.object(market, "LEDGER", os.path.join(d, "l.json")), \
                mock.patch.object(provider, "CREDITS", os.path.join(d, "c.json")), \
                mock.patch.dict(provider.credits, {"balances": {}, "deposits": []}):
            sent = []
            wallet = lambda *a: sent.append(a) or ("ab" * 32 if a[0] == "send" else "")
            with mock.patch.object(market, "devtool", wallet):  # a real txid the fake provider never sees as paid
                with self.assertRaisesRegex(ValueError, "not confirmed.*again with this txid"):
                    market.deposit("live", 50000, wait_seconds=0)
            key = market.accounts()["live"]
            self.assertEqual(sent[-1][-2:], ("--memo", "credit-" + key))
            self.assertEqual(market.deposit("live", 50000, txid="fake-dep")["credit_zats"], 10**6)  # resume by txid
            job = market.request_job("qwen3:8b", "abc", "live")
            self.assertEqual((job["output"], job["paid_from_credit"]), ("qwen3:8b: cba", True))
            self.assertEqual((job["price_zats"], job["credit_left_zats"]), (provider.PRICE_ZATS, 10**6 - provider.PRICE_ZATS))
            with self.assertRaisesRegex(ValueError, "unknown provider"):
                market.deposit("nobody", 1000)

    def test_pick_provider_under_budget(self):
        self.assertEqual(market.request_job("qwen3:8b", "abc")["provider"], "live")  # the dead one is skipped
        with self.assertRaisesRegex(ValueError, "no online provider serves qwen3:8b for 9999 zats or less"):
            market.request_job("qwen3:8b", "abc", max_price_zats=provider.PRICE_ZATS - 1)
        with self.assertRaisesRegex(ValueError, "no online provider live serves"):
            market.request_job("qwen3:8b", "abc", "live", max_price_zats=provider.PRICE_ZATS - 1)
        offers = [{"name": "cheap", "price_zats": 5000}, {"name": "held", "price_zats": 12000},
                  {"name": "dear", "price_zats": 30000}]
        picked = []
        with mock.patch.object(market, "list_providers", lambda model: offers), \
                mock.patch.object(market, "accounts", lambda: {"held": "k"}), \
                mock.patch.object(market, "url_of", lambda name: picked.append(name) or "http://127.0.0.1:1"):
            for cap in (0, 20000, 10000):
                with self.assertRaises(OSError):  # stops at the (unreachable) provider it picked
                    market.request_job("m", "x", max_price_zats=cap)
        self.assertEqual(picked, ["held", "held", "cheap"])  # credit first (no block wait), then price, within the cap

    def test_pinned_address(self):
        wallet = lambda *a: "ab" * 32 if a[0] == "send" else ""
        with mock.patch.object(market, "devtool", wallet):
            url = market.url_of("live")
            with mock.patch.object(market, "entry_of", lambda name: {"url": url, "payTo": provider.PAY_TO}):
                self.assertEqual(market.pay("live", "job-pin1", 1000)["payTo"], provider.PAY_TO)
            with mock.patch.object(market, "entry_of", lambda name: {"url": url, "payTo": "utest1other"}):
                with self.assertRaisesRegex(ValueError, "not at its pinned address"):  # hijacked /info: refused
                    market.pay("live", "job-pin2", 1000)
            looked = []
            fake = {"address": provider.PAY_TO, "address_verified": True}

            def zcashme_call(url, body=None, timeout=30):
                if url.startswith(market.ZCASHME):
                    looked.append(url)
                    return 200, fake
                return market_call(url, body, timeout)
            market_call = market.call
            entry = {"url": url, "zcashme": "alice/x"}
            with mock.patch.object(market, "entry_of", lambda name: entry), mock.patch.object(market, "call", zcashme_call):
                self.assertEqual(market.pay("live", "job-zme1", 1000)["payTo"], provider.PAY_TO)
                fake["address_verified"] = False
                with self.assertRaisesRegex(ValueError, "no verified address"):
                    market.pay("live", "job-zme2", 1000)
            self.assertEqual(looked[0], market.ZCASHME + "alice%2Fx")

    def test_auto_topup(self):
        started = []
        with mock.patch.object(market, "AUTO_TOPUP", 50000), \
                mock.patch.object(market, "deposit", lambda p, z: started.append((p, z))):
            market.top_up("live")
            deadline = time.time() + 2  # it runs in a background thread
            while not started and time.time() < deadline:
                time.sleep(0.01)
        self.assertEqual(started, [("live", 50000)])
        with market.pay_lock:  # a payment being sent must not hold up the job that asks for a top-up
            t = threading.Thread(target=market.top_up, args=("live",))
            t.start()
            t.join(2)
        self.assertFalse(t.is_alive())
        with mock.patch.object(market, "deposit", lambda p, z: started.append((p, z))):
            market.top_up("live")  # off by default
        self.assertEqual(len(started), 1)
        with mock.patch.object(market, "AUTO_TOPUP", 50000), mock.patch.object(market, "WALLET", "agent"), \
                mock.patch.object(market, "top_up", started.append):
            job = market.request_job("qwen3:8b", "abc", "live")  # no account here yet: a 402 opens one
        self.assertEqual(started[-1], "live")
        self.assertIn("top-up on its way", job["credit"])

    def test_zec_is_exact(self):
        self.assertEqual(market.zec(10000), "0.00010000")
        self.assertEqual(market.zec(123456789), "1.23456789")


if __name__ == "__main__":
    unittest.main()
