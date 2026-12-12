import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import provider


def call(base, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


class ProviderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fail_model = False

        def fake_model(model, prompt):
            if cls.fail_model:
                raise RuntimeError("gpu busy")
            return f"{model}: {prompt[::-1]}"

        provider.run_model = fake_model
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), provider.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def new_job(self):
        code, ch = call(self.base, "/jobs", {"model": "qwen3:8b", "input": "abc"})
        self.assertEqual(code, 402)
        offer = ch["accepts"][0]
        self.assertEqual(offer["extra"]["memo"], ch["job_id"])
        self.assertEqual(offer["amount"], str(provider.PRICE_ZATS))
        self.assertEqual(offer["network"], "zcash:testnet")
        return ch["job_id"]

    def test_pay_then_deliver_once(self):
        job = self.new_job()
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "nope"})[0], 402)
        code, res = call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})
        self.assertEqual((code, res["output"]), (200, "qwen3:8b: cba"))
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})[0], 409)

    def test_model_failure_allows_retry(self):
        job = self.new_job()
        type(self).fail_model = True
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})[0], 502)
        type(self).fail_model = False
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})[0], 200)

    def test_bad_requests(self):
        self.assertEqual(call(self.base, "/jobs", {"model": "gpt-9", "input": "x"})[0], 400)
        self.assertEqual(call(self.base, "/jobs/job-nope/result", {"txid": "fake"})[0], 404)
        self.assertEqual(call(self.base, "/info")[1]["models"], provider.MODELS)


if __name__ == "__main__":
    unittest.main()
