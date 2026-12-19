# zatrun: private AI compute market (Zcash Build Day)

Name: **zatrun** (pay zats, the smallest ZEC unit, per run). Repo: https://github.com/i-oeng/zatrun

**One line:** anyone with a GPU sells AI inference to AI agents, paid per job in shielded ZEC, and nobody watching the chain can see who buys compute, what they run, or what a provider earns.

## Event facts

- Build Day: **Sat Dec 19, 2026**, Network School, Astana. Check-in 11:00 (UTC+5).
- Submit by **Sun Dec 20, 23:59 (UTC+5)** (Build Weekend starts Sat Dec 19, 11:00): demo video of 3 min or less posted in the Telegram Submission topic (t.me/zcashkz/595), then the /submit form with the video post link, a repo judges can access (README at root, site template), and the full commit hash. Each member registers on Luma with the same email; the form needs a +7 phone. No changes after the deadline.
- Category: **Payments, Finance & Commerce** ($700 pool: $400 / $200 / $100). Covers their "AI Agent Payments" and "marketplace" ideas.
- Minimum to win: 80 for 1st, 70 for 2nd, 60 for 3rd.
- Starting early is allowed. README must say what was built before the event, what was reused, and where AI wrote major parts.
- Testnet is allowed ("Projects can use mainnet ... or testnet"). We use **testnet only**.
- From the Telegram group and the rules file (hackmd.io/@zec/zbwmd, updated Dec 17), read Dec 19:
  - **Demo video under 15 MB** (pinned in the Submit topic). Compress the recording. The video can be posted before the form is filled in.
  - Mocked or simulated features must not be presented as complete: record with the real verifier, never `FAKE_PAY=1`.
  - README must say what Zcash guarantees, what the app enforces, and what depends on servers or third parties (Zcash does not enforce spending policies).
  - A Kazakhstan resident on the team submits the form; up to 3 teammate emails, each matching their Luma registration.
  - Competition at 03:30 Dec 19: 3 submissions (Xiphos PQ prototype, Zeno ZNS over Nym, ZecGuard ZIP-321 checker), none in Payments.
- Opening slides (Dec 19): pool is now $5,750 in ZEC plus $1,000 in Overpay credits, 27 prizes, six categories and **three** challenges. One category plus one challenge per project (second form entry, same repo, commit and video).
  - **Overpay "Open for Business" challenge** ($400 / $200 / $100 in ZEC plus $500 / $300 / $200 credits; judge Blake Benthall is from Overpay): an AI product or service that accepts ZEC and uses Overpay's inference API; bonus if it runs itself and earns enough to cover its AI costs. Fits zatrun as an Overpay-backed provider. A working test payment counts.
  - Overpay API: `https://overpay.com/api/v1`, `Authorization: Bearer <token>`, not OpenAI-compatible: `POST /orders` with the AI Inference `listing_id` and `buyer_note` = JSON string `{model, prompt}`, then poll `GET /orders/<id>` until `fulfillment_status` is `delivered`; text in `delivered_content`. Credits are bought with mainnet ZEC (min $1, `GET /merchant_credits/allowance_address`), so testnet earnings cannot pay for it.
  - $50 Overpay credits per participant at overpay.com/zcash-build (GitHub account at least 30 days old, email, participant code), until Sun Dec 20 UTC.
  - Zillions airdrop: first 500 registrants, claim within 24 hours via the email sent to the Luma address.

### Scoring and how we earn it

| Area | Weight | How we score |
|---|---|---|
| Functionality | 30% | Live end to end on testnet: agent finds provider, pays, gets the result |
| Use of Zcash | 25% | Shielded payments, memos as job receipts, viewing keys for dashboards |
| Usefulness and creativity | 20% | Real demand (people already trade AI API keys for shielded ZEC by hand); no working Zcash compute market exists |
| Privacy and security | 15% | Self-hosted verification (no third party sees provider payments), threat model in README |
| Code and documentation | 10% | Site's README template, clean repo, setup in one script |

Tie-break is Use of Zcash, then Functionality.

## What already exists (checked Dec 10 to 12)

