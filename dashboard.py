"""Earnings and audit view, read from a wallet's own data. Run it on the machine that holds the wallet.

Provider:  WALLET=<provider wallet> DEVTOOL=<zcash-devtool> python3 dashboard.py   jobs and deposits paid to it
Owner:     WALLET=<watch-only wallet from the agent's UFVK> ... python3 dashboard.py   everything the agent paid
Each wallet decrypts only its own payments, so each side sees only its own data.
A provider also sees its sales: what each job earned (testnet ZEC) next to what Overpay charged for it (real credits).
"""
import json
import os
import sqlite3
import sys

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


def report(db):
    lines, total = [f"{'height':>9}  {'':3}  {'zats':>9}  {'memo':<22}  txid"], {True: 0, False: 0}
    for height, txid, value, memo, incoming in db.execute(ROWS):
        total[bool(incoming)] += value
        lines.append(f"{height or 'pending':>9}  {'in' if incoming else 'out':3}  {value:>9}  "
                     f"{memo_text(memo):<22}  {bytes(txid)[::-1].hex()}")  # txids are stored byte-reversed
    lines.append(f"received {zec(total[True])} ZEC, paid out {zec(total[False])} ZEC")
    return lines


def sales(path):
    jobs = [json.loads(line) for line in open(path)]
    lines = [f"{'job':<21}  {'via':<7}  {'zats':>6}  {'overpay $':>10}  {'secs':>5}  model"]
    for j in jobs:
        cost = "" if j.get("overpay_cents") is None else f"{j['overpay_cents'] / 100:.6f}"
        lines.append(f"{j['job']:<21}  {j['via']:<7}  {j['paid_zats']:>6}  {cost:>10}  {j['seconds']:>5}  {j['model']}")
    earned, cents = sum(j["paid_zats"] for j in jobs), sum(j.get("overpay_cents") or 0 for j in jobs)
    lines.append(f"{len(jobs)} jobs sold for {zec(earned)} TAZ (testnet ZEC); Overpay charged ${cents / 100:.6f} "
                 "in real credits for them")
    return lines


if __name__ == "__main__":
    if not provider.WALLET:
        sys.exit("set WALLET (zcash-devtool wallet dir) and DEVTOOL")
    provider.devtool("sync")
    provider.devtool("enhance")  # memos come with the full transactions
    db = sqlite3.connect(f"file:{provider.WALLET}/data.sqlite?mode=ro", uri=True)
    print("\n".join(report(db)))
    if provider.JOBS and os.path.exists(provider.JOBS):  # only a provider wallet has a sales log
        print("\n" + "\n".join(sales(provider.JOBS)))
