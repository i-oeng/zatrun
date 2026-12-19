import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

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
        provider.FAKE_PAY = True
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


class VerifierTest(unittest.TestCase):
    """is_paid against a wallet db with the two views zcash-devtool's wallet exposes."""
    TXID = "e84c035994c2645525d9cba65cd00e64c57bb5c8b34d9ca04917e96966d73f06"

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)  # runs last, after the db is closed
        db = sqlite3.connect(os.path.join(self.dir, "data.sqlite"))
        db.execute("CREATE TABLE v_tx_outputs (txid, to_account_uuid, value, is_change, memo)")
        db.execute("CREATE TABLE v_transactions (txid, account_uuid, mined_height)")
        raw = bytes.fromhex(self.TXID)[::-1]
        db.execute("INSERT INTO v_tx_outputs VALUES (?, 'acct', 10000, 0, ?)", (raw, b"job-1"))
        db.execute("INSERT INTO v_tx_outputs VALUES (?, 'acct', 99999, 1, ?)", (raw, b"job-1"))  # our change
        db.execute("INSERT INTO v_transactions VALUES (?, 'acct', 4740126)", (raw,))
        db.commit()
        self.db = db
        patches = [mock.patch.object(provider, "FAKE_PAY", False), mock.patch.object(provider, "WALLET", self.dir),
                   mock.patch.object(provider, "devtool", lambda step: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(db.close)

    def test_paid(self):
        self.assertTrue(provider.is_paid("job-1", self.TXID, 10000))

    def test_not_paid(self):
        self.assertFalse(provider.is_paid("job-1", self.TXID, 10001))  # underpaid; change does not count
        self.assertFalse(provider.is_paid("job-2", self.TXID, 1))  # memo is another job
        self.assertFalse(provider.is_paid("job-1", "fake1", 1))  # not a txid
        self.assertFalse(provider.is_paid("job-1", "00" * 32, 1))  # unknown tx
        self.db.execute("UPDATE v_transactions SET mined_height = NULL")
        self.db.commit()
        self.assertFalse(provider.is_paid("job-1", self.TXID, 10000))  # not mined yet


if __name__ == "__main__":
    unittest.main()
