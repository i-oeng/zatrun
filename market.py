"""Market MCP tools for the buying agent: find a provider, open a job, pay it in shielded ZEC, collect the result.

The registry is a JSON list of {"name", "url"}; prices and models come live from each provider's /info.
The agent wallet is a zcash-devtool wallet; DEVTOOL may run it on another machine, e.g. "ssh xixi /path/zcash-devtool".
"""
import json
import os
import re
import secrets
import shlex
import subprocess
import threading
import time
import urllib.error
import urllib.request

from mcp.server.fastmcp import FastMCP

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY = os.environ.get("REGISTRY", os.path.join(HERE, "registry.json"))
POLL = 15  # seconds between result checks while the payment confirms (~75 s per block)
DEVTOOL = shlex.split(os.environ.get("DEVTOOL", "zcash-devtool"))
WALLET = os.environ.get("AGENT_WALLET", "")  # agent wallet dir on the DEVTOOL machine
IDENTITY = os.environ.get("AGENT_IDENTITY", WALLET + ".age")  # age key that unlocks the wallet's seed
MAX_PAY = int(os.environ.get("MAX_PAY_ZATS", "100000"))  # per-payment cap: 0.001 ZEC
LEDGER = os.environ.get("LEDGER", os.path.join(HERE, "payments.json"))  # job_id -> payment: no double pay, audit log
ACCOUNTS = os.environ.get("ACCOUNTS", os.path.join(HERE, "accounts.json"))  # provider -> prepaid credit key (a secret)
SAFE = re.compile(r"[A-Za-z0-9_-]{1,64}")  # values passed to the wallet command (it may go through ssh)
pay_lock = threading.Lock()

mcp = FastMCP("zatrun")


