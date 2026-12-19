import base64
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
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
            return f"{model}: {prompt[::-1]}", {"overpay_order": "o1", "overpay_cents": 0.0019}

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
        with tempfile.TemporaryDirectory() as d, mock.patch.object(provider, "JOBS", os.path.join(d, "jobs.jsonl")):
            code, res = call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})
            with open(provider.JOBS) as f:  # the sale is logged with what the model cost
                sale = json.loads(f.read())
        self.assertEqual((code, res["output"]), (200, "qwen3:8b: cba"))
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})[0], 409)
        self.assertEqual((sale["job"], sale["via"], sale["paid_zats"], sale["overpay_order"], sale["overpay_cents"]),
                         (job, "payment", provider.PRICE_ZATS, "o1", 0.0019))

    def test_zip321_link(self):
        uri = provider.zip321("utest1abc", 10000, "job-12ab")
        self.assertEqual(uri, "zcash:utest1abc?amount=0.0001&memo=am9iLTEyYWI")
        memo = urllib.parse.parse_qs(urllib.parse.urlsplit(uri).query)["memo"][0]
        self.assertEqual(base64.urlsafe_b64decode(memo + "=" * (-len(memo) % 4)), b"job-12ab")
        self.assertIn("amount=1.5&", provider.zip321("utest1abc", 150_000_000, "m"))
        job = self.new_job()
        self.assertTrue(provider.challenge(job)["accepts"][0]["extra"]["zip321"].endswith(
            "memo=" + base64.urlsafe_b64encode(job.encode()).decode().rstrip("=")))

    def test_model_failure_allows_retry(self):
        job = self.new_job()
        type(self).fail_model = True
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})[0], 502)
        type(self).fail_model = False
        self.assertEqual(call(self.base, f"/jobs/{job}/result", {"txid": "fake1"})[0], 200)

    def test_prepaid_credit(self):
        key, other = "a" * 32, "b" * 32
        with tempfile.TemporaryDirectory() as d, mock.patch.object(provider, "CREDITS", os.path.join(d, "c.json")), \
                mock.patch.dict(provider.credits, {"balances": {}, "deposits": []}):
            self.assertEqual(call(self.base, "/credit", {"account": key, "txid": "nope"})[0], 402)  # not paid
            self.assertEqual(call(self.base, "/credit", {"account": key, "txid": "fake-d1"}), (200, {"balance_zats": 10**6}))
            self.assertEqual(call(self.base, "/credit", {"account": key, "txid": "fake-d1"})[1]["balance_zats"], 10**6)  # once
            self.assertEqual(call(self.base, "/credit", {"account": other, "txid": "fake-d1"})[1]["balance_zats"], 0)
            code, res = call(self.base, "/jobs", {"model": "qwen3:8b", "input": "abc", "account": key})
            self.assertEqual((code, res["output"], res["balance_zats"]), (200, "qwen3:8b: cba", 10**6 - provider.PRICE_ZATS))
            type(self).fail_model = True
            self.assertEqual(call(self.base, "/jobs", {"model": "qwen3:8b", "input": "x", "account": key})[0], 502)
            type(self).fail_model = False
            with open(provider.CREDITS) as f:  # refunded, and saved to disk
                self.assertEqual(json.load(f)["balances"][provider.acct(key)], 10**6 - provider.PRICE_ZATS)
            self.assertNotIn(key, json.dumps(provider.credits))  # only the key's hash is stored
            self.assertEqual(call(self.base, "/jobs", {"model": "qwen3:8b", "input": "x", "account": other})[0], 402)
            self.assertEqual(call(self.base, "/jobs", {"model": "qwen3:8b", "input": "x", "account": "x; ls"})[0], 400)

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


