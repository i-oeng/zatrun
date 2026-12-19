import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import market
import provider


class MarketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        provider.run_model = lambda model, prompt: f"{model}: {prompt[::-1]}"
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

    def test_list_skips_dead_and_filters_model(self):
        found = market.list_providers()
        self.assertEqual([p["name"] for p in found], ["live"])
        self.assertEqual(found[0]["price_zec"], market.zec(provider.PRICE_ZATS))
        self.assertEqual(market.list_providers("qwen3:8b")[0]["name"], "live")
        self.assertEqual(market.list_providers("gpt-9"), [])

    def test_job_flow(self):
        job = market.request_job("live", "qwen3:8b", "abc")
        self.assertEqual(job["memo"], job["job_id"])
        self.assertEqual(job["amount_zats"], provider.PRICE_ZATS)
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            market.fetch_result("live", job["job_id"], "nope", wait_seconds=0)
        self.assertEqual(market.fetch_result("live", job["job_id"], "fake1"), "qwen3:8b: cba")
        with self.assertRaisesRegex(ValueError, "409"):
            market.fetch_result("live", job["job_id"], "fake1")

    def test_errors(self):
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            market.request_job("nobody", "qwen3:8b", "x")
        with self.assertRaisesRegex(ValueError, "400"):
            market.request_job("live", "gpt-9", "x")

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
            job = market.request_job("live", "qwen3:8b", "abc")
            self.assertEqual((job["output"], job["paid_from_credit"]), ("qwen3:8b: cba", True))
            self.assertEqual(job["credit_left_zats"], 10**6 - provider.PRICE_ZATS)
            with self.assertRaisesRegex(ValueError, "unknown provider"):
                market.deposit("nobody", 1000)

    def test_zec_is_exact(self):
        self.assertEqual(market.zec(10000), "0.00010000")
        self.assertEqual(market.zec(123456789), "1.23456789")


if __name__ == "__main__":
    unittest.main()
