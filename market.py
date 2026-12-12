"""Market MCP tools for the buying agent: find a provider, open a job, collect the result.

Paying is a separate wallet tool (zcash_pay): pay `amount_zec` to `payTo` with memo = job_id.
The registry is a JSON list of {"name", "url"}; prices and models come live from each provider's /info.
"""
import json
import os
import time
import urllib.error
import urllib.request

from mcp.server.fastmcp import FastMCP

REGISTRY = os.environ.get("REGISTRY", os.path.join(os.path.dirname(os.path.abspath(__file__)), "registry.json"))
POLL = 15  # seconds between result checks while the payment confirms (~75 s per block)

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
    """Open a job. Returns the payment request: pay amount_zec to payTo with memo = job_id, then call fetch_result."""
    status, body = call(url_of(provider) + "/jobs", {"model": model, "input": input})
    if status != 402:
        raise ValueError(f"provider answered {status}: {body.get('error', body)}")
    offer = body["accepts"][0]
    amount = int(offer["amount"])
    return {"provider": provider, "job_id": body["job_id"], "payTo": offer["payTo"], "amount_zats": amount,
            "amount_zec": zec(amount), "memo": offer["extra"]["memo"], "expires_in": offer["maxTimeoutSeconds"]}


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
