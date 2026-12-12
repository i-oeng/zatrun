# zatrun: private AI compute market (Zcash Build Day)

Name: **zatrun** (pay zats, the smallest ZEC unit, per run). Repo: https://github.com/i-oeng/zatrun

**One line:** anyone with a GPU sells AI inference to AI agents, paid per job in shielded ZEC, and nobody watching the chain can see who buys compute, what they run, or what a provider earns.

## Event facts

- Build Day: **Sat Dec 19, 2026**, Network School, Astana. Check-in 11:00 (UTC+5).
- Submit during Build Day: repo link judges can access, the exact commit to review, one category. No changes after the deadline. No presentation required.
- Category: **Payments, Finance & Commerce** ($700 pool: $400 / $200 / $100). Covers their "AI Agent Payments" and "marketplace" ideas.
- Minimum to win: 80 for 1st, 70 for 2nd, 60 for 3rd.
- Starting early is allowed. README must say what was built before the event, what was reused, and where AI wrote major parts.
- Testnet is allowed ("Projects can use mainnet ... or testnet"). We use **testnet only**.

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

## Who does what

- **Person A, payments:** wallets, faucet, provider payment verification, prepaid credit, dashboards.
- **Person B, agent and product:** provider node HTTP + Ollama, registry, market MCP tools, agent demo, README and demo script.

## Schedule

| Day | Person A | Person B |
|---|---|---|
| **Sat Dec 12** | Pre-showcase at Network School: pitch, ask organizers about testnet demo on the day. Run `scripts/setup_xixi.sh` (zingo-cli build). | Same pitch. Start provider node skeleton (402 challenge, Ollama call) with a fake verifier. |
| **Sun Dec 13** | **GO / NO-GO:** 3 testnet wallets (agent, provider A, provider B), test ZEC from fauzec.com, shielded send with memo, provider sees memo, watch-only wallet from UFVK sees it. Try zshield-mcp `testnet` mode. | Registry + `list_providers` / `request_job` / `fetch_result` MCP tools against the fake verifier. |
| Mon Dec 14 | Real verifier: find note by memo, check amount, 1 confirmation, replay guard. | Wire tools to Claude; first fake-paid job end to end. |
| Tue Dec 15 | **First real paid job end to end on testnet.** | Provider B on the friend's machine; pricing per model. |
| Wed Dec 16 | Prepaid credit. | Demo task and prompts; failure handling (timeout, underpaid, expired job). |
| Thu Dec 17 | Dashboards: provider earnings, owner audit (watch-only). | Leak comparison slide; README draft from the site's template. |
| Fri Dec 18 | Threat model section; full rehearsal twice; **feature freeze**. | Demo script and backup recording. |
| **Sat Dec 19** | Polish only. Submit repo + commit. | Same. |

## Fallbacks

- zingo-cli will not build or sync on testnet: try the Zipher CLI (linked from CipherPay's README) or zkool. Decide by end of Dec 13.
- zshield-mcp testnet mode broken: own `pay` tool that shells out to `zingo-cli send`, with a per-call cap and allowlist in 30 lines.
- GPU busy (the AMD runs and the resell bot's Ollama share the 8 GB card): provider A serves a small model or runs at night.
- Live network trouble on Build Day: backup recording of the full flow.

## Stretch (only after Dec 16 works)

- Pay on delivery: half before, half after the result.
- Providers sign their registry listing with their Zcash key.
- Unconfirmed-payment acceptance for small jobs.

## Open questions

- Which testnet lightwalletd server does zingo-cli pick, and is it stable?
- How to export a UFVK from zingo-cli (not in README; check `help`).
- Does zingo-cli list unconfirmed incoming notes?
- Friend's machine: GPU or CPU only? Which models fit?
- Team name.

## Repo rules

- Testnet only. Never commit seeds, wallet dirs or `.env` (see `.gitignore`).
- Keep the site's README template sections: what was built before Dec 19, what was reused, major AI help, licenses.