| Thing | What it does | Our use |
|---|---|---|
| **CipherPay x402** (`@cipherpay/x402` 0.7.0, MIT) | x402 paywall middleware for Express. Verification runs on CipherPay's hosted service: the merchant registers and **hands CipherPay its viewing key**. Default network `zcash:mainnet`. Proofs need a confirmed tx. | **Not used.** We verify payments on the provider's own machine with its own wallet. That is our privacy edge: no facilitator sees anyone's earnings. We keep the x402 v2 challenge shape (`scheme: exact`, `payTo`, `amount` in zatoshis) so it reads as x402 compatible. |
| **zshield-mcp** (TypeScript, MIT) | MCP wallet for agents: `zcash_pay(recipient, amount_zec, idempotency_key, memo)`, per-call cap, lifetime cap, recipient allowlist, audit log. Testnet via zingo-cli. No x402 support. | Agent wallet, **if it works on testnet**. Fallback: our own tiny pay tool calling `zingo-cli send`. |
| **zingo-cli** (zingolib, Rust, MIT) | Light wallet CLI. `--chain testnet`, `send <addr> <zats> "memo"`, watch-only restore with `--viewkey <UFVK>`. Build from source only. | Wallet engine for agent, providers and watch-only dashboards. |
| Venice AI forum workaround | People sell capped API keys for shielded ZEC by hand | Evidence of demand for the pitch |
| NZIDIA ZPU | Roadmap promised a Zcash compute market in Q4 2025; no sign it shipped | Say "no working one exists" carefully |

## Architecture

```
            registry (JSON over HTTP)
           /                          \
 agent (Claude + MCP tools)        provider node A (xixi, RTX 5060, Ollama)
   market tools: list, request,    provider node B (friend's machine)
   fetch                             each: 402 challenge, verify payment
   wallet tool: zcash_pay            with its own zingo wallet, run job
        |                                   |
        +===== shielded ZEC, memo = job id ===+
                    (Zcash testnet)

 dashboards: provider earnings (own wallet), owner audit (watch-only wallet from agent's viewing key)
```

### Job flow (v1)

1. Agent calls `list_providers(model)`: gets name, url, models, price in zatoshis, address.
2. Agent calls `request_job(provider, model, input)`: provider answers **402** with `{job_id, payTo, amount, memo: job_id, expires}`.
3. Agent calls `zcash_pay(payTo, amount, idempotency_key=job_id, memo=job_id)`: policy wallet enforces caps.
4. Agent calls `fetch_result(job_id, txid)`: provider checks its wallet for a received note with memo `job_id` and amount at or above price, with 1 confirmation, marks the job id used (no replay), runs the model, returns the result.

### The 75 second problem

Zcash blocks take about 75 s. v1 waits for 1 confirmation per job (same rule CipherPay uses). v2 adds **prepaid credit**: one deposit with memo `credit:<account>`, then jobs draw from the balance with no wait. Stretch: accept unconfirmed small payments if zingo-cli can see mempool notes (not documented, test it).

### Privacy model (goes in README)

- Hidden on chain: sender, receiver, amount, memo (job id).
- Provider sees: the job input and that it was paid; not who paid.
- Registry sees: nothing about jobs.
- No facilitator: verification happens on the provider's own wallet.
- Not hidden: the agent's IP from the provider (out of scope; zingo-cli has a Nym transport for wallet sync, mention as future work).
- Owner sees all agent spending through a watch-only wallet (viewing key); nobody else can.

## Demo (3 minutes)