def call(url, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def providers():
    if REGISTRY.startswith(("http://", "https://")):
        return call(REGISTRY)[1]
    with open(REGISTRY) as f:
        return json.load(f)


def url_of(name):
    for p in providers():
        if p["name"] == name:
            return p["url"].rstrip("/")
    raise ValueError(f"unknown provider {name!r}; call list_providers")


def zec(zats):
    return f"{zats // 10**8}.{zats % 10**8:08d}"


def accounts():
    if not os.path.exists(ACCOUNTS):
        return {}
    with open(ACCOUNTS) as f:
        return json.load(f)


def devtool(*args):
    r = subprocess.run([*DEVTOOL, "wallet", "-w", WALLET, *args], capture_output=True, text=True, timeout=180)
    if r.returncode:
        raise ValueError(f"wallet {args[0]} failed: {r.stderr.strip()[-300:]}")
    return r.stdout


@mcp.tool()
def list_providers(model: str = "") -> list[dict]:
    """List online compute providers, cheapest first. Pass a model name to keep only providers that serve it."""
    out = []
    for p in providers():
        try:
            info = call(p["url"].rstrip("/") + "/info", timeout=5)[1]
        except (OSError, ValueError):
            continue  # offline or broken provider: leave it out
        if model and model not in info["models"]:
            continue
        out.append({"name": p["name"], "models": info["models"], "price_zats": info["price_zats"],
                    "price_zec": zec(info["price_zats"]), "payTo": info["payTo"]})
    return sorted(out, key=lambda p: p["price_zats"])


@mcp.tool()
def request_job(provider: str, model: str, input: str) -> dict:
    """Open a job. With prepaid credit at this provider (see deposit) the job runs at once and the output is returned.
    Otherwise returns the payment request: call pay with job_id and amount_zats, then fetch_result."""
    key = accounts().get(provider)
    req = {"model": model, "input": input, **({"account": key} if key else {})}
    status, body = call(url_of(provider) + "/jobs", req, timeout=330)  # with credit the model runs now (300 s max)
    if status == 200:
        return {"provider": provider, "job_id": body["job_id"], "output": body["output"],
                "paid_from_credit": True, "credit_left_zats": body["balance_zats"]}
    if status != 402:
        raise ValueError(f"provider answered {status}: {body.get('error', body)}")
    offer = body["accepts"][0]
    amount = int(offer["amount"])
    job = {"provider": provider, "job_id": body["job_id"], "payTo": offer["payTo"], "amount_zats": amount,
           "amount_zec": zec(amount), "memo": offer["extra"]["memo"], "expires_in": offer["maxTimeoutSeconds"]}
    if key:
        job["credit"] = "too low for this job: pay it, or deposit more first"
    return job


@mcp.tool()
def pay(provider: str, job_id: str, amount_zats: int) -> dict:
    """Pay for a job in shielded ZEC: sends amount_zats to the provider's own address with memo = job_id.
    Returns the txid for fetch_result. Paying the same job_id again returns the first payment, it never pays twice."""
    return send(provider, job_id, job_id, amount_zats)


def send(provider, entry, memo, amount_zats):
    """Shielded payment to a registered provider's own address, logged in the ledger under entry; never sent twice."""
    with pay_lock:
        ledger = {}
        if os.path.exists(LEDGER):
            with open(LEDGER) as f:
                ledger = json.load(f)
        if entry in ledger:
            return ledger[entry]
        if not SAFE.fullmatch(memo):
            raise ValueError("job_id must be 1 to 64 letters, digits, - or _")
        if not 0 < amount_zats <= MAX_PAY:
            raise ValueError(f"amount_zats must be 1 to {MAX_PAY} (per-payment cap)")
        pay_to = call(url_of(provider) + "/info", timeout=5)[1]["payTo"]  # only a registered provider's own address
        if not re.fullmatch(r"utest1[0-9a-z]{20,}", pay_to):
            raise ValueError(f"provider {provider} reports no valid testnet address")
        devtool("sync")
        out = devtool("send", "-i", IDENTITY, "--address", pay_to, "--value", str(amount_zats), "--memo", memo)
        txids = re.findall(r"\b[0-9a-f]{64}\b", out)
        if not txids:
            raise ValueError(f"wallet gave no txid: {out.strip()[-300:]}")
        ledger[entry] = {"provider": provider, "payTo": pay_to, "amount_zats": amount_zats,
                         "txid": txids[-1], "time": int(time.time())}
        with open(LEDGER, "w") as f:
            json.dump(ledger, f, indent=1)
        return ledger[entry]


@mcp.tool()
def deposit(provider: str, amount_zats: int, txid: str = "", wait_seconds: int = 240) -> dict:
    """Prepay credit with a provider: one shielded payment that later jobs draw from with no block wait.
    Waits for it to confirm (about 75 s). If that times out, call again with the returned txid (it is not paid twice)."""
    with pay_lock:
        accts = accounts()
        if provider not in accts:
            url_of(provider)  # only registered providers get an account
            accts[provider] = secrets.token_hex(16)
            with open(ACCOUNTS, "w") as f:
                json.dump(accts, f, indent=1)
    key = accts[provider]
    if not txid:
        txid = send(provider, "deposit-" + secrets.token_hex(4), "credit-" + key, amount_zats)["txid"]
    deadline = time.time() + wait_seconds
    while True:
        status, body = call(url_of(provider) + "/credit", {"account": key, "txid": txid}, timeout=150)
        if status == 200:
            return {"provider": provider, "txid": txid, "credit_zats": body["balance_zats"]}
        if status != 402:
            raise ValueError(f"provider answered {status}: {body.get('error', body)}")
        if time.time() + POLL > deadline:
            raise ValueError(f"deposit {txid} not confirmed after {wait_seconds}s; call deposit again with this txid")
        time.sleep(POLL)


@mcp.tool()
def fetch_result(provider: str, job_id: str, txid: str, wait_seconds: int = 180) -> str:
    """Get the job output after paying. Waits up to wait_seconds for the payment to confirm."""
    url = f"{url_of(provider)}/jobs/{job_id}/result"
    deadline = time.time() + wait_seconds
    while True:
        status, body = call(url, {"txid": txid}, timeout=330)  # provider gives the model 300 s
        if status == 200:
            return body["output"]
        if status != 402:
            raise ValueError(f"provider answered {status}: {body.get('error', body)}")
        if time.time() + POLL > deadline:
            raise ValueError(f"payment for {job_id} not confirmed after {wait_seconds}s; "
                             "call fetch_result again with the same txid")
        time.sleep(POLL)


if __name__ == "__main__":
    mcp.run()
