import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

import market
import provider


class MarketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        provider.run_model = lambda model, prompt: f"{model}: {prompt[::-1]}"
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), provider.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        reg = [{"name": "dead", "url": "http://127.0.0.1:1"},
               {"name": "live", "url": f"http://127.0.0.1:{cls.srv.server_port}/"}]
        fd, market.REGISTRY = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as f:
            json.dump(reg, f)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        os.remove(market.REGISTRY)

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

    def test_zec_is_exact(self):
        self.assertEqual(market.zec(10000), "0.00010000")
        self.assertEqual(market.zec(123456789), "1.23456789")


if __name__ == "__main__":
    unittest.main()
