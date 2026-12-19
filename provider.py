"""Provider node: sells model inference behind an HTTP 402 paywall, paid in shielded ZEC (testnet).

POST /jobs {"model", "input"}        answers 402 with an x402 style challenge; memo = job id
POST /jobs/<id>/result {"txid"}      runs the job once the payment is verified
GET  /info                           name, models, price, address (for the registry)
"""
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAME = os.environ.get("PROVIDER_NAME", "xixi")
PAY_TO = os.environ.get("PAY_TO", "")  # provider's unified address
PRICE_ZATS = int(os.environ.get("PRICE_ZATS", "10000"))  # 0.0001 ZEC per job
MODELS = os.environ.get("MODELS", "qwen3:8b").split(",")
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
JOB_TTL = 900  # seconds to pay and fetch; one Zcash confirmation is about 75 s
MAX_BODY = 100_000
WALLET = os.environ.get("WALLET", "")  # this provider's zcash-devtool wallet dir; payments are checked there
DEVTOOL = os.environ.get("DEVTOOL", "zcash-devtool")
FAKE_PAY = os.environ.get("FAKE_PAY") == "1"  # dev only: accept any txid starting with "fake"

jobs = {}  # shortcut: in memory, lost on restart; move to sqlite if jobs must survive restarts
lock = threading.Lock()
wallet_lock = threading.Lock()  # one devtool run on the wallet at a time

# outputs of this tx received by our account with memo == job id, and the height the tx was mined at
PAID = """SELECT o.value, t.mined_height FROM v_tx_outputs o
          JOIN v_transactions t ON t.txid = o.txid AND t.account_uuid = o.to_account_uuid
          WHERE o.txid = ? AND o.memo = ? AND NOT o.is_change"""


def devtool(step):
    try:
        r = subprocess.run([DEVTOOL, "wallet", "-w", WALLET, step], capture_output=True, text=True, timeout=120)
        if r.returncode:
            print(f"wallet {step} failed: {r.stderr.strip()[-300:]}", flush=True)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"wallet {step} failed: {e}", flush=True)


def is_paid(job_id, txid, price):
    """True once txid is mined (1+ confirmation) and pays this wallet >= price with memo == job_id."""
    if FAKE_PAY:
        return txid.startswith("fake")
    if not re.fullmatch(r"[0-9a-f]{64}", txid):
        return False
    with wallet_lock:
        devtool("sync")
        devtool("enhance")  # sync reads compact blocks, which carry no memos; enhance fetches the full txs
        db = sqlite3.connect(f"file:{WALLET}/data.sqlite?mode=ro", uri=True)
        try:  # the wallet stores txids in internal byte order, the reverse of the hex users see
            rows = db.execute(PAID, (bytes.fromhex(txid)[::-1], job_id.encode())).fetchall()
        finally:
            db.close()
    return bool(rows) and all(h is not None for _, h in rows) and sum(v for v, _ in rows) >= price


def run_model(model, prompt):
    body = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["response"]


def challenge(job_id):
    return {"x402Version": 2, "job_id": job_id, "accepts": [{
        "scheme": "exact", "network": "zcash:testnet", "asset": "ZEC",
        "amount": str(jobs[job_id]["price"]), "payTo": PAY_TO,
        "maxTimeoutSeconds": JOB_TTL, "extra": {"memo": job_id}}]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/info":
            return self.reply(200, {"name": NAME, "models": MODELS, "price_zats": PRICE_ZATS, "payTo": PAY_TO})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self.reply(413, {"error": "body too large"})
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.reply(400, {"error": "bad json"})

        if self.path == "/jobs":
            if req.get("model") not in MODELS or not isinstance(req.get("input"), str):
                return self.reply(400, {"error": f"need model in {MODELS} and input text"})
            job_id = "job-" + secrets.token_hex(8)
            jobs[job_id] = {"model": req["model"], "input": req["input"], "price": PRICE_ZATS,
                            "created": time.time(), "used": False}
            return self.reply(402, challenge(job_id))

        parts = self.path.strip("/").split("/")
        if len(parts) != 3 or parts[0] != "jobs" or parts[2] != "result":
            return self.reply(404, {"error": "not found"})
        job_id = parts[1]
        with lock:
            job = jobs.get(job_id)
            if not job:
                return self.reply(404, {"error": "unknown job"})
            if job["used"]:
                return self.reply(409, {"error": "already delivered"})
            if time.time() - job["created"] > JOB_TTL:
                return self.reply(410, {"error": "job expired"})
        paid = is_paid(job_id, str(req.get("txid", "")), job["price"])  # slow (wallet sync): outside the lock
        with lock:  # claim in one step so one payment delivers one result
            if job["used"]:
                return self.reply(409, {"error": "already delivered"})
            if not paid:
                return self.reply(402, challenge(job_id))
            job["used"] = True
        try:
            output = run_model(job["model"], job["input"])
        except Exception as e:
            job["used"] = False  # paid but not delivered: let the agent retry with the same txid
            return self.reply(502, {"error": f"model failed: {e}"})
        self.reply(200, {"job_id": job_id, "output": output})


if __name__ == "__main__":
    if not FAKE_PAY and not (WALLET and PAY_TO):
        sys.exit("set WALLET (zcash-devtool wallet dir) and PAY_TO (its address), or FAKE_PAY=1 for dev")
    port = int(os.environ.get("PORT", "8402"))
    print(f"provider {NAME} on :{port}, models {MODELS}, {PRICE_ZATS} zats/job"
          + (", FAKE payments" if FAKE_PAY else f", wallet {WALLET}"), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
