"""Provider node: sells model inference behind an HTTP 402 paywall, paid in shielded ZEC (testnet).

POST /jobs {"model", "input"}        answers 402 with an x402 style challenge; memo = job id
POST /jobs/<id>/result {"txid"}      runs the job once the payment is verified
GET  /info                           name, models, price, address (for the registry)
POST /credit {"account", "txid"}     prepaid credit: credits a deposit paid with memo "credit-<account>"
POST /jobs {..., "account"}          with enough credit the job runs at once (200), no block wait
Each challenge also carries the payment as a zcash: link (ZIP-321), so a person can pay from any wallet.
Each sale is logged next to what the model cost (Overpay credits), for the dashboard.
"""
import base64
import hashlib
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
OVERPAY_TOKEN = os.environ.get("OVERPAY_TOKEN", "")  # set: jobs run on Overpay's inference API instead of Ollama
OVERPAY = "https://overpay.com/api/v1"
OVERPAY_LISTING = "7d695e95-6c9c-5a26-a685-57fec7f8bfad"  # Overpay's "AI Inference" listing (overpay.com/docs/services/inference)

# prepaid balances are customers' money, so kept on disk; next to the wallet, so two providers never share one file
CREDITS = os.environ.get("CREDITS") or (WALLET.rstrip("/") + ".credits.json" if WALLET else "credits.json")
ACCOUNT = re.compile(r"[0-9a-f]{32}")  # the agent's secret account key; only its hash is stored
# one JSON line per job sold: price paid next to the model's cost; no log without a wallet (dev and tests)
JOBS = os.environ.get("JOBS") or (WALLET.rstrip("/") + ".jobs.jsonl" if WALLET else "")

jobs = {}  # shortcut: in memory, lost on restart; move to sqlite if jobs must survive restarts
lock = threading.Lock()
credits = {"balances": {}, "deposits": []}  # sha256(account) -> zats; txids already credited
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


def received(txid, memo):
    """Zats this wallet received in txid with this memo, once mined (1+ confirmation); 0 if none or not mined."""
    if FAKE_PAY:
        return 10**6 if txid.startswith("fake") else 0
    if not re.fullmatch(r"[0-9a-f]{64}", txid):
        return 0
    with wallet_lock:
        devtool("sync")
        devtool("enhance")  # sync reads compact blocks, which carry no memos; enhance fetches the full txs
        db = sqlite3.connect(f"file:{WALLET}/data.sqlite?mode=ro", uri=True)
        try:  # the wallet stores txids in internal byte order, the reverse of the hex users see
            rows = db.execute(PAID, (bytes.fromhex(txid)[::-1], memo.encode())).fetchall()
        finally:
            db.close()
    return sum(v for v, _ in rows) if all(h is not None for _, h in rows) else 0


def is_paid(job_id, txid, price):
    got = received(txid, job_id)
    return got > 0 and got >= price


def acct(key):
    return hashlib.sha256(key.encode()).hexdigest()


def save_credits():  # call with lock held
    with open(CREDITS + ".tmp", "w") as f:
        json.dump(credits, f)
    os.replace(CREDITS + ".tmp", CREDITS)  # atomic: a crash never leaves a half-written file