class DashboardTest(unittest.TestCase):
    def test_report(self):
        import dashboard
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE v_tx_outputs (tx_mined_height, txid, value, memo, is_change, "
                   "to_account_uuid, from_account_uuid)")
        rows = [(4740126, bytes.fromhex(VerifierTest.TXID)[::-1], 10000, b"job-1", 0, "me", None),
                (4740200, b"\x01" * 32, 50000, b"credit-" + b"a" * 32, 0, "me", None),
                (None, b"\x02" * 32, 7000, b"\xf6", 0, None, "me"),  # our own payment out, not mined yet
                (4740300, b"\x03" * 32, 99999, b"", 1, "me", "me")]  # change: not a payment
        db.executemany("INSERT INTO v_tx_outputs VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        rows = dashboard.payments(db)
        out = "\n".join(dashboard.report(rows))
        self.assertIn(VerifierTest.TXID, out)  # shown in the order users see
        self.assertIn("credit-aaaa...", out)
        self.assertNotIn("a" * 32, out)  # deposit keys stay secret
        self.assertIn("pending", out.splitlines()[2])  # newest first
        self.assertEqual(dashboard.summary("w", rows, [])[1],
                         "  3 payments: received 0.00060000 TAZ, paid out 0.00007000 TAZ")

    def test_sales(self):
        import dashboard
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "jobs.jsonl")
            with open(path, "w") as f:
                for via, cost in [("payment", {"overpay_order": "o1", "overpay_cents": 0.0019}),
                                  ("credit", {"overpay_order": "o2", "overpay_cents": 0.0021}), ("payment", {})]:
                    f.write(json.dumps({"job": "job-1", "time": 0, "model": "m", "paid_zats": 15000, "via": via,
                                        "seconds": 2.1, **cost}) + "\n")
            jobs = dashboard.read_jobs(path)
        self.assertEqual(len(dashboard.sales(jobs)), 5)
        self.assertEqual(dashboard.summary("w", [], jobs)[-1], "  3 jobs sold for 0.00045000 TAZ; Overpay charged "
                                                               "$0.000040 in real credits for them")


class OverpayTest(unittest.TestCase):
    """run_overpay against canned Overpay API answers (shapes from overpay.com/api/v1/docs)."""

    def run_with(self, *answers):
        calls = []

        def fake(path, body=None):
            calls.append((path, body))
            return answers[len(calls) - 1]

        with mock.patch.object(provider, "overpay", fake), mock.patch.object(provider.time, "sleep", lambda s: None):
            return provider.run_overpay("deepseek/deepseek-chat", "salem"), calls

    def test_delivered_after_polling(self):
        out, calls = self.run_with(
            {"data": {"id": "o1", "fulfillment_status": "processing"}, "payment": {"status": "fully_paid"}},
            {"data": {"id": "o1", "fulfillment_status": "delivered",
                      "delivered_content": json.dumps({"error": False, "description": "hello", "charged_cents": 0.0019})}})
        self.assertEqual(out, ("hello", {"overpay_order": "o1", "overpay_cents": 0.0019}))
        self.assertEqual(json.loads(calls[0][1]["buyer_note"]), {"model": "deepseek/deepseek-chat", "prompt": "salem"})
        self.assertEqual(calls[1], ("/orders/o1", None))

    def test_failures_raise(self):  # the handler turns these into 502, so the agent can retry the paid job
        for answers in [
            ({"data": {"id": "o1", "fulfillment_status": "pending"}, "payment": {"status": "failed", "code": "no_credits"}},),
            ({"data": {"id": "o1", "fulfillment_status": "failed", "fulfillment_error": "upstream"}, "payment": {}},),
            ({"data": {"id": "o1", "fulfillment_status": "delivered",
                       "delivered_content": json.dumps({"error": True, "reason_code": "bad_model"})}},),
        ]:
            with self.assertRaises(RuntimeError):
                self.run_with(*answers)
        rejected = {"data": {"id": "o1", "fulfillment_status": "rejected", "fulfillment_error": None,
                             "rejection": {"reason_code": "upstream_unavailable"}}, "payment": {}}
        with self.assertRaisesRegex(RuntimeError, "upstream_unavailable"):  # tells the agent to pick another model
            self.run_with(rejected)


if __name__ == "__main__":
    unittest.main()
