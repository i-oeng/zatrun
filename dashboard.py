"""Terminal dashboard read from a wallet's own data. Run it on the machine that holds the wallet.

Provider:  WALLET=<provider wallet> DEVTOOL=<zcash-devtool> python3 dashboard.py   jobs and deposits paid to it
Owner:     WALLET=<watch-only wallet from the agent's UFVK> ... python3 dashboard.py   everything the agent paid
Each wallet decrypts only its own payments, so each side sees only its own data.
A provider also sees its sales: what each job earned (testnet ZEC) next to what Overpay charged for it (real credits).
To keep it on screen: watch -n 30 python3 dashboard.py
"""
import json
import os
import sqlite3
import sys
import time

import provider

# payments in and out of this wallet; change back to ourselves is not a payment
ROWS = """SELECT tx_mined_height, txid, value, memo, to_account_uuid IS NOT NULL FROM v_tx_outputs
          WHERE NOT is_change AND (to_account_uuid IS NOT NULL OR from_account_uuid IS NOT NULL)
          ORDER BY tx_mined_height IS NULL, tx_mined_height"""


def memo_text(memo):
    m = bytes(memo or b"").rstrip(b"\0")
    if not m or m[0] >= 0xF5:  # empty or not a text memo (ZIP 302)
        return ""
    text = m.decode("utf-8", "replace")
    return text[:11] + "..." if text.startswith("credit-") else text  # the rest is the account's secret key


def zec(zats):
    return f"{zats // 10**8}.{zats % 10**8:08d}"


def payments(db):
    """(height or None, incoming, zats, memo, txid) for each payment, oldest first."""
    return [(height, bool(incoming), value, memo_text(memo), bytes(txid)[::-1].hex())  # txids are stored byte-reversed
            for height, txid, value, memo, incoming in db.execute(ROWS)]


def read_jobs(path):
    return [json.loads(line) for line in open(path)] if path and os.path.exists(path) else []


def summary(name, rows, jobs):
    got = sum(z for _, incoming, z, _, _ in rows if incoming)
    paid = sum(z for _, incoming, z, _, _ in rows if not incoming)
    lines = [f"zatrun: {name}, read from this wallet only ({time.strftime('%b %d %H:%M:%S')}, TAZ is testnet ZEC)",
             f"  {len(rows)} payments: received {zec(got)} TAZ, paid out {zec(paid)} TAZ"]
    if jobs:
        cents = sum(j.get("overpay_cents") or 0 for j in jobs)
        lines.append(f"  {len(jobs)} jobs sold for {zec(sum(j['paid_zats'] for j in jobs))} TAZ; "
                     f"Overpay charged ${cents / 100:.6f} in real credits for them")
    return lines


def report(rows):
    lines = ["payments, newest first", f"{'block':>9}  {'':3}  {'zats':>9}  {'memo':<22}  txid"]
    for height, incoming, value, memo, txid in reversed(rows):
        lines.append(f"{height or 'pending':>9}  {'in' if incoming else 'out':3}  {value:>9}  {memo:<22}  {txid}")
    return lines


def sales(jobs):
    lines = ["sales, newest first",
             f"{'time':<12}  {'job':<21}  {'via':<7}  {'zats':>6}  {'overpay $':>10}  {'secs':>5}  model"]
    for j in reversed(jobs):
        cost = "" if j.get("overpay_cents") is None else f"{j['overpay_cents'] / 100:.6f}"
        lines.append(f"{time.strftime('%b %d %H:%M', time.localtime(j['time'])):<12}  {j['job']:<21}  {j['via']:<7}  "
                     f"{j['paid_zats']:>6}  {cost:>10}  {j['seconds']:>5}  {j['model']}")
    return lines


if __name__ == "__main__":
    if not provider.WALLET:
        sys.exit("set WALLET (zcash-devtool wallet dir) and DEVTOOL")
    provider.devtool("sync")
    provider.devtool("enhance")  # memos come with the full transactions
    rows = payments(sqlite3.connect(f"file:{provider.WALLET}/data.sqlite?mode=ro", uri=True))
    jobs = read_jobs(provider.JOBS)  # only a provider wallet has a sales log
    print("\n".join(summary(os.path.basename(provider.WALLET.rstrip("/")), rows, jobs) + [""] + report(rows)
                    + ([""] + sales(jobs) if jobs else [])))