def overpay(path, body=None):
    req = urllib.request.Request(OVERPAY + path, body and json.dumps(body).encode(),
                                 {"Authorization": f"Bearer {OVERPAY_TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def run_overpay(model, prompt):
    """Buy one inference on Overpay with merchant credits: the hold is capped at 25 cents, the unused part is refunded."""
    r = overpay("/orders", {"listing_id": OVERPAY_LISTING, "buyer_note": json.dumps({"model": model, "prompt": prompt}),
                            "authorization_cents": 25, "pay": "merchant_credits"})
    if r.get("payment", {}).get("status") == "failed":
        raise RuntimeError(f"overpay payment failed: {r['payment'].get('code')}")
    order = r["data"]
    deadline = time.time() + 280  # about the same 300 s budget as the Ollama call
    while time.time() < deadline:
        status = order["fulfillment_status"]
        if status == "delivered":
            content = order.get("delivered_content")
            if content is None:  # large outputs are offloaded to a download URL
                with urllib.request.urlopen(order["delivered_content_url"], timeout=60) as f:
                    content = f.read().decode()
            out = json.loads(content)
            if out.get("error"):
                raise RuntimeError(f"overpay model error: {out.get('reason_code')}")
            # the delivery carries its own receipt: what Overpay charged for this answer, in cents
            return out["description"], {"overpay_order": order["id"], "overpay_cents": out.get("charged_cents")}
        if status in ("failed", "cancelled", "rejected"):
            why = order.get("fulfillment_error") or (order.get("rejection") or {}).get("reason_code")
            raise RuntimeError(f"overpay order {status}: {why}")  # e.g. upstream_unavailable: try another model
        time.sleep(0.2)  # answers take about 2 s; a finer poll returns them sooner
        order = overpay(f"/orders/{order['id']}")["data"]
    raise TimeoutError("overpay order not delivered in time")


def run_model(model, prompt):
    """The model's answer and what it cost us: Overpay's order and charge in cents ({} for our own GPU)."""
    if OVERPAY_TOKEN:
        return run_overpay(model, prompt)
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "think": False}).encode()  # thinking costs minutes on a shared GPU
    req = urllib.request.Request(f"{OLLAMA}/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["response"], {}


def work(job_id, job, via):
    """Run the job's model and log the sale: what the customer paid next to what the model cost us."""
    t = time.time()
    try:
        output, cost = run_model(job["model"], job["input"])
    except Exception as e:  # the customer gets the error too; this line is for the operator's log
        print(f"{job_id} ({via}, {job['model']}) failed after {time.time() - t:.1f} s: {e}", flush=True)
        raise
    if JOBS:
        line = {"job": job_id, "time": int(t), "model": job["model"], "paid_zats": job["price"], "via": via,
                "seconds": round(time.time() - t, 2), **cost}
        with lock, open(JOBS, "a") as f:
            f.write(json.dumps(line) + "\n")
    return output


def zip321(address, zats, memo):
    """The payment as a zcash: link (ZIP-321): address, amount in ZEC, memo in unpadded base64url."""
    amount = f"{zats // 10**8}.{zats % 10**8:08d}".rstrip("0").rstrip(".")
    return f"zcash:{address}?amount={amount}&memo={base64.urlsafe_b64encode(memo.encode()).decode().rstrip('=')}"


def challenge(job_id):
    return {"x402Version": 2, "job_id": job_id, "accepts": [{
        "scheme": "exact", "network": "zcash:testnet", "asset": "ZEC",
        "amount": str(jobs[job_id]["price"]), "payTo": PAY_TO,
        "maxTimeoutSeconds": JOB_TTL,
        "extra": {"memo": job_id, "zip321": zip321(PAY_TO, jobs[job_id]["price"], job_id)}}]}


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
            key = req.get("account")
            if key is not None and not ACCOUNT.fullmatch(str(key)):
                return self.reply(400, {"error": "account must be 32 hex digits"})
            job_id = "job-" + secrets.token_hex(8)
            jobs[job_id] = {"model": req["model"], "input": req["input"], "price": PRICE_ZATS,
                            "created": time.time(), "used": False}
            if key is not None:
                a = acct(key)
                with lock:  # draw from prepaid credit in one step
                    funded = credits["balances"].get(a, 0) >= PRICE_ZATS
                    if funded:
                        credits["balances"][a] -= PRICE_ZATS
                        jobs[job_id]["used"] = True
                        save_credits()
                if funded:
                    try:
                        output = work(job_id, jobs[job_id], "credit")
                    except Exception as e:
                        with lock:
                            credits["balances"][a] += PRICE_ZATS
                            save_credits()
                        return self.reply(502, {"error": f"model failed: {e}; credit refunded"})
                    return self.reply(200, {"job_id": job_id, "output": output, "price_zats": PRICE_ZATS,
                                            "balance_zats": credits["balances"][a]})
            return self.reply(402, challenge(job_id))

        if self.path == "/credit":
            key, txid = str(req.get("account", "")), str(req.get("txid", ""))
            if not ACCOUNT.fullmatch(key):
                return self.reply(400, {"error": "account must be 32 hex digits"})
            a = acct(key)
            with lock:
                if txid in credits["deposits"]:  # a deposit is credited once; asking again shows the balance
                    return self.reply(200, {"balance_zats": credits["balances"].get(a, 0)})
            got = received(txid, "credit-" + key)  # slow (wallet sync): outside the lock
            if not got:
                return self.reply(402, {"error": "deposit not found or not confirmed yet"})
            with lock:
                if txid not in credits["deposits"]:
                    credits["deposits"].append(txid)
                    credits["balances"][a] = credits["balances"].get(a, 0) + got
                    save_credits()
                return self.reply(200, {"balance_zats": credits["balances"][a]})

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
            output = work(job_id, job, "payment")
        except Exception as e:
            job["used"] = False  # paid but not delivered: let the agent retry with the same txid
            return self.reply(502, {"error": f"model failed: {e}"})
        self.reply(200, {"job_id": job_id, "output": output})


if __name__ == "__main__":
    if not FAKE_PAY and not (WALLET and PAY_TO):
        sys.exit("set WALLET (zcash-devtool wallet dir) and PAY_TO (its address), or FAKE_PAY=1 for dev")
    if os.path.exists(CREDITS):
        with open(CREDITS) as f:
            credits.update(json.load(f))
    port = int(os.environ.get("PORT", "8402"))
    print(f"provider {NAME} on :{port}, models {MODELS} via {'Overpay' if OVERPAY_TOKEN else OLLAMA}, {PRICE_ZATS} zats/job"
          + (", FAKE payments" if FAKE_PAY else f", wallet {WALLET}"), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