1. Two providers online with different models and prices (xixi GPU fast and pricier, friend's machine cheaper).
2. Claude gets a task, e.g. "translate these 3 documents into Kazakh and summarize". It picks providers, pays shielded ZEC, results come back live.
3. Leak comparison: a public x402 payment on a Base block explorer (API, amount, time all visible) next to our testnet tx on a Zcash explorer (nothing visible).
4. Provider opens earnings view; owner opens audit view. Each sees only their side.

## Status (Dec 18)

- Done: provider node with the **real verifier** (zcash-devtool wallet: `sync`, `enhance`, then one read-only SQL query on `data.sqlite`: output of the txid to us, memo = job id, value >= price, mined), market MCP tools plus **`pay`** (cap, registered address only, no-double-pay ledger `payments.json`), README in the site template, `scripts/setup.sh` (builds devtool, makes a wallet), 10 unit tests.
- Live: provider A runs on xixi (`~/zbuild/zatrun/provider.py`, wallet provider-a, log `~/zbuild/provider-a.log`, port 8402, reached over Tailscale at 100.66.162.70). Agent wallet stays on xixi; `market.py` reaches it with `DEVTOOL="ssh xixi ..."` (`.mcp.json`). Agent funds split into 10 notes (fan-out) so jobs can be paid back to back.
- First paid job through the tools: tx `63c8236e...cd05`, verified 26 s after `pay`; model step failed only because Ollama on xixi was stopped (needs `sudo systemctl start ollama`).
- Issues #2 to #6 assigned to LDR0101; #1 closed with the go/no-go result.
- Dec 19: Overpay backend in `provider.py` (`OVERPAY_TOKEN`), live-tested from the laptop: $50 credits claimed (code `rocks50`), deepseek/deepseek-chat answers in about 2 s for about $0.00002 per order. Token file `OVERPAY_TOKEN` (one line `OVERPAY_TOKEN=...`) sits in the repo folder, gitignored. The Overpay provider must run where its devtool wallet is (xixi, wallet provider-b).
- Dec 19, LDR0101's issues taken over: #4 prepaid credit in code (memo `credit-<32 hex key>`, not `credit:` because memos pass the ssh-safe pattern; `POST /credit`, jobs with `account` run at once; balances in `credits.json` as key hashes; agent tool `deposit`, keys in `accounts.json`, both gitignored). #5 `dashboard.py` (checked read-only on xixi's provider-a and agent-watch wallets). #6 threat model table in the README. 15 tests pass. Not yet live: needs the new `provider.py` on xixi and a real deposit. #2 and #3 are done in substance (real verifier; paid job verified), #3 still needs a run where the model answers.
- Dec 19 live on xixi: provider-a (`xixi`, :8402, qwen3:8b, 10000 zats) restarted on the new code; provider-b (`overpay`, :8403, deepseek/deepseek-chat via Overpay, 15000 zats, token in `~/zbuild/overpay.env`, mode 600, log `~/zbuild/provider-b.log`). Both in `registry.json`. Live deposit 60000 zats credited in 33 s, two instant jobs in 2 to 3 s. Dashboards checked on provider-b and agent-watch. Ollama started by the user; with the AMD training on the GPU, qwen3:8b runs mostly on CPU (about 3 tokens/s), so provider.py sends `think: false`. Paid GPU job `job-b6608a39e180eaac` answered 55 s after payment.
- Dec 19 evening, Codex's list added: ZIP-321 `zcash:` link in every 402; `request_job` picks the cheapest provider under `max_price_zats` (credit first); registry pins `payTo` (zcash.me lookup for mainnet); `AUTO_TOPUP_ZATS` (60000 in `.mcp.json`) refills credit in the background; sales log `<WALLET>.jobs.jsonl` with Overpay's `charged_cents`, shown by `dashboard.py`; Overpay poll 0.2 s; parallel cached `/info`; result poll 5 s. Third provider `overpay-2` (:8404, wallet provider-c, deepseek-chat + llama-3.3-70b, 12000 zats). All three start with `~/zbuild/run-providers.sh` on xixi (token from overpay.env). Timings in README section 6: prepaid job 1.7 to 2.7 s, pay per job 30 to 90 s. Tailscale to xixi is relayed (DERP waw, 150 ms). Not done: paying the ZIP-321 link from Zingo PC; Zingo-PC-side profile check (separate project, other challenge).
- Dec 20: MIT `LICENSE` added. Zillions airdrop claimed by i-oeng.
- Dec 20, fewer calls, full information: `request_job(model, input)` picks the provider itself, so a credit job is one call (2.06 s live); replies keep every field (address, ZEC amounts, memo, `zcash:` link) and credit jobs now report the price drawn; auto top-up also opens the first account; Overpay's refusal reason reaches the agent and the provider's log. `dashboard.py` stays a terminal view: totals first, newest first, `watch -n 30` to keep it up. Providers on xixi restarted on the new code.

## Who does what

- **Person A, payments:** wallets, faucet, provider payment verification, prepaid credit, dashboards.
- **Person B, agent and product:** provider node HTTP + Ollama, registry, market MCP tools, agent demo, README and demo script.

## Schedule

| Day | Person A | Person B |
|---|---|---|
| **Sat Dec 12** | Pre-showcase at Network School: pitch, ask organizers about testnet demo on the day. Run `scripts/setup_xixi.sh` (zingo-cli build). | Same pitch. Start provider node skeleton (402 challenge, Ollama call) with a fake verifier. |
| **Sun Dec 13** | **GO / NO-GO:** 3 testnet wallets (agent, provider A, provider B), test ZEC from fauzec.com, shielded send with memo, provider sees memo, watch-only wallet from UFVK sees it. Try zshield-mcp `testnet` mode. **Result: GO** (with zcash-devtool, not zingo-cli). Valar drip 0.125 TAZ landed in the Ironwood pool, spendable after 10 confs (~9 min). Agent sent 10000 zats + memo `job-gonogo-2abd6bb9` to provider-a (tx `e84c0359...3f06`, fee 2000 zats), mined at 4,740,126 about a minute later. provider-a saw the memo after `sync` + `enhance` (compact blocks carry no memo). Watch-only agent from UFVK sees the payment and memo. zshield-mcp skipped: it wraps zingo-cli. | Registry + `list_providers` / `request_job` / `fetch_result` MCP tools against the fake verifier. |
| Mon Dec 14 | Real verifier: find note by memo, check amount, 1 confirmation, replay guard. | Wire tools to Claude; first fake-paid job end to end. |
| Tue Dec 15 | **First real paid job end to end on testnet.** | Provider B on the friend's machine; pricing per model. |
| Wed Dec 16 | Prepaid credit. | Demo task and prompts; failure handling (timeout, underpaid, expired job). |
| Thu Dec 17 | Dashboards: provider earnings, owner audit (watch-only). | Leak comparison slide; README draft from the site's template. |
| Fri Dec 18 | Threat model section; full rehearsal twice; **feature freeze**. | Demo script and backup recording. |
| **Sat Dec 19** | Polish only. Submit repo + commit. | Same. |

## Fallbacks

- zingo-cli will not build or sync on testnet: try the Zipher CLI (linked from CipherPay's README) or zkool. Decide by end of Dec 13.
- zshield-mcp testnet mode broken: own `pay` tool that shells out to `zingo-cli send`, with a per-call cap and allowlist in 30 lines. (Happened: both fallbacks taken, the pay tool and the verifier shell out to `zcash-devtool` instead.)
- GPU busy (the AMD runs and the resell bot's Ollama share the 8 GB card): provider A serves a small model or runs at night.
- Live network trouble on Build Day: backup recording of the full flow.

## Stretch (only after Dec 16 works)

- Pay on delivery: half before, half after the result.
- Providers sign their registry listing with their Zcash key.
- Unconfirmed-payment acceptance for small jobs.

## Open questions

- Which testnet lightwalletd server does zingo-cli pick, and is it stable?
- ~~How to export a UFVK~~: `export_ufvk`. Verifier can use `messages <job_id>` (filters memos by text). Every session needs `--online` (first boot is offline by design); use `--chain testnet --data-dir ~/zbuild/wallets/<name>`.
- zingo-cli (every release since July 2026) goes online only through the Nym mixnet. The campus network blocks Nym gateways (`ws://<gw>:9000` gets a 503 filter page), so xixi cannot go online from campus. Testnet wallets agent, provider-a, provider-b live in WSL (Ubuntu 24.04) on the agent PC at `~/zbuild/wallets/`, using xixi's binary copied over. Superseded by the devtool switch below: devtool needs no Nym, so all wallets now live on xixi.
- **Wallet switch (Dec 13): zingo-cli is out, zcash-devtool is in.** Testnet activated NU8 (branch id `0x42e13092`) at 4,726,000 on Dec 11. zingolib dev (fe4d49e) pins `zcash_protocol 0.11.0`, which stops at NU7, so it cannot sync or send (NU8 for zingolib is only a draft PR, #3322, patched from a third-party fork). Official `zcash/zcash-devtool` main (8e760fe) knows NU8 and talks to lightwalletd directly, no Nym, so it runs on xixi from campus. Built at `~/zbuild/zcash-devtool/target/release/zcash-devtool` on xixi (2.5 min, needs glibc 2.39 only, so it also runs in WSL). Wallets agent, provider-a, provider-b restored from the zingo seeds (same addresses) at `xixi:~/zbuild/wallets/<name>`, mnemonic encrypted to `<name>.age`. Commands: `wallet -w <dir> sync | balance | list-tx | send -i <age> --address --value <zats> --memo`, `init-fvk --fvk <ufvk>` for watch-only.
- **Testnet split (Dec 11):** zebrad 7.x forked at 4,726,000 and 8.0.0-rc.0 at 4,727,361; canonical block 4,727,361 starts `000007071846` (Zebra 8.0.0-rc.1 notes). `testnet.zec.rocks` (Zakura 1.9.3) is canonical (checked by hash). The fauzec faucet is on a fork: its 1 TAZ drip to agent (mined at 4,731,540 there) does not exist on the canonical chain. Use the Valar faucet (`faucet.testnet.valargroup.dev`, Zakura, 0.125 TAZ per IP per day) instead. Go/no-go script for devtool: agent pays provider-a 10000 zats with memo, provider-a and a watch-only agent (UFVK) must see it.
- zingo-cli has an Orchard to Ironwood pool migration (`migrate`, `drain`, ZIP 318): which pool do testnet sends land in, and does `messages` see both?
- Does zingo-cli list unconfirmed incoming notes?
- Friend's machine: GPU or CPU only? Which models fit?
- Team name.

## Repo rules

- Testnet only. Never commit seeds, wallet dirs or `.env` (see `.gitignore`).
- Keep the site's README template sections: what was built before Dec 19, what was reused, major AI help, licenses.
